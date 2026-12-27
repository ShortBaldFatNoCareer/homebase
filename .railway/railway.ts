// Wilson's hosting on Railway. The deploy workflow applies this file.
import { defineRailway, project, service, volume } from "railway/iac";

export default defineRailway(() => {
  const wilson = service("wilson", {
    build: { builder: "DOCKERFILE" },
    env: {
      TIMEZONE: "America/New_York",
      RAILWAY_RUN_UID: "0", // Railway's disks belong to root, so the image's own user can't write to them
    },
    volumeMounts: { "/app/data": volume("wilson-data") },
  });
  return project("homebase", {
    resources: [wilson],
    variables: { ignore: ["DISCORD_TOKEN", "GUILD_ID"] }, // the workflow sets these from GitHub's secrets
  });
});
