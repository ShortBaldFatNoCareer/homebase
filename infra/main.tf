# Wilson's server: one Always Free Arm machine and a private bucket for his nightly backups.
# Run by .github/workflows/deploy.yml, which signs in to Oracle through ~/.oci/config.
terraform {
  required_version = ">= 1.12"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "~> 9.15"
    }
  }
  backend "oci" {} # bucket and namespace come from the workflow
}

provider "oci" {}

variable "tenancy" {
  type = string
}

variable "region" {
  type = string
}

variable "ssh_public_key" {
  type = string
}

variable "availability_domain" {
  description = "Which of the region's data centers to use, counting from 1. Try another when Oracle is out of capacity."
  type        = number
  default     = 1
}

data "oci_identity_availability_domains" "all" {
  compartment_id = var.tenancy
}

data "oci_objectstorage_namespace" "this" {
  compartment_id = var.tenancy
}

data "oci_core_images" "ubuntu" {
  compartment_id           = var.tenancy
  operating_system         = "Canonical Ubuntu"
  operating_system_version = "24.04"
  shape                    = "VM.Standard.A1.Flex"
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"
}

resource "oci_core_vcn" "homebase" {
  compartment_id = var.tenancy
  display_name   = "homebase"
  cidr_blocks    = ["10.0.0.0/24"]
}

resource "oci_core_internet_gateway" "homebase" {
  compartment_id = var.tenancy
  vcn_id         = oci_core_vcn.homebase.id
  display_name   = "homebase"
}

resource "oci_core_route_table" "homebase" {
  compartment_id = var.tenancy
  vcn_id         = oci_core_vcn.homebase.id
  display_name   = "homebase"
  route_rules {
    destination       = "0.0.0.0/0"
    network_entity_id = oci_core_internet_gateway.homebase.id
  }
}

# The bot only makes outgoing connections. SSH is open to any address because GitHub's keep changing; it takes keys only.
resource "oci_core_security_list" "homebase" {
  compartment_id = var.tenancy
  vcn_id         = oci_core_vcn.homebase.id
  display_name   = "homebase"
  egress_security_rules {
    destination = "0.0.0.0/0"
    protocol    = "all"
  }
  ingress_security_rules {
    source   = "0.0.0.0/0"
    protocol = "6" # TCP
    tcp_options {
      min = 22
      max = 22
    }
  }
}

resource "oci_core_subnet" "homebase" {
  compartment_id    = var.tenancy
  vcn_id            = oci_core_vcn.homebase.id
  display_name      = "homebase"
  cidr_block        = "10.0.0.0/24"
  route_table_id    = oci_core_route_table.homebase.id
  security_list_ids = [oci_core_security_list.homebase.id]
}

resource "oci_core_instance" "homebase" {
  compartment_id      = var.tenancy
  availability_domain = data.oci_identity_availability_domains.all.availability_domains[var.availability_domain - 1].name
  display_name        = "homebase"
  shape               = "VM.Standard.A1.Flex"
  state               = "RUNNING" # a deploy also restarts a server that Oracle stopped

  # Oracle may take back a free Arm server that uses under 20% of its CPU, network and memory.
  # Wilson barely uses the first two, so keep the memory at 1 GB.
  shape_config {
    ocpus         = 1
    memory_in_gbs = 1
  }

  source_details {
    source_type = "image"
    source_id   = data.oci_core_images.ubuntu.images[0].id
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.homebase.id
    assign_public_ip = true
  }

  metadata = {
    ssh_authorized_keys = var.ssh_public_key
    user_data           = filebase64("${path.module}/cloud-init.yaml")
  }

  # The database lives on this machine. Changing any of these would replace it.
  lifecycle {
    prevent_destroy = true
    ignore_changes  = [availability_domain, source_details, metadata]
  }
}

resource "oci_objectstorage_bucket" "backups" {
  compartment_id = var.tenancy
  namespace      = data.oci_objectstorage_namespace.this.namespace
  name           = "homebase-backups"

  lifecycle {
    prevent_destroy = true
  }
}

# A link that can add backups but not read them, so the server needs no Oracle key.
resource "oci_objectstorage_preauthrequest" "backups" {
  namespace    = data.oci_objectstorage_namespace.this.namespace
  bucket       = oci_objectstorage_bucket.backups.name
  name         = "server"
  access_type  = "AnyObjectWrite"
  time_expires = "2099-01-01T00:00:00Z"
}

output "ip" {
  value     = oci_core_instance.homebase.public_ip
  sensitive = true
}

output "backup_url" {
  value     = "https://objectstorage.${var.region}.oraclecloud.com${oci_objectstorage_preauthrequest.backups.access_uri}"
  sensitive = true
}
