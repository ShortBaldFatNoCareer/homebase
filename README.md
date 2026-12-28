# Homebase

<img src="homebase/assets/wilson/happy_bandana.png" width="280" alt="Wilson, a small black and white dog in a purple spiderweb bandana">

A private Discord bot that runs a two-person household. Chores, meals, groceries, workouts, bills, calendar, projects and photos
in one server, with points, levels, streaks, a reward store and graphs. Wilson the Maltese lives on the dashboard and gets happier as you get things done.

## Set it up (about 15 minutes, on a computer)

**1. Create the bot**
1. Go to https://discord.com/developers/applications and press **New Application**.
2. **Installation**: set the install link to **None** and save. **Bot**: turn **Public Bot** off. Name it Wilson and use `homebase/assets/server/bot_logo.png` as its picture.
3. **Bot**: press **Reset Token** and copy it. Treat it like a password: it goes only in `.env` or in GitHub's secrets.
4. **General Information**: copy the **Application ID**.

**2. Invite it.** Put your Application ID in this link and open it:

```
https://discord.com/oauth2/authorize?client_id=YOUR_APPLICATION_ID&scope=bot+applications.commands&permissions=2269400858225680
```

**3. Get your server's id.** In Discord: Settings > Advanced > turn on **Developer Mode**. Then right-click the server > **Copy Server ID**.

