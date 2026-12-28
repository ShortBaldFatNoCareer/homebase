# Homebase

A private Discord bot for a two-person household, themed around their dog Wilson. Read `docs/SPEC.md` (the Decisions section wins over the rest)
before changing rules, and `docs/SERVER_PLAN.md` before changing what people see.

## Layout
- `homebase/core/`: all the rules. Pure Python, no discord import. Functions take `conn` first, and `now` or `today` when time matters.
- `homebase/cogs/`: the thin Discord layer. A new cog must be added to `COGS` in `homebase/bot.py`.
- `homebase/ui.py`: shared buttons, views and modals. Always use these, so the members-only check applies.
- `homebase/feed.py`: the running post in #home. Say small things with `feed.add` or a plain `bot.post("home", text)`, never with a post of their own.
- `homebase/google.py` talks to Google Calendar, `core/google.py` decides what goes where. Read `docs/GOOGLE_CALENDAR.md` first. `tests/live_google.py` tries it on the real Google, in a calendar it deletes (the `google test` workflow).
- `homebase/icons.py`: his own emoji. Write ordinary emoji and `ui.bar`; the shared helpers swap his in on the way out. A new drawing needs a line in `STANDS_FOR`.
- `homebase/charts.py`: graphs. `homebase/cards.py`: picture cards of progress, each with its alt text. `homebase/assets/`: his pictures. `tools/draw_<folder>.mjs` draws each folder from the parts in `tools/wilson.mjs` (him) and `tools/props.mjs` (things). Edit the scripts, never the PNGs.
- `homebase/core/lookup.py` and `core/ingredients.py`: what is in a food, from lists that `tools/build_foods.py` makes from USDA data and `tools/ingredients.txt`. Never edit the lists.
- `.railway/railway.ts`: the hosting, as code. `.github/workflows/deploy.yml` applies it and sends the bot. The workflow's log is public, so never print a secret or the bot's log.

## Rules that prevent real bugs
- Writes go through `db.tx`. Never `await` inside one.
- Points only change through `points.earn`, `spend` and `reverse`. Every ledger `ref` is unique, and undo bumps `rev`, so nothing pays twice.
- Database changes: append a script to `MIGRATIONS` in `core/db.py`. Never edit an existing one.
- Buttons on lasting messages are `GatedButton`s registered with `bot.add_dynamic_items`, so they survive a restart.
- `defer()` before charts, uploads or fetches. Discord allows 3 seconds.
- The dashboard is one Components V2 message: at most 40 components and 4000 characters, no embeds. Nothing else stays in its room, the calendar or the guide: use `ui.tell_both`.
- Raise `UserError` with a friendly sentence for anything a person can cause.
- Weight is private: self-only replies, never in a post, the dashboard or a recap. So are exercises and what someone lifted, calories, macros and targets, and food unless they share it.

## Product rules
- Tap first. Every daily action has a button, and people should never need to remember a command.
- Quiet: no pings from 9 PM to 8 AM, and posts are silent unless someone needs to act.
- Kind: no ranking the two people, no guilt, no lost points for missed chores.
- Wilson is a small black and white dog with a white blaze, long black ears, a pale scruffy muzzle, a feathery white tail and a bandana for every season.
  His neck, shoulders and chest are white. His sides, rump and the base of his tail are black. The white streak over his back shows on his left; his right side is one long black patch.
  He is never sad, hungry, sick or disappointed. On a slow day he naps.

## Development workflow: pstack
For every change to code or tests, follow [pstack](https://github.com/cursor/plugins/tree/main/pstack)'s `poteto-mode` without being asked. Skip it for questions and docs-only edits.
1. Cloud sessions start without it, so run this from the repo root first. It is safe to repeat:
   `claude plugin marketplace add cursor/plugins && claude plugin install pstack@cursor-plugins --scope project`
2. Read `~/.claude/plugins/cache/cursor-plugins/pstack/<newest version>/skills/poteto-mode/SKILL.md` and the Claude Code adapter it links to, then follow the playbook that fits. Read the files: the `Skill` tool refuses most pstack skills.
3. If the `pstack:` agents are not loaded yet, use a `general-purpose` agent and tell it to read the matching file in pstack's `agents/` folder.

The person's instructions and this file win over pstack, including on when to ask first, how PRs merge and what stays private.

## Working here
- `pip install -r requirements-dev.txt`, then `python -m pytest -q`. `tests/test_flows.py` drives real discord.py against a fake Discord: add each new flow there.
- `tests/live.py` runs every command and most buttons against the real server, in temporary rooms it deletes. Start the `live test` workflow on your branch, and add new features there too. Its log is public. On a branch the run itself stays green so nobody is emailed: read the `live-test` mark on the commit, which must be green before you merge.
- Branch, open a PR, wait for checks (tests on Python 3.11 and 3.13, plus the Docker build), then squash-merge. Never push straight to `main`.
- Write the least code that fully solves the problem. Reuse helpers, and add no options nobody asked for.
- Have a separate reviewer try to break anything that touches points, money, dates or what people see.
- The repo may be public: never commit tokens, `.env`, the database, personal photos or details about the household.
