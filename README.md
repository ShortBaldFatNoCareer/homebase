# Homebase

<img src="homebase/assets/wilson/happy_bandana.png" width="280" alt="Wilson, a small black and white dog in a purple spiderweb bandana">

A private Discord bot that runs a two-person household. Chores, meals, groceries, workouts, bills, calendar, projects and photos
in one server, with points, levels, streaks, a reward store and graphs. Wilson the Maltese lives on the dashboard and gets happier as you get things done.

## Set it up (about 15 minutes, on a computer)

**1. Create the bot**
1. Go to https://discord.com/developers/applications and press **New Application**.
2. **Installation**: set the install link to **None** and save. **Bot**: turn **Public Bot** off. Name it Wilson and use `docs/wilson_avatar.png` as its picture.
3. **Bot**: press **Reset Token** and copy it. Treat it like a password: it goes in `.env` and nowhere else.
4. **General Information**: copy the **Application ID**.

**2. Invite it.** Put your Application ID in this link and open it:

```
https://discord.com/oauth2/authorize?client_id=YOUR_APPLICATION_ID&scope=bot+applications.commands&permissions=2269400858225680
```

**3. Get your server's id.** In Discord: Settings > Advanced > turn on **Developer Mode**. Then right-click the server > **Copy Server ID**.

**4. Run it** on a machine that stays on. To host it for free on Oracle Cloud, follow [Host it on Oracle](#host-it-on-oracle), then go to step 5.
For your own server or Raspberry Pi:

```
git clone https://github.com/ShortBaldFatNoCareer/homebase && cd homebase
cp .env.example .env        # fill in DISCORD_TOKEN, GUILD_ID and TIMEZONE
docker compose up -d --build
```

Without Docker (Python 3.11+): `pip install -r requirements.txt`, then `python -m homebase`.

**5. In Discord**
1. `/join` to add yourself, then `/join partner:@them`.
2. `/setup` creates #🐾・wilsons-spot (the dashboard), #🏡・living-room (home), #🛒・groceries and #📸・photo-wall, visible to the two of you.
3. Press **Load starter chores and rewards**, or start from scratch.

## Everyday use

No need to remember commands: tap **➕ Add** to put something in and **❓ Help** (or `/help`) for the rest.

| | |
|---|---|
| Finish a chore | tap it in #🐾・wilsons-spot, or `/chore done` |
| Plan and cook | `/meal plan`, `/meal cooked`, `/meal shop` |
| Shopping | tap items in #🛒・groceries, or `/grocery add milk, eggs, 2 bread` |
| Workouts | the dashboard button, or `/fit log` |
| Bills | `/bill add`, `/bill paid`, `/bill chart` |
| Calendar | `/event add`, `/event agenda`, `/event export` |
| Projects | `/project new`, `/project task`, `/project view` |
| Photos | `/photo add`, `/photo browse` |
| Spend points | `/store browse` |
| Wilson | `/wilson fed`, `walked`, `groomed`, `see`, `treat`, `pet`, `shop` |
| You | `/me`, `/undo`, `/away`, `/recap` |

Schedules are `once`, `daily`, `every:3`, `weekly:mon,thu`, `monthly:15` or `yearly:03-14`.

## How points work

- Chores pay what you set (1-50). Cooking dinner pays 20. A workout of 10+ minutes pays 10, once a day, up to 5 a week, plus 15 for hitting your own weekly target. Project tasks pay 1-20.
- If the household earns 400 in a week, you both get 25 more. There is no weekly winner, and nothing takes points away for a missed chore.
- Points land at once. Either of you can undo a chore for 48 hours.
- Buying a reward takes the points right away. Your partner marks it fulfilled or declines it, and declining refunds it.
- Levels come from everything you've earned, so spending never lowers them.

## Wilson

His mood follows what the household earned over the last three days: Napping, Content, Happy, then Zoomies. A treat costs 5 points and gives him a boost,
up to two a day each. He has a bandana for every season and holiday and changes by himself. Other outfits cost 80 to 600 points and belong to both of you. He is never sad, hungry or disappointed. On a slow day he naps.

## Privacy

Weight entries are shown only to the person who logged them. They are still stored in the database file, so whoever runs the
computer can read them, along with everything else. `/fit delete_weight` removes yours from the live database; daily backups drop off after 14 days. On Oracle, the copies kept off the server are replaced within about two months.

## Backups

The bot copies its database to `backups/` next to it every night and keeps 14. To restore, stop the bot, replace `homebase.db`
with a backup (delete `homebase.db-wal` and `homebase.db-shm` if present) and start it again. Photos live in Discord, not in the backup.

## Host it on Oracle

The server is defined in `infra/` with Terraform, and the **deploy** workflow in GitHub Actions creates it and installs the bot.
It uses only [Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) resources: a 1 GB Arm server, and storage for a copy of each nightly backup.

1. In the Oracle console, open your profile > **API keys** > **Add API key**. Download the private key, press **Add**, and copy the configuration text it shows.
2. Make a key for the server: `ssh-keygen -t ed25519 -N "" -f ~/.ssh/homebase`
3. In GitHub, open the repository's **Settings** > **Environments** > **production** (create it if it isn't there) and add these secrets:

   | Secret | Value |
   |---|---|
   | `OCI_CONFIG` | The configuration text from step 1 |
   | `OCI_PRIVATE_KEY` | The whole private key file from step 1 |
   | `SSH_PRIVATE_KEY` | The whole `~/.ssh/homebase` file, not the `.pub` one. The server keeps this key, so don't change it later |
   | `DISCORD_TOKEN` | Your bot token |
   | `GUILD_ID` | Your server id |

   If you don't live in New York time, also add a `TIMEZONE` variable, such as `America/Chicago`.
4. Open **Actions** > **deploy** > **Run workflow**. If Oracle is out of capacity, run it again with another data center or later.

Run the workflow again to install a new version. To read the bot's log, find the server's address in the Oracle console, then run
`ssh -i ~/.ssh/homebase ubuntu@ADDRESS "cd /opt/homebase && sudo docker compose logs --tail 50"`.

## Development

`pip install -r requirements-dev.txt && python -m pytest`. Rules live in `homebase/core`, Discord code in `homebase/cogs`,
the design and the reasons behind it in `docs/SPEC.md`, and what the server should feel like in `docs/SERVER_PLAN.md`.
