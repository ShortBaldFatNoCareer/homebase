"""Every feature against a real Discord server: python -m tests.live, with DISCORD_TOKEN and GUILD_ID set.

Discord only lets people press buttons, so presses and commands are made up here, as in test_flows. Everything the bot
answers or posts goes to the real API, in temporary rooms that are deleted at the end. The people are made up too, so
nobody is pinged, and the database is a throwaway. Prints step names only: the log may be public.
"""
import asyncio
import copy
import json
import logging
import os
import sys
import traceback
from datetime import datetime, timedelta
from pathlib import Path

import discord
from discord.http import Route
from discord.webhook.async_ import AsyncWebhookAdapter

from homebase import icons, ui
from homebase.bot import CHANNELS, HomebaseBot
from homebase.cogs import household
from homebase.cogs.google import IN_STEP
from homebase.cogs.quick import TOPICS
from homebase.config import Config
from homebase.core import achievements, db, dreams, points, prefs, wilson
from homebase.core.errors import UserError

from . import test_flows
from .conftest import ANN, BEN, TZ
from .test_flows import STRANGER, FakeDiscord, check_message, nested, shown, values

CATEGORY = "🧪 Wilson test"
MADE_UP = {ANN, BEN, STRANGER}


def buttons(message):
    """Everything in it that can be pressed or picked from."""
    return [i for i in nested(message.get("components") or []) if "custom_id" in i]


class LiveDiscord(FakeDiscord):
    """FakeDiscord's people, with real rooms and messages behind them."""

    def __init__(self, bot, request):
        super().__init__(bot)
        self.discord, self.made_events, self.used, self.refused, self.ids_sent = request, 0, set(), [], {}

    def attachment(self, name):
        return self.picture

    async def request(self, route, *, form=None, **kwargs):
        """Call Discord silently, with stand-in button ids. The running bot shares this account, so it must not know these buttons."""
        body = json.loads(form[0]["value"]) if form else kwargs.get("json")
        if body and (route.method, route.path) == ("POST", "/channels/{channel_id}/messages"):
            body = {**body, "flags": body.get("flags", 0) | 4096}  # silent: the owner sees these rooms too
        if isinstance(body, dict):  # moving rooms sends a list
            body = copy.deepcopy(body)
            for item in buttons(body):
                stand_in = f"live-test:{len(self.ids_sent)}"
                self.ids_sent[stand_in], item["custom_id"] = item["custom_id"], stand_in
            if form:
                form = [{**form[0], "value": json.dumps(body)}, *form[1:]]
            else:
                kwargs["json"] = body
        if form:
            kwargs["form"] = form
        data = await self.discord(route, **kwargs)
        if isinstance(data, dict):
            for item in buttons(data):
                item["custom_id"] = self.ids_sent.get(item["custom_id"], item["custom_id"])
        return data

    async def rest(self, route, *, files=None, form=None, **kwargs):
        url = route.url.split("/api/v10")[1].split("/")
        if route.path == "/guilds/{guild_id}/members/{member_id}" and int(url[-1]) in MADE_UP:
            return test_flows.member(int(url[-1]))
        body = kwargs.get("json")
        if body and "permission_overwrites" in body:  # Discord doesn't know the made-up people
            body["permission_overwrites"] = [o for o in body["permission_overwrites"] if int(o["id"]) not in MADE_UP]
        if (route.method, route.path) == ("POST", "/guilds/{guild_id}/scheduled-events"):
            body["description"] = CATEGORY  # how tidy knows it
            self.made_events += 1
        data = await self.request(route, files=files, form=form, **kwargs)
        if (route.method, route.path) == ("POST", "/guilds/{guild_id}/channels"):
            self.channels[int(data["id"])] = data
            self.bot._connection.parse_channel_create(data)
        elif (route.method, route.path) == ("POST", "/channels/{channel_id}/messages"):
            self.messages[int(data["id"])] = data
        elif (route.method, route.path) == ("PATCH", "/channels/{channel_id}/messages/{message_id}"):
            self.messages[int(data["id"])].update(data)
        elif (route.method, route.path) == ("DELETE", "/channels/{channel_id}/messages/{message_id}"):
            self.messages.pop(int(url[-1]), None)
        return data

    def was_refused(self):
        """The bot was right to say no just now, exactly once. Any other refusal fails the step."""
        assert len(self.refused) == 1, f"expected one refusal, got {self.refused}"
        self.refused.clear()

    async def deliver(self, method, channel, body, files, message=None):
        """Send what an interaction would have shown as an ordinary message, so Discord checks it."""
        hidden = body.get("flags", 0) & 64
        body = {k: v for k, v in body.items() if k != "flags"} | ({"flags": body["flags"] & ~64} if body.get("flags", 0) & ~64 else {})
        check_message(body, files, [a["filename"] for a in (message or {}).get("attachments", [])])
        for f in files:
            f.reset(seek=True)
        path = "/channels/{channel_id}/messages" + ("/{message_id}" if message else "")
        route = Route(method, path, channel_id=channel, **({"message_id": message["id"]} if message else {}))
        if files:
            form = [{"name": "payload_json", "value": json.dumps(body)}]
            form += [{"name": f"files[{i}]", "value": f.fp, "filename": f.filename, "content_type": "application/octet-stream"}
                     for i, f in enumerate(files)]
            data = await self.request(route, form=form, files=files)
        else:
            data = await self.request(route, json=body)
        kept = message if message is not None else data
        hidden = hidden or kept.get("flags", 0) & 64
        kept.update(data)
        kept["flags"] = kept.get("flags", 0) | hidden
        self.messages[int(kept["id"])] = kept
        return kept

    async def webhook(self, route, *, payload=None, multipart=None, files=None, params=None):
        files = files or []
        if multipart:
            payload = discord.utils._from_json(multipart[0]["value"])
        parts = route.url.split("/api/v10")[1].split("/")
        reply = self.replies[parts[3]]
        if not route.path.startswith("/interactions/"):
            assert reply.callback is not None, "followup before any response"
            if route.path.endswith("@original"):
                reply.messages.append(await self.deliver("PATCH", reply.channel, payload, files, reply.original))
                return reply.original
            if reply.callback["type"] == 5 and reply.original is None:
                payload = {**payload, "flags": payload.get("flags", 0) | reply.thinking}
            message = await self.deliver("POST", reply.channel, payload, files)
            reply.original = reply.original or message
            reply.messages.append(message)
            return message
        kind, data = payload["type"], payload.get("data") or {}
        if kind not in (4, 7):
            return await super().webhook(route, payload=payload, files=files)
        assert reply.callback is None, "interaction answered twice"
        reply.callback = payload
        if kind == 4:
            reply.original = await self.deliver("POST", reply.channel, data, files)
        else:
            reply.original = await self.deliver("PATCH", int(reply.source["channel_id"]), data, files, reply.source)
        reply.messages.append(reply.original)
        return {"interaction": {"id": parts[2], "type": 2}, "resource": {"type": kind, "message": reply.original}}

    async def _send(self, kind, uid, data, *, channel=None, **kwargs):
        channel = self.lobby if channel in (None, test_flows.LOBBY) else channel
        if kind == 2:
            sub = data["options"][0] if data["options"] and data["options"][0]["type"] == 1 else None
            self.used.add(data["name"] + (f" {sub['name']}" if sub else ""))
        reply = await super()._send(kind, uid, data, channel=channel, **kwargs)
        assert uid == STRANGER or "private household bot" not in reply.text, "a member was turned away"
        return reply


