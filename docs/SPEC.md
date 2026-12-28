# Homebase: design

One Discord bot for a two-person household (a couple), on their private server. Python 3.11+, discord.py 2.x,
stdlib sqlite3, matplotlib, python-dateutil. No web server, no other services, one process, one SQLite file.
Audience: two people on phones. Every daily action must be one tap or one short slash command.

## Architecture
- `homebase/core/*`: ALL rules. Pure Python, no discord import, synchronous, fully tested. Functions take a `sqlite3.Connection` first
  and an explicit `now: datetime` (aware, household tz) or `today: date` wherever time matters. Never call datetime.now() in core.
- `homebase/charts.py`: matplotlib (Agg, OO `Figure` API, no pyplot) -> PNG `BytesIO`.
- `homebase/cogs/*`: thin Discord layer: parse, call core, render embeds/buttons.
- SQLite calls are sync on the event loop (microseconds at this scale). Chart renders go through `asyncio.to_thread` with plain data, never a connection.
- Money is integer cents. Dates are ISO text `YYYY-MM-DD`, timestamps ISO text UTC. Discord ids are INTEGER.

## Core rules
**Members**: `/join` registers a person. Max is not hard-coded, but approvals mean "any member other than the actor". With one member, approvals self-resolve.
**Points**: append-only `ledger(user_id, delta, kind, ref, note, created_at)`, UNIQUE(kind, ref) where ref not null = idempotency
  (double taps cannot double pay). Balance = SUM(delta). XP = SUM of earned deltas (never falls when spending). Level from XP: level n needs 50*n*(n-1) XP.
  Undo/refund are compensating rows, never deletes.
**Chores**: template (name, points, recurrence, assignee or anyone/rotating) + instances (due date, status open/done/skipped, done_by).
  One open instance per chore at a time: overdue ones do not pile up. Completing late still earns; no negative points ever.
  Completing schedules the next instance. Streak = consecutive days with >=1 completed chore/workout.
**Recurrence**: once | daily | every:N (N days after completion) | weekly:mon,thu | monthly:15 (clamped to month end).
**Store**: rewards (name, cost, optional stock, optional cooldown days). Buying deducts at once and creates a redemption `pending`;
  the OTHER person fulfils it, or declines (automatic refund). Buyer can cancel while pending (refund).
**Shared goal**: a joint pot both contribute points to (e.g. "Weekend trip, 2000 pts").
**Meals**: weekly plan by date+slot (breakfast/lunch/dinner), optional cook; recipes with ingredients; "add ingredients to grocery list". Marking dinner cooked earns points.
**Groceries**: shared list with check-off buttons, dedupes case-insensitively, clear bought.
**Fitness**: log workout (type, minutes, note), optional weight/measurement log (private), weekly workout target per person, a workout plan and a food log (24).
**Bills**: name, amount (may vary), due rule, autopay flag, who pays; mark paid (records the actual amount); reminders 3 days/1 day/day of/overdue. Monthly spend graph by category.
**Calendar**: events with date/time/location, optional recurrence; daily agenda; mirrored as a native Discord scheduled event when possible.
**Projects**: project with tasks (points each), progress bar, notes, status.
**Photos**: `/photo add` with attachment, caption, optional album/project; bot reposts to #photos; index stores channel+message id
  (Discord CDN links expire, so refetch the message for a fresh URL).
**Dashboard**: one auto-updating pinned Components V2 message in #dashboard: Wilson, a button per chore due, dinner, one bill due, events, the week together, points. Morning digest at a set hour; weekly recap Sunday evening with charts and the week's winner.
**Achievements**: small fixed list (first chore, 7-day streak, 30-day streak, level 5, 100 chores...) announced once.

## Setup
`/setup` (Manage Server) creates a category + channels idempotently, stores channel ids in settings, posts the dashboard. Bot needs no privileged intents.
Backups: daily `sqlite3` online backup kept for 14 days.

## Decisions (settled by two adversarial reviews; these override anything above)
1. **No pre-approval.** Points land at once and show in #home. Either person can take a chore, meal, task or care for Wilson back for 48 h, from ↩️ Undo on the dashboard. Undo is the only dispute mechanism.
2. **No winner, no ranking.** Recap shows the household total first, then each person against their own past weeks. If the household earns
   400+ in a Mon-Sun week, each member gets +25 (`bonus`). No negative points, no shaming words. Overdue items collapse to one calm line.
