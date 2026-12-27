# Google Calendar: the plan

The goal: plans added in Discord show up in the Google Calendar app on both phones, and the other way round, without either person's other events being seen.

## Ways to connect

| | Both ways | Setup for two people | Other events stay private | Free on Railway |
|---|---|---|---|---|
| **A shared calendar and a service account** (chosen) | Yes, about 2 minutes | One person, about 10 minutes, once. The partner accepts a shared calendar | Yes. The robot sees only the calendar shared with it | Yes. No web address needed |
| Signing in with Google | Yes | Each person signs in, and the app needs a consent screen | Depends on what is asked for, usually every calendar | Yes, but a sign-in lasts 7 days while the app is in testing, and since October 2026 people report that [Publish is greyed out for personal apps](https://discuss.google.dev/t/google-auth-platform-publish-app-disabled-for-external-testing-personal-use-oauth-app/402925) |
| Calendar links (.ics feeds) | No. Two links, each read only | Easy | Anyone with the link can read it | Wilson would need a public web address, and Google rereads a feed when it likes, often many hours later |
| A script in Google Apps Script | Yes | Paste code and publish it as a web address | It would hold the whole account's calendars unless limited with care | Yes, but it is a second program to look after |

The Calendar API costs nothing up to [a million calls a day](https://developers.google.com/workspace/guides/quota-pricing). Wilson makes about 800.
A service account's key can be blocked by an organization's policy, so the project is made with **No organization** ([Google's explanation](https://docs.cloud.google.com/iam/docs/troubleshoot-org-policies)).

## How it stays the same

Every two minutes, and a few seconds after a change here, Wilson reads the whole shared calendar and compares three things for each event: ours, Google's, and what
each side said when they last agreed. The side that differs from its own last word is the one that changed.

| What happened | What Wilson does |
|---|---|
| Changed on one side | Copies just that: the title, the place, or when it is |
| Different things changed on both sides | Keeps both |
| The same thing changed on both sides | Keeps Google's, and the post in the chat says what changed |
| Removed on one side | Removes it on the other, even if it was edited there |
| Missing from Google's list | Asks Google for that event first, because the list can lag. An unreachable or unshared calendar removes nothing |
| Bot stopped in the middle | The next round picks up. The id for Google is chosen and stored before sending, so nothing is added twice |
| Another calendar is connected | Starts over and joins the two. Nothing is removed |

The first round joins both calendars quietly. An event with the same title, day, time and repeat on both sides becomes one. Past events aren't copied.

Google can say more than our own schedules, so events learned to last for days, to skip a date, and to repeat in the calendar standard's own words (`rrule:`).
One occurrence that was moved in Google is an event of its own here.

A series made in another time zone keeps the clock time of its first day here, so it can be an hour off in the weeks when only one of the two has changed its clocks.

## What it leaves out

- Events marked private in Google are never read into Discord, and neither are repeats that Wilson can't follow, such as hand-picked dates.
- Notes, guests, colours and Google's own reminders stay in Google. Changing an event here leaves them alone.
- Bills and chores don't go to Google.
- "Changed one of the series" can be done in Google. Here a change is for the whole series, as before.