STEPS = []


def step(f):
    STEPS.append(f)
    return f


async def pick(live, cmd, option, words="", **options):
    """The value of the first suggestion containing `words`."""
    return next(c["value"] for c in await live.suggest(ANN, cmd, option, **options) if words in c["name"])


@step
async def setup_and_join(bot, live):
    panel = (await live.command(ANN, "setup")).messages[-1]
    await live.click(ANN, panel, "Join the house")
    await live.click(ANN, panel, 5, values=[str(BEN)])
    await live.click(ANN, panel, "starter")
    await live.command(ANN, "join", partner=BEN)
    live.was_refused()  # already in
    welcome, = live.in_channel("home")[:1]
    assert "Welcome home!" in welcome["content"] and welcome["attachments"]
    names = {c["name"] for c in live.channels.values()}
    assert {title for title, _ in household.LOOKS.values()} <= names, "a room has another name"
    helped = await live.click(BEN, welcome, "Help")
    for topic in TOPICS:
        await live.click(BEN, helped.messages[-1], 3, values=[topic])
    await live.command(BEN, "help")


@step
async def his_emoji_and_bars_show(bot, live):
    await icons.load(bot)
    for start in range(0, len(icons.STANDS_FOR), 20):
        text = icons.dress(" ".join([*list(icons.STANDS_FOR)[start:start + 20], ui.bar(3, 10)]))
        assert "▰" not in text, "his emoji were not uploaded"
        sent = await bot.get_channel(live.lobby).send(text)
        assert sent.content == text, "Discord changed an emoji it doesn't know"


@step
async def strangers_are_refused(bot, live):
    assert "private household bot" in (await live.command(STRANGER, "me")).text


@step
async def dashboard(bot, live):
    cog = bot.get_cog("Dashboard")
    await cog.refresh()
    await cog.refresh()
    board, = live.in_channel("dashboard")
    picture = next(i for i in nested(board["components"]) if i["type"] == 12)["items"][0]["media"]
    assert picture.get("width"), "Wilson isn't on the dashboard"
    for room in ("dashboard", "home"):
        cid = db.get_setting(bot.conn, f"channel:{room}")
        pins = await live.request(Route("GET", "/channels/{channel_id}/pins", channel_id=cid))
        assert pins, f"nothing is pinned in {room}"
    cid = db.get_setting(bot.conn, "channel:dashboard")
    left = await live.request(Route("GET", "/channels/{channel_id}/messages", channel_id=cid))
    assert [m["id"] for m in left] == [board["id"]], "something else is in Wilson's room"
    for label in ("Wilson", "Add", "More", "Pick for me"):
        await live.click(ANN, board, label)
    opened = await live.click(BEN, board, "Workout")
    await live.submit(BEN, opened, "Gym", "45", "")
    await live.submit(BEN, await live.click(BEN, board, "Plan dinner"), "Pasta test", "", "me")
    await cog.refresh()
    posts = len(live.in_channel("home"))
    cooked = (await live.click(BEN, board, "Cooked")).messages[-1]
    post = live.in_channel("home")[-1]
    assert len(live.in_channel("home")) == posts and "Gym" in post["content"], "small things didn't share one post"
    await live.click(ANN, post, "Thanks")
    assert "Ann says thanks" in post["content"]
    await live.click(BEN, cooked, "Undo")
    assert "Pasta test**" not in post["content"]
    bot.conn.execute("DELETE FROM meals")