3. **Caps.** Chores 1-50 pts, max 200 chore pts per person per day (completion still records, pays the remainder or 0). Recurring instances can be done
   at most 1 day early (daily: not early). Workout: >=10 min to pay, flat 10, once per day, max 5 paid per Mon-Sun week. Hitting own weekly target (1-5) pays +15 once per week.
   Meals: cooking pays 20 once per date+slot, dinner only. Project tasks 1-20 pts, max 60 per person per week. Bills, photos, weight: never pay.
   Creating or editing anything with points posts to #home.
4. **Weight** is self-only: ephemeral replies, no `user` option, keyed on the caller, never on dashboard/digest/recap/feed. `/fit delete_weight` wipes it.
   Say plainly that whoever runs the bot's computer can read the database file.
5. **Bills** are reminders, a record and one total of who owes whom (22). Reminders: 3 days, 1 day, day of, then one line in the digest. Autopay: only a day-of "confirm the amount".
6. **Away**: `/away` for one person or the household, max 30 days, may start up to 3 days ago. Household away: chores hidden and moved to the return day, streaks freeze.
   One person away: their streak freezes, rotation skips them, their assigned chores show as "anyone".
7. **Channels**: #guide, #dashboard, #calendar, #bills, #rewards, #fitness and #groceries (bot-only posts, one living message each), #home (talk, digest, activity, recap, commands), #photos. Groups: chore, store, meal, grocery, fit, bill, event, project, photo;
   top level: /setup /join /me /undo /away /recap. Cut: reward stock and cooldown, albums, body measurements.
8. **Time**: household day rolls over at 03:00 local. No pings 21:00-08:00. Digest 08:00 (catch-up window 6 h). Recap Sunday 19:00 (until Monday 23:59). Jobs keyed (job, period).
9. **Security**: GUILD_ID required, max 2 members, every command/button/modal gated on guild + membership. `/join` for the first person needs Manage Server;
   the second is added by the first with `/join @partner`. Channels visible only to members and the bot. `allowed_mentions` none by default.
10. Transactions only through `db.tx`. Instances carry `rev`, included in ledger refs and button ids.
11. Native Discord events mirror only the next occurrence; failure there never affects our own event. A copy Discord won't delete is remembered and tried again
    every night, and one that someone cancels in Discord isn't made again until the event changes or its next occurrence comes up.
12. **Nothing else stays in a room that is one living message.** A button there answers privately, and what both should see goes to #home (`ui.tell_both`).
13. **Dreams** are the household's: 20 activity points per person at home earns that night's dream, settled once after the 03:00 rollover, and an undo
    never takes one back. No points come from them. Places with the fewest finds come first, so the first ten are ten new postcards.
14. **Thanks** carry no points and no ping. One per person and post, for the other person, never counted per person in public.
15. **Left out on purpose**, after looking at similar apps: rooms with dirt meters (long setup, and a red bar is guilt), weekly winners, and anything
    that needs upkeep of its own.
16. **The calendar has a room**, because a line on the dashboard was easy to miss. Its picture is drawn again only when something on it would look different.
    Editing is for the whole series, starting from the next occurrence, and changes only the boxes someone typed in. A reminder belongs to a time, so moving an event
    sends a new one and renaming it doesn't.
17. **New rooms**: when an update brings a room, a house that is already set up gets it the next time the bot starts. A room someone deleted comes back only with `/setup`.
18. **Pictures are for moments**: a level, a badge, a goal reached, the day's last chore, bedtime, the week in review, someone joining, a pet and a treat. Everyday lines stay
    text, so #home is quick to read. Only a few of the pictures move.
19. **The guide has the top room.** Its words live in `cogs/guide.py`, and the message updates itself after a deploy. A change to what people tap goes in there too.
20. **Each thing has one obvious room**, and the name says what you do there. Points are spent in the rewards room, so the dashboard has Undo where Store was.
    A room we rename is renamed on a house that is already set up, unless someone chose its name themselves (`OLD_LOOKS`).
