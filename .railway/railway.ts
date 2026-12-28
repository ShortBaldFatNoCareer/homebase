// Wilson's hosting on Railway. The deploy workflow applies this file.
import { defineRailway, project, service, volume } from "railway/iac";

export default defineRailway(() => {
  const wilson = service("wilson", {
    build: { builder: "DOCKERFILE" },
    env: {
      TIMEZONE: "America/New_York",
      RAILWAY_RUN_UID: "0", // Railway's disks belong to root, so the image's own user can't write to them
    },
    volumeMounts: { "/app/data": volume("wilson-data", { region: "ams", sizeMB: 500 }) }, // as Railway made it; leaving these out would reset the disk
  });
  return project("homebase", {
    resources: [wilson],
    variables: { ignore: ["DISCORD_TOKEN", "GUILD_ID", "GOOGLE_SERVICE_ACCOUNT", "GOOGLE_CALENDAR_ID"] }, // the workflow sets these from GitHub's secrets
  });
});