@step
async def old_dashboard_is_replaced(bot, live):
    """The change from the embed that was live before."""
    old = await bot.home_channel("dashboard").send(embed=discord.Embed(title="Old dashboard test"))
    db.set_setting(bot.conn, "dashboard:message", old.id)
    bot.conn.execute("DELETE FROM settings WHERE key='dashboard:format'")
    for message in live.in_channel("dashboard"):
        if int(message["id"]) != old.id:
            await bot.home_channel("dashboard").get_partial_message(int(message["id"])).delete()
    await bot.get_cog("Dashboard").refresh()
    left = await live.request(Route("GET", "/channels/{channel_id}/messages", channel_id=bot.home_channel("dashboard").id))
    # private answers from the steps before are ordinary messages here, so look for dashboards only
    boards = [m["id"] for m in left if m.get("pinned") or m["id"] == str(old.id)]
    assert boards == [db.get_setting(bot.conn, "dashboard:message")], "not exactly one dashboard"


@step
async def more_menu(bot, live):
    menu = (await live.click(ANN, live.in_channel("dashboard")[0], "More")).messages[-1]
    await live.submit(ANN, await live.click(ANN, menu, "Note"), "coffee is on", "")
    listed = (await live.click(ANN, menu, "All chores")).messages[-1]
    asked = (await live.click(ANN, listed, "Change a chore")).messages[-1]
    await live.click(ANN, asked, 3, values=[live.button(asked, 3)["options"][0]["value"]])
    filled = await live.click(ANN, asked, "Change")
    boxes = [row["components"][0].get("value") for row in filled.callback["data"]["components"]]
    await live.submit(ANN, filled, *boxes[:2], "7", boxes[3])
    for label in ("My points", "This week", "Old photo", "Wilson picks dinner", "Help"):
        reply = await live.click(ANN, menu, label)
        assert reply.ephemeral, f"{label} answered in public"
    await live.submit(ANN, await live.click(ANN, menu, "Shared goal"), "Trip test", "300")
    points.earn(bot.conn, ANN, 50, "chore", "goal seed", "", bot.now())
    await live.submit(ANN, await live.click(ANN, menu, "Shared goal"), "20")
    await live.command(ANN, "store goal_cancel")
    await live.submit(ANN, await live.click(ANN, menu, "Away"), "me", "tomorrow")
    await live.click(ANN, (await live.click(ANN, menu, "Away")).messages[-1], "home")
    await live.command(ANN, "chore done", chore=await pick(live, "chore done", "chore"))
    await live.click(ANN, (await live.click(ANN, live.in_channel("dashboard")[0], "Undo")).messages[-1], "Yes")


@step
async def dreams_and_scrapbook(bot, live):
    await live.command(ANN, "wilson scrapbook")
    for back, place in enumerate(dreams.PLACES, start=1):
        bot.conn.execute("INSERT INTO dreams(day,place,find,shown) VALUES(?,?,0,?)",
                         ((bot.today() - timedelta(days=back)).isoformat(), place, back > 1))
    book = (await live.command(ANN, "wilson scrapbook")).messages[-1]
    await live.click(ANN, book, 3, values=["moon"])
    posts = len(live.in_channel("home"))
    await bot.get_cog("Dashboard").digest(bot.today())
    morning = live.in_channel("home")[posts]
    assert len(morning["embeds"]) == 2 and morning["embeds"][1]["image"].get("width"), "the dream has no postcard"


@step
async def add_menu(bot, live):
    board = live.in_channel("dashboard")[0]
    menu = (await live.click(BEN, board, "Add")).messages[-1]
    for button, values in (("Chore", ("Feed the plants", "mondays and thursdays", "", "take turns")),
                           ("Dinner", ("Tacos", "", "me")), ("Groceries", ("milk, bread",)),
                           ("Event", ("Vet", "tomorrow", "3pm", "Main St", "every week")), ("Bill", ("Water", "$40", "tomorrow", "", "")),
                           ("Project task", ("Shed", "Sweep", ""))):
        await live.submit(BEN, await live.click(BEN, menu, button), *values)
    picking = await live.click(BEN, menu, "Project task")
    project = live.button(picking.messages[-1], 3)["options"][0]["value"]
    await live.submit(BEN, await live.click(BEN, picking.messages[-1], 3, values=[project]), "Paint", "5")
    bad = await live.submit(BEN, await live.click(BEN, menu, "Bill"), "Gas", "lots", "friday", "", "")
    live.was_refused()
    await live.submit(BEN, await live.click(BEN, bad.messages[-1], "Try again"), "Gas", "30", "friday", "", "")


@step
async def chores(bot, live):
    await live.command(ANN, "chore add", name="Dishes test", schedule="daily", points=20, who="rotate")
    await live.command(BEN, "chore add", name="Trash test", schedule="once")
    await live.command(ANN, "chore list")
    await live.command(ANN, "chore starter")
    live.was_refused()  # already loaded in setup
    said = lambda words: sum(words in m["content"] for m in live.in_channel("home"))
    private = (await live.command(ANN, "chore done", chore=await pick(live, "chore done", "chore", "Dishes test"))).messages[-1]
    assert said("Ann did **Dishes test**") == 1
    await live.click(ANN, private, "together")
    assert said("Ann & Ben did **Dishes test** together") == 1
    await live.click(ANN, private, "Undo")
    assert "undid" in private["content"] and not said("Dishes test** together"), "an undone chore is still in the chat"
    await live.command(ANN, "chore done", chore=await pick(live, "chore done", "chore", "Trash test"))
    await live.command(ANN, "undo")
    await live.command(ANN, "chore skip", chore=await pick(live, "chore skip", "chore", "Dishes test"))
    await live.command(ANN, "chore edit", chore=await pick(live, "chore edit", "chore", "Trash test"), points=5)
    await live.command(ANN, "chore remove", chore=await pick(live, "chore remove", "chore", "Trash test"))
    await bot.get_cog("Dashboard").refresh()