21. **No room is ever empty.** Groceries and photos start with a message that says what to tap. Without the message content intent Wilson can't see
    pictures dropped into the photos room, so only ones added with the button come back as memories.
22. **Splitting bills**: whoever paid is owed the other's part. It's half each unless the bill says otherwise (`split_user` pays `split_pct` percent). What a payment leaves
    owed is kept on the payment, so a later change to the split doesn't touch it and undoing it takes it back. Paybacks only go against the total, up to what is owed.
    One total for all bills. It is never in the recap or pinged about, and a bill paid while one person lives here alone is owed to nobody.
23. **#home has one running post** for small things (`feed.py`): a line each, under each other, so ten taps are one message and the talk stays in view. It starts again
    each day, when somebody has written since, and when it is full. Whoever tapped gets a private answer with Undo and We did it together. An undone line is removed.
    What needs someone, or is a moment with a picture, still gets its own post. `bot.post("home", text)` with nothing else joins the running post by itself.
24. **Wilson's own emoji** (`icons.py`) belong to the bot, are uploaded at startup under a name that marks what is in the file, and stand in for ordinary emoji and ▰▱ bars.
    Until they are there, where they would make a message too long, and in posts that ping (a phone's notification spells them out), the ordinary ones show.
25. **Progress is a picture card** (`cards.py`): the week in the recap, your own under My points, the shared goal in the rewards room, a month of bills. Each has its alt text.
    The dashboard keeps only what there is to spend; levels, badges and streaks are private, so nothing next to a name reads as a ranking.
26. **Google Calendar**: one shared calendar, both ways, through a service account that sees only that calendar. Each thing (title, place, when) that changed on one side
    is copied to the other. If both changed the same one, Google's stays. A removal wins over an edit. Google is never the reason an event disappears unless Google
    says that very event is gone. Events marked private there are never shown here. What was compared and why is in `docs/GOOGLE_CALENDAR.md`.
27. **Workout plans and food** have one room, and everything tapped there is answered privately.
    - A plan is one piece of text with one format, for the plans to start from, your own and changing either. It is parsed when it's read.
    - The next day of the plan follows from the newest workout logged from it, so nothing about the rotation is stored and an undo needs nothing extra.
      Changing a plan keeps your place in it, and a new plan starts at its first day. A missed day simply waits: nobody is told and nothing is lost.
    - A planned workout is logged by the same rules as any other, so it pays the same and has the same caps (3).
    - Both people see the name of the day, unless its owner keeps the plan private: then it is stored as "Workout", so that no post, undo or recap can name it.
      Turning that on renames the ones already logged too. Nothing shows as planned while someone is away.
      Exercises, the weights lifted, personal bests, calories, macros and targets are self-only like body weight (4).
    - Food earns nothing and has no streaks, reminders or opinions, so that it never turns into a score. It is private until its owner shares it,
      which is asked once. Then the room shows what they had that day and their water. It is never posted, pinged about, or in the digest, tuck-in or recap.
    - Calories, protein, carbs and fat are off until someone turns them on for themselves, and aren't asked for while they're off. Earlier ones stay, hidden, until the food log is deleted.
      With them on, a food is looked up by name in a list that ships with the bot (`core/lookup.py`, from the USDA's free FNDDS), or typed from a label. Nothing is sent anywhere.
      A day adds up only what has a number and says so when something hasn't. A daily target is set by its owner or not at all, calories never below 1,200, and passing one looks like reaching it.
    - Progress on a plan counts days done from it this week, next to the days it has. It pays nothing extra, and a personal best is a private cheer, so nobody trains for points.
    - The plans to start from are gentle and general, and a new plan always comes with a line that says they aren't medical advice.
28. **Recipes** belong to both people, and who ate what stays in each person's own food log. An ingredient is kept as it was typed and read when needed (`core/ingredients.py`).
    - What one serving holds is worked out from raw ingredients, or typed by hand. An ingredient that can't be read or weighed is left out and said, never guessed.
      Typed numbers go when the ingredients or servings change. Only someone who follows macros sees any of it, with how each line was read.
    - Shopping for a recipe ticks everything, and people untick what is at home. There is no pantry to keep up. What waits on the list already stays as it is.
    - Planning a dinner answers with a button to its ingredients.