**4. Run it** on a machine that stays on. To host it for free, follow [Host it on Railway](#host-it-on-railway), then go to step 5.
For your own server or Raspberry Pi:

```
git clone https://github.com/ShortBaldFatNoCareer/homebase && cd homebase
cp .env.example .env        # fill in DISCORD_TOKEN, GUILD_ID and TIMEZONE
docker compose up -d --build
```

Without Docker (Python 3.11+): `pip install -r requirements.txt`, then `python -m homebase`.

**5. In Discord**
1. `/join` to add yourself, then `/join partner:@them`.
2. `/setup` creates #📖・start-here (how it works and the house rules), #✅・today (the dashboard), #📅・calendar, #🧾・bills, #🎁・rewards, #💪・workouts-and-food, #💬・chat, #🛒・groceries and #📸・photos, visible to the two of you.
3. Press **Load starter chores and rewards**, or start from scratch.

## Everyday use

No need to remember commands. #✅・today is one message with Wilson, today and a button for each thing to do: tap what's done,
tap **➕ Add** to put something in, and **☰ More** for the rest. The commands below do the same and a little extra.

| | |
|---|---|
| Tapped by mistake | **↩️ Undo**, or `/undo` |
| Finish a chore | tap it in #✅・today, or `/chore done`. Can't choose? **🎲 Pick for me** |
| Say thank you | **💛 Thanks** under the list of what got done, in #💬・chat |
| Plan and cook | **🍽️ Plan dinner** then **🍳 Cooked**, or `/meal plan`, `/meal cooked`, `/meal shop` |
| Recipes | **📖 Recipes** in #🛒・groceries or under **🍎 Food**: save one, plan it, put what it needs on the list, or write down that you had some |
| Shopping | tap items in #🛒・groceries, or `/grocery add milk, eggs, 2 bread` |
| Workouts | **💪 Workout** in #✅・today or #💪・workouts-and-food, or `/fit log`. Pick or write a plan with **📝 My plan**, and it shows what's next |
| Food and water | **🍎 Food** in #💪・workouts-and-food. For calories, protein, carbs and fat, turn them on under **👀 What I share**: Wilson looks a food up by name, or you type the label |
| Your graphs | **📈 Progress** in #💪・workouts-and-food: workouts, your plan, one exercise over time, food, macros and weight |
| Bills | **✅ Paid** in #🧾・bills: how much, and who paid. **💸 Paid back** settles what one owes the other. Or `/bill add`, `/bill paid`, `/bill payback`, `/bill chart` |
| Calendar | tap **➕ Add event** or **✏️ Change or remove** in #📅・calendar, or `/event add`, `/event change`, `/event remove`, `/event agenda`, `/event export` |
| Google Calendar | [connect one](#connect-google-calendar) and plans go both ways |
| Projects | **☰ More** > Projects, or `/project new`, `/project task`, `/project view` |
| Photos | **📷 Add a photo** in #📸・photos, or `/photo add`, `/photo browse` |
| Spend points | **Get** in #🎁・rewards, or `/store browse` |
| Wilson | `/wilson fed`, `walked`, `groomed`, `see`, `treat`, `pet`, `shop`, `scrapbook` |
| You | **☰ More** has notes, your points, this week, all chores and how to change them, away and the shared goal, or `/note`, `/me`, `/recap`, `/away` |

Schedules are `once`, `daily`, `every:3`, `weekly:mon,thu`, `monthly:15` or `yearly:03-14`.

## How points work

- Chores pay what you set (1-50). Cooking dinner pays 20. A workout of 10+ minutes pays 10, once a day, up to 5 a week, plus 15 for hitting your own weekly target. Project tasks pay 1-20.
- If the household earns 400 in a week, you both get 25 more. There is no weekly winner, and nothing takes points away for a missed chore.
- Points land at once. Either of you can undo what the other tapped, for 48 hours.
- Buying a reward takes the points right away. Your partner marks it fulfilled or declines it, and declining refunds it.
- Levels come from everything you've earned, so spending never lowers them.

## Wilson

His mood follows what the household earned over the last three days: Napping, Content, Happy, then Zoomies. A treat costs 5 points and gives him a boost,
up to two a day each. He has a bandana for every season and holiday and changes by himself. Other outfits cost 80 to 600 points and belong to both of you. He is never sad, hungry or disappointed. On a slow day he naps.

## Privacy

Your weight, your exercises and what you lifted, and your calories, macros and targets are shown only to you. Your food is private unless you share it, and you can
keep your workout plan private too: both are under **👀 What I share**, which can also delete your food log. Looking up a food happens inside the bot, in a list
from the U.S. Department of Agriculture's [FoodData Central](https://fdc.nal.usda.gov/), so nobody else learns what you eat. All of it is still stored in the database file, so whoever runs the
computer can read them, along with everything else. `/fit delete_weight` removes your weight from the live database; daily backups drop off after 14 days.

## Backups

The bot copies its database to `backups/` next to it every night and keeps 14. To restore, stop the bot, replace `homebase.db`
with a backup (delete `homebase.db-wal` and `homebase.db-shm` if present) and start it again. Photos live in Discord, not in the backup.

## Host it on Railway

`.railway/railway.ts` defines the service and its disk, and the **deploy** workflow in GitHub Actions applies it and sends the bot.
Railway's [Free plan](https://docs.railway.com/pricing/free-plan) includes $5 of usage a month without a card, and stops the bot if that runs out.

1. Sign in to [Railway](https://railway.com) with GitHub.
2. In the GitHub repository, open **Settings** > **Secrets and variables** > **Actions** and add these secrets:

   | Secret | Value |
   |---|---|
   | `RAILWAY_API_TOKEN` | A token from [Railway's tokens page](https://railway.com/account/tokens), with **No workspace** selected |
   | `DISCORD_TOKEN` | Your bot token |
   | `GUILD_ID` | Your server id |

3. If you don't live in New York time, change `TIMEZONE` in `.railway/railway.ts`.
4. Open **Actions** > **deploy** > **Run workflow**. Run it again to install a new version.
5. New accounts start with a 30-day trial. When it ends, choose the Free plan in Railway and run the workflow again. If you don't, Railway deletes the disk 30 days later.

The bot's log is in Railway, under the **wilson** service.

## Connect Google Calendar

Optional and free. Plans then go both ways between #📅・calendar and one Google calendar the two of you share, within about two minutes.
Wilson signs in as a robot with its own address. It sees only the calendar you share with it, never your other ones.

**1. Make the robot** (on a computer, about five minutes)
1. Open [Create a project](https://console.cloud.google.com/projectcreate), name it `wilson`, leave **Location** on **No organization** and press **Create**. No card is needed.
2. Open the [Google Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com), check that `wilson` is picked at the top and press **Enable**.
3. Open [Service accounts](https://console.cloud.google.com/iam-admin/serviceaccounts), press **Create service account**, name it `wilson`, press **Create and continue**, then **Done**. It needs no role.
4. Copy its email address, then click it and open **Keys** > **Add key** > **Create new key** > **JSON** > **Create**. A file downloads. Treat it like a password.
   If Google says that key creation is disabled, the project is inside an organization. Make it again with **No organization**.

**2. Share a calendar with it**
1. In [Google Calendar](https://calendar.google.com/calendar/r/settings/createcalendar) make a new calendar, for example `Our house`.
2. In its settings, under **Shared with**, add the robot's address with **Make changes and see event details**. Add your partner the same way.
3. Further down, under **Integrate calendar**, copy the **Calendar ID**.

**3. Tell Wilson.** Add two [secrets in GitHub](../../settings/secrets/actions) and run the **deploy** workflow. On your own server they go in `.env`, where the file has to be on one line:
`python -c "import json,sys; print(json.dumps(json.load(open(sys.argv[1]))))" key.json` prints it that way.

| Secret | Value |
|---|---|
| `GOOGLE_SERVICE_ACCOUNT` | Everything in the downloaded file |
| `GOOGLE_CALENDAR_ID` | The calendar ID, which ends in `@group.calendar.google.com` |

A small line in #📅・calendar says that it works, or what is still wrong. Then delete the downloaded file.
To disconnect, delete both secrets in GitHub and both variables in Railway. Nothing is removed on either side.

## Development

`pip install -r requirements-dev.txt && python -m pytest`. Rules live in `homebase/core`, Discord code in `homebase/cogs`,
the design and the reasons behind it in `docs/SPEC.md`, and what the server should feel like in `docs/SERVER_PLAN.md`.