@step
async def rewards(bot, live):
    points.earn(bot.conn, ANN, 900, "chore", "seed", "", bot.now())
    await live.command(ANN, "store add", name="Dessert test", cost=10)
    for button in ("It happened", "Decline"):
        shop = (await live.command(ANN, "store browse")).messages[-1]
        await live.click(ANN, shop, 3, values=[live.button(shop, 3)["options"][0]["value"]])
        await live.click(ANN, shop, "Buy")
        await live.click(BEN, live.in_channel("home")[-1], button)
    shop = (await live.command(ANN, "store browse")).messages[-1]
    await live.click(ANN, shop, 3, values=[live.button(shop, 3)["options"][0]["value"]])
    await live.click(ANN, shop, "Buy")
    await live.click(ANN, (await live.command(ANN, "store pending")).messages[-1], "Cancel")
    await live.command(ANN, "store edit", reward=await pick(live, "store edit", "reward", "Dessert test"), cost=20)
    await live.command(ANN, "store remove", reward=await pick(live, "store remove", "reward", "Dessert test"))
    await live.command(ANN, "store goal_create", name="Trip test", target=500)
    await live.command(ANN, "store goal_add", amount=30)
    await live.command(ANN, "store goal_cancel")
    await live.command(ANN, "store goal_create", name="Picnic test", target=5)
    reached = (await live.command(ANN, "store goal_add", amount=5)).messages[-1]
    assert reached["attachments"][0]["filename"] == "goal.png"
    await live.command(ANN, "me", chart=True)


@step
async def rewards_room(bot, live):
    for _ in range(2):
        await bot.get_cog("Rewards").refresh()
    cid = db.get_setting(bot.conn, "channel:rewards")
    board, = await live.request(Route("GET", "/channels/{channel_id}/messages", channel_id=cid))
    assert board["pinned"] and "has " in shown(board)
    board = live.in_channel("rewards")[-1]
    await live.submit(ANN, await live.click(ANN, board, "Add a reward"), "Nap test", "1", "")
    await bot.get_cog("Rewards").refresh()
    await live.click(ANN, (await live.click(ANN, board, "Get")).messages[-1], "Buy")
    await live.click(BEN, live.in_channel("home")[-1], "It happened")
    await live.click(ANN, (await live.click(ANN, board, "Get")).messages[-1], "Buy")
    await bot.get_cog("Rewards").refresh()
    await live.click(BEN, (await live.click(BEN, board, "Waiting")).messages[-1], "✅")
    asked = (await live.click(ANN, board, "Change or remove")).messages[-1]
    await live.click(ANN, asked, 3, values=[next(o["value"] for o in live.button(asked, 3)["options"] if o["label"] == "Nap test")])
    await live.submit(ANN, await live.click(ANN, asked, "Change"), "Nap test", "2", "")
    await live.click(ANN, asked, "Remove")
    await live.click(ANN, asked, "Yes")
    await live.submit(ANN, await live.click(ANN, board, "Shared goal"), "Trip test", "500")
    await bot.get_cog("Rewards").refresh()
    shows = [i["items"][0]["media"] for i in nested(board["components"]) if i["type"] == 12]
    assert len(shows) == 2 and all(media.get("width") for media in shows), "the goal picture isn't in the rewards room"
    await live.command(ANN, "store goal_cancel")


@step
async def groceries(bot, live):
    await bot.get_cog("Groceries").refresh()
    await live.command(ANN, "grocery add", items=", ".join(f"thing {i}" for i in range(30)))
    listing = live.in_channel("groceries")[-1]
    await live.click(BEN, listing, "thing 0")
    await live.click(BEN, listing, "Next")
    await live.click(BEN, listing, "Prev")
    await live.click(BEN, listing, "Clear")
    await live.submit(BEN, await live.click(BEN, listing, "Add"), "milk, 2 eggs")
    await live.command(ANN, "grocery list")


@step
async def meals(bot, live):
    await live.submit(ANN, await live.command(ANN, "meal recipe_add"), "Soup test", "4", "stock, beans", "")
    recipe = await pick(live, "meal plan", "recipe", "Soup test")
    await live.command(ANN, "meal plan", day="tomorrow", recipe=recipe, cook=BEN)
    for name in ("meal week", "meal shop", "meal recipe_list"):
        await live.command(ANN, name)
    await live.command(BEN, "meal cooked")
    await live.command(ANN, "meal clear", day="tomorrow")
    bot.conn.execute("DELETE FROM meals")
    surprise = (await live.command(ANN, "meal surprise")).messages[-1]
    await live.click(BEN, surprise, "Pick again")
    await live.click(BEN, surprise, "Plan it tonight")
    await live.command(ANN, "meal recipe_remove", recipe=await pick(live, "meal recipe_remove", "recipe", "Soup test"))


@step
async def fitness(bot, live):
    await live.command(ANN, "fit log", kind="Walk", minutes=20)
    await live.command(ANN, "fit target", days=4)
    for name in ("fit week", "fit history", "fit undo_log"):
        await live.command(ANN, name)
    for reply in (await live.command(ANN, "fit weight", pounds=180.0), await live.command(ANN, "fit weight_chart"),
                  await live.command(ANN, "fit delete_weight")):
        assert reply.ephemeral, "a weight reply was public"
    await live.click(ANN, reply.messages[-1], "Delete all")


@step
async def workouts_and_food(bot, live):
    for _ in range(2):
        await bot.get_cog("Workouts").refresh()
    cid = db.get_setting(bot.conn, "channel:fitness")
    room, = await live.request(Route("GET", "/channels/{channel_id}/messages", channel_id=cid))
    assert room["pinned"] and "workout days" in shown(room)
    room = live.in_channel("fitness")[-1]
    mine = (await live.click(ANN, room, "My plan")).messages[-1]
    for code in values(mine):
        await live.click(ANN, (await live.click(ANN, room, "My plan")).messages[-1], 3, values=[code])
    form = await live.click(ANN, mine, "paste my own")
    await live.submit(ANN, form, "Test plan", "Day one\nSquat 3x8-12\nPlank 2x30s\n\nDay two\nWalk 20 min")
    await live.click(ANN, mine, 3, values=[str(day) for day in range(7)])
    await live.click(ANN, mine, "Use these days")
    await live.submit(ANN, await live.click(ANN, mine, "Change"), "Test plan", "Day one\nSquat 3x8-12\n\nDay two\nWalk 20 min")
    await bot.get_cog("Workouts").refresh()
    assert "Today: Day one" in shown(room)
    card = (await live.click(ANN, room, "Workout")).messages[-1]
    await live.submit(ANN, await live.click(ANN, card, "Change the numbers"), "30", "Squat: 25 lb x 12, 12, 12", "")
    assert "Day one" in live.in_channel("home")[-1]["content"] and " lb" not in live.in_channel("home")[-1]["content"]
    card = (await live.click(ANN, room, "Workout")).messages[-1]
    await live.click(ANN, card, "Another day")
    await live.click(ANN, card, 3, values=["0"])
    await live.click(ANN, card, "Did it")
    await live.submit(ANN, await live.click(ANN, (await live.click(ANN, room, "Workout")).messages[-1], "Something else"), "Swim test", "20", "")

    panel = (await live.click(ANN, room, "Food")).messages[-1]
    await live.click(ANN, panel, "Both of us")
    await live.submit(ANN, await live.click(ANN, panel, "Something new"), "Soup test", ["lunch"], ["veg"])
    await live.click(ANN, panel, 3, values=values(panel)[:1])
    await live.click(ANN, panel, "Take back")
    await live.click(ANN, panel, "Water")
    await bot.get_cog("Workouts").refresh()
    assert "Soup test" in shown(room) and "1 glass" in shown(room)

    await live.click(ANN, (await live.click(ANN, room, "What I share")).messages[-1], "Turn on")
    panel = (await live.click(ANN, room, "Food")).messages[-1]
    await live.submit(ANN, await live.click(ANN, panel, "Something new"), "chicken", ["dinner"])
    await live.submit(ANN, await live.click(ANN, panel, 3, values=values(panel)[:1]), ["0"], "1 1/2")
    await live.submit(ANN, await live.click(ANN, panel, "Something new"), "zzzz", [])
    await live.submit(ANN, await live.click(ANN, panel, "Type the numbers"), "Bar test", "190", "4", "29", "7.5")
    await live.submit(ANN, await live.click(ANN, panel, "Daily targets"), "2000", "100", "", "")
    assert "So far" in panel["content"] and "of 2,000" in panel["content"]
    await bot.get_cog("Workouts").refresh()
    assert "Bar test" in shown(room) and " cal" not in shown(room)

    page = (await live.click(ANN, room, "Progress")).messages[-1]
    await live.click(ANN, page, 3, values=values(page)[:1])
    for label in ("Food", "Macros", "Weight"):
        await live.click(ANN, page, label)
        assert page["attachments"][0].get("width"), "a graph is missing"
    await live.submit(ANN, await live.click(ANN, page, "Log my weight"), "150.5")
    await live.click(ANN, page, "Minutes")
    card = (await live.click(ANN, room, "What I share")).messages[-1]
    for label in ("Keep my plan", "Keep my food", "Turn off", "Delete", "Yes"):
        await live.click(ANN, card, label)
    for label in ("Days", "Use these days", "Pick another"):
        await live.click(ANN, mine, label)
    mine = (await live.click(ANN, room, "My plan")).messages[-1]
    await live.click(ANN, mine, "Remove")
    await live.click(ANN, mine, "Yes")
    await bot.get_cog("Workouts").refresh()


@step
async def recipes(bot, live):
    prefs.change(bot.conn, ANN, numbers=True)
    await bot.get_cog("Groceries").refresh()
    listing = live.in_channel("groceries")[-1]
    panel = (await live.click(ANN, listing, "Recipes")).messages[-1]
    text = "1 lb ground turkey\n1 can black beans\n2 onions, chopped\nmagic dust\nsalt to taste"
    await live.submit(ANN, await live.click(ANN, panel, "New recipe"), "Chili test", "4", text, "")
    assert "One serving" in str(panel["embeds"]) and "not counted" in str(panel["embeds"])
    await live.submit(ANN, await live.click(ANN, panel, "Change"), "Chili test", "6", text, "")
    await live.submit(ANN, await live.click(ANN, panel, "Type its numbers"), "450", "40", "30", "12")
    await live.click(ANN, panel, "Plan it")
    await live.click(ANN, panel, 3, values=values(panel)[1:2])
    assert "Chili test" in live.in_channel("home")[-1]["content"]
    await live.click(ANN, panel, 3, values=["0", "1"])
    await live.click(ANN, panel, "Add them")
    await live.submit(ANN, await live.click(ANN, panel, "I had some"), "1 1/2", ["dinner"])
    assert "675 cal" in panel["content"]
    await live.click(ANN, panel, "Recipes")
    await live.click(ANN, panel, 3, values=values(panel)[:1])
    await live.click(ANN, panel, "Remove")
    await live.click(ANN, panel, "Yes")
    bot.conn.execute("DELETE FROM meals")


@step
async def bills(bot, live):
    await live.command(ANN, "bill add", name="Rent test", amount="1200", due="today", payer=BEN)
    await live.command(ANN, "bill add", name="Net test", amount="$60", due="today", autopay=True)
    await bot.get_cog("Bills").remind(bot.today())
    rent = next(m for m in live.in_channel("home") if "Rent test" in m["content"] and m["components"])
    net = next(m for m in live.in_channel("home") if "Net test" in m["content"] and m["components"])
    paid = await live.submit(BEN, await live.click(BEN, rent, "Paid"), "1200", "me")
    await live.click(BEN, paid.messages[-1], "Undo")
    await live.submit(ANN, await live.click(ANN, net, "Paid"), "61", "me")
    await live.command(ANN, "bill paid", bill=await pick(live, "bill paid", "bill", "Rent test"))
    await bot.get_cog("BillsRoom").refresh()
    await live.click(ANN, live.in_channel("bills")[-1], "What we spent")
    await live.command(ANN, "bill list")
    await bot.get_cog("BillsRoom").refresh()
    board = live.in_channel("bills")[0]
    assert "Ben owes Ann" in shown(board)
    await live.submit(ANN, await live.click(ANN, board, "Add a bill"), "Split test", "10", "friday", "", "me 60")
    await live.submit(BEN, await live.click(BEN, board, "Paid back"), "5")
    await live.click(BEN, live.in_channel("home")[-1], "Undo")
    await live.submit(BEN, await live.command(BEN, "bill payback"), "5")
    asked = (await live.click(ANN, board, "Change or remove")).messages[-1]
    await live.click(ANN, asked, 3, values=[next(o["value"] for o in live.button(asked, 3)["options"] if o["label"] == "Split test")])
    form = await live.click(ANN, asked, "Change")
    boxes = [row["components"][0].get("value") for row in form.callback["data"]["components"]]
    await live.submit(ANN, form, *boxes[:4], "")
    await live.click(ANN, asked, "Remove")
    await live.click(ANN, asked, "Yes")
    await bot.get_cog("BillsRoom").refresh()
    await live.command(ANN, "bill chart")
    await live.command(ANN, "bill edit", bill=await pick(live, "bill edit", "bill", "Water"), amount="45")
    await live.command(ANN, "bill skip", bill=await pick(live, "bill skip", "bill", "Water"))
    await live.command(ANN, "bill remove", bill=await pick(live, "bill remove", "bill", "Rent test"))


@step
async def events(bot, live):
    before = live.made_events
    await live.command(ANN, "event add", title="Dentist test", day="tomorrow", time="3pm", location="Main St")
    assert live.made_events == before + 1, "no Discord event was made"
    await live.command(ANN, "event add", title="Trip test", day=(bot.today() + timedelta(days=12)).isoformat(), countdown=True)
    await live.command(ANN, "event agenda")
    await live.command(ANN, "event export")
    await live.command(ANN, "event remove", event=await pick(live, "event remove", "event", "Dentist test"))


@step
async def new_rooms_on_an_older_server(bot, live):
    """A house set up before there was a calendar or a guide gets each room once, in its place."""
    guild = bot.get_guild(bot.cfg.guild_id)
    wanted = [household.LOOKS[name][0] for name in CHANNELS]
    for name in ("calendar", "guide", "bills", "rewards", "fitness"):
        cid = int(db.get_setting(bot.conn, f"channel:{name}"))
        await live.request(Route("DELETE", "/channels/{channel_id}", channel_id=cid))
        guild._channels.pop(cid)
        bot.conn.execute("DELETE FROM settings WHERE key=?", (f"channel:{name}",))
        for _ in range(2):
            await bot.get_cog("Household").on_ready()
        found = await live.request(Route("GET", "/guilds/{guild_id}/channels", guild_id=guild.id))
        inside = [c for c in found if c.get("parent_id") == db.get_setting(bot.conn, "channel:category")]
        order = [c["name"] for c in sorted(inside, key=lambda c: (c["position"], int(c["id"])))]
        assert [name for name in order if name in wanted] == wanted, "the rooms are in another order"


@step
async def start_here(bot, live):
    for _ in range(2):
        await bot.get_cog("Guide").refresh()
    cid = db.get_setting(bot.conn, "channel:guide")
    guide, = await live.request(Route("GET", "/channels/{channel_id}/messages", channel_id=cid))
    assert guide["pinned"] and "House rules" in shown(guide)
    await live.click(BEN, live.in_channel("guide")[-1], "Help")


@step
async def calendar_room(bot, live):
    async def on_discord():
        """(name, local start, place) of the test's own scheduled events called Room test."""
        found = await live.request(Route("GET", "/guilds/{guild_id}/scheduled-events", guild_id=bot.cfg.guild_id))
        return [(e["name"], datetime.fromisoformat(e["scheduled_start_time"]).astimezone(TZ).strftime("%H:%M"), e["entity_metadata"]["location"])
                for e in found if e.get("description") == CATEGORY and e["name"].startswith("Room test")]

    cog = bot.get_cog("Calendar")
    db.set_setting(bot.conn, "google:note", IN_STEP)
    await cog.refresh()
    await cog.refresh()
    board, = live.in_channel("calendar")
    assert IN_STEP in shown(board)
    picture = next(i for i in nested(board["components"]) if i["type"] == 12)["items"][0]["media"]
    assert picture.get("width"), "there's no month on the calendar"
    left = await live.request(Route("GET", "/channels/{channel_id}/messages", channel_id=board["channel_id"]))
    assert [m["id"] for m in left] == [board["id"]] and left[0]["pinned"], "not exactly one pinned calendar"

    await live.submit(ANN, await live.click(ANN, board, "Add event"), "Room test", "tomorrow", "6pm", "Main St", "every week")
    assert await on_discord() == [("Room test", "18:00", "Main St")]
    await cog.refresh()
    assert "Room test · Main St · every week" in shown(board)
    pick = (await live.click(BEN, board, "Change or remove")).messages[-1]
    value = next(o["value"] for o in live.button(pick, 3)["options"] if o["label"] == "Room test")
    card = (await live.click(BEN, pick, 3, values=[value])).messages[-1]
    await live.submit(BEN, await live.click(BEN, card, "Change"), "Room test 2", "tomorrow", "7pm", "", "every week")
    assert await on_discord() == [("Room test 2", "19:00", "Home")], "Discord's copy didn't follow"
    await live.command(ANN, "event change", event=value)
    asked = (await live.click(BEN, card, "Remove")).messages[-1]
    await live.click(BEN, asked, "Yes, remove it")
    assert await on_discord() == [], "Discord's copy is still there"
    page = (await live.click(ANN, board, "Look ahead")).messages[-1]
    page = (await live.click(ANN, page, "▶")).messages[-1]
    assert page["attachments"][0].get("width"), "there's no month to look ahead at"
    await live.click(ANN, board, "phone")
    await cog.refresh()
    assert [m["id"] for m in live.in_channel("calendar")] == [board["id"]] and "Room test" not in shown(board)


@step
async def projects_and_photos(bot, live):
    await live.command(ANN, "project new", name="Garden test")
    project = await pick(live, "project task", "project", "Garden test")
    for title in ("Dig", "Plant"):
        await live.command(ANN, "project task", project=project, title=title)
    shown = await live.command(ANN, "project view", project=project)
    await live.click(BEN, shown.messages[-1], "Dig")
    await live.command(ANN, "project done", task=await pick(live, "project done", "task", "Plant"))
    await live.command(ANN, "project list")
    menu = (await live.click(ANN, live.in_channel("dashboard")[0], "More")).messages[-1]
    await live.click(ANN, menu, "Projects")
    await bot.get_cog("Photos").refresh()
    intro = live.in_channel("photos")[0]
    await live.submit(BEN, await live.click(BEN, intro, "Add a photo"), "a.png", "the yard", True)
    await live.click(BEN, intro, "Show an old one")
    await live.command(ANN, "photo add", picture="a.png", caption="us", project=project)
    await live.command(ANN, "photo add", picture="a.png", wilson=True)
    assert live.in_channel("photos")[-1]["attachments"]
    browse = await live.command(BEN, "photo browse")
    await live.click(BEN, browse.messages[-1], "Next")
    await live.command(BEN, "photo random")
    await live.command(BEN, "photo wilson")
    await live.command(ANN, "project finish", project=project)


@step
async def wilson_himself(bot, live):
    for name in ("wilson fed", "wilson walked", "wilson groomed", "wilson pet", "wilson treat"):
        await live.command(ANN, name)
        live.clock[0] += timedelta(minutes=1)
    panel = (await live.click(ANN, (await live.command(ANN, "wilson see")).messages[-1], "Wilson")).messages[-1]
    await live.click(ANN, panel, "We both walked")
    await live.command(BEN, "undo")
    await live.click(ANN, panel, "Outfits")
    await live.click(ANN, panel, "Back")
    shop = (await live.command(ANN, "wilson shop")).messages[-1]
    await live.click(ANN, shop, 3, values=["bowtie"])
    await live.click(ANN, shop, "Buy")
    await bot.get_cog("Dashboard").refresh()


@step
async def every_wilson_picture_uploads(bot, live):
    folder = Path(wilson.picture("happy", wilson.wearing(bot.conn, bot.today()))).parent
    pictures = [*sorted(folder.glob("*.png")), *(ui.ASSETS / path for path, _ in ui.ART.values()),
                *(ui.ASSETS / "badges" / f"{code}.png" for code in achievements.ACHIEVEMENTS)]
    channel = bot.get_channel(live.lobby)
    for start in range(0, len(pictures), 10):
        sent = await channel.send(files=[discord.File(p) for p in pictures[start:start + 10]])
        assert all(a.width for a in sent.attachments), "Discord couldn't read a picture"


@step
async def notes_and_away(bot, live):
    await live.command(ANN, "note", text="love you @everyone")
    assert not live.in_channel("home")[-1]["mention_everyone"], "a note pinged everyone"
    await live.command(ANN, "note", text="good luck", when="tomorrow")
    await live.command(ANN, "away", end="tomorrow", who="household")
    await bot.get_cog("Dashboard").refresh()
    await live.command(ANN, "away", cancel=True, who="household")
    await live.command(ANN, "recap")


@step
async def every_scheduled_job(bot, live):
    for job in bot.jobs:
        posts = len(live.in_channel("home"))
        await job.run(bot.today())
        if job.name in ("digest", "evening", "recap"):
            assert len(live.in_channel("home")) > posts, f"{job.name} posted nothing"


@step
async def every_room_has_its_message_pinned(bot, live):
    for refresh in bot.refreshers:  # a step before made some rooms anew
        await refresh()
    for room in CHANNELS:
        pins = await live.request(Route("GET", "/channels/{channel_id}/pins", channel_id=bot.home_channel(room).id))
        assert len(pins) == 1, f"not one pin in {room}"


@step
async def nothing_was_missed(bot, live):
    every = {c.qualified_name for c in bot.tree.walk_commands() if hasattr(c, "parameters")}
    assert live.used >= every, f"never ran: {sorted(every - live.used)}"


async def tidy(request, guild_id):
    """Delete the test rooms and events, and any left by a run that was cut short. One failure doesn't stop the rest."""
    channels = await request(Route("GET", "/guilds/{guild_id}/channels", guild_id=guild_id))
    events = await request(Route("GET", "/guilds/{guild_id}/scheduled-events", guild_id=guild_id))
    ours = {c["id"] for c in channels if c["name"] == CATEGORY and c["type"] == 4}
    doomed = [Route("DELETE", "/channels/{channel_id}", channel_id=c["id"])
              for c in sorted(channels, key=lambda c: c["id"] in ours) if c.get("parent_id") in ours or c["id"] in ours]
    doomed += [Route("DELETE", "/guilds/{guild_id}/scheduled-events/{event_id}", guild_id=guild_id, event_id=e["id"])
               for e in events if e.get("description") == CATEGORY]
    left = 0
    for route in doomed:
        if left and route.path == "/channels/{channel_id}" and route.url.rsplit("/", 1)[1] in ours:
            continue  # without its category, the next run couldn't find the room that is left
        try:
            await request(route)
        except discord.NotFound:
            pass
        except Exception:
            left += 1
    assert not left, f"{left} test rooms or events couldn't be deleted; the next run tries again"


async def main() -> int:
    logged = []
    handler = logging.Handler(logging.WARNING)
    handler.emit = logged.append
    logging.getLogger("homebase").addHandler(handler)
    logging.getLogger("homebase").propagate = False

    guild_id, household.CATEGORY = int(os.environ["GUILD_ID"]), CATEGORY
    bot = HomebaseBot(Config("x", guild_id, TZ, Path(":memory:")), conn=db.connect(":memory:"))
    await bot._async_setup_hook()
    bot.wait_until_ready = lambda: asyncio.Event().wait()
    me = await bot.http.static_login(os.environ["DISCORD_TOKEN"])
    request, state = bot.http.request, bot._connection
    live = LiveDiscord(bot, request)
    refuse = UserError.__init__

    def refused(self, *args):
        live.refused.append(str(args[0]) if args else "")
        refuse(self, *args)

    UserError.__init__ = refused
    test_flows.GUILD, test_flows.APP = guild_id, int(me["id"])
    test_flows.NAMES[test_flows.APP] = me["username"]
    state.application_id, state.user = int(me["id"]), discord.ClientUser(state=state, data=me)
    failed = 0
    try:
        await tidy(request, guild_id)
        guild = await request(Route("GET", "/guilds/{guild_id}", guild_id=guild_id))
        member = await request(Route("GET", "/guilds/{guild_id}/members/{user_id}", guild_id=guild_id, user_id=me["id"]))
        state._add_guild_from_data({**guild, "members": [member], "channels": [], "member_count": 1})
        bot.http.request = live.rest

        async def hook(adapter, route, session=None, **kwargs):
            kwargs.pop("proxy", None), kwargs.pop("proxy_auth", None)
            return await live.webhook(route, **kwargs)

        AsyncWebhookAdapter.request = hook
        live.clock = [datetime.now(TZ).replace(hour=18, minute=0)]
        bot.now = lambda: live.clock[0]
        await bot.load_cogs()
        bot.refresh_dashboard = lambda: None  # steps call the real one directly
        home = bot.get_guild(guild_id)
        await household.sync_channels(bot, home, create=True)
        rooms = bot.get_channel(int(db.get_setting(bot.conn, "channel:category")))
        lobby = await home.create_text_channel("test-lobby", category=rooms)
        live.lobby = lobby.id
        sample = await lobby.send(file=discord.File(wilson.picture("happy", wilson.wearing(bot.conn, bot.today())), "a.png"))
        live.picture = live.messages[sample.id]["attachments"][0]
        for test in STEPS:
            logged.clear(), live.refused.clear()
            try:
                await test(bot, live)
                assert not logged, f"logged a problem: {logged[0].getMessage()}"
                assert not live.refused, f"refused: {live.refused[0]}"
                print(f"PASS {test.__name__}", flush=True)
            except Exception:
                failed += 1
                print(f"FAIL {test.__name__}\n{traceback.format_exc(limit=-6)}", flush=True)
                for record in logged:
                    if record.exc_info:
                        print("".join(traceback.format_exception(*record.exc_info, limit=-4)), flush=True)
    finally:
        await tidy(request, guild_id)
        print("Test rooms deleted.", flush=True)
        await bot.http.close()
    return failed


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
