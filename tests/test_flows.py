"""End-to-end flows through discord.py's real dispatch, against a fake Discord that enforces its limits.

Only the two HTTP doors are replaced (REST and interaction webhooks), so command parsing, autocomplete binding,
DynamicItem templates, gating, views and modals are all the library's own code.
"""
import asyncio
import copy
import io
import itertools
import logging
from datetime import datetime, timedelta
from pathlib import Path

import discord
import pytest
from discord.webhook.async_ import AsyncWebhookAdapter

from homebase import ui
from homebase.bot import HomebaseBot
from homebase.cogs.chores import PickButton
from homebase.cogs.notes import NoteButton
from homebase.cogs.wilson import PetButton
from homebase.config import Config
from homebase.core import care, db, dreams, events, meals, notes, points

from .conftest import ANN, BEN, TZ

GUILD, APP, STRANGER, BOTROLE, LOBBY = 1, 999, 3003, 50, 60
NAMES = {ANN: "Ann", BEN: "Ben", STRANGER: "Sam", APP: "Wilson"}
STAMP = "2027-01-13T23:00:00+00:00"
INVITE = 2269400858225680


def user(uid):
    return {"id": str(uid), "username": NAMES[uid].lower(), "global_name": NAMES[uid], "discriminator": "0",
            "avatar": None, "bot": uid == APP}


def member(uid, permissions=None):
    out = {"user": user(uid), "roles": [str(BOTROLE)] if uid == APP else [], "joined_at": STAMP, "deaf": False,
           "mute": False, "flags": 0, "nick": None}
    if permissions is not None:
        out["permissions"] = str(permissions)
    return out


def check_message(body: dict, files: list, kept: list = ()):
    """What Discord would reject."""
    assert len(body.get("content") or "") <= 2000, "content too long"
    names = [f.filename for f in files] + list(kept)
    total = 0
    for embed in body.get("embeds") or []:
        parts = [embed.get("title", ""), embed.get("description", ""), embed.get("footer", {}).get("text", "")]
        assert len(parts[0]) <= 256 and len(parts[1]) <= 4096
        assert len(embed.get("fields", [])) <= 25
        for field in embed.get("fields", []):
            assert 1 <= len(field["name"]) <= 256 and 1 <= len(field["value"]) <= 1024, field["name"]
            parts += [field["name"], field["value"]]
        total += sum(map(len, parts))
        for key in ("image", "thumbnail"):
            url = embed.get(key, {}).get("url", "")
            if url.startswith("attachment://"):
                assert url[len("attachment://"):] in names, f"{url} has no file"
    assert total <= 6000, "embeds too long"
    rows = body.get("components") or []
    assert len(rows) <= 5
    seen = set()
    for row in rows:
        assert 1 <= len(row["components"]) <= 5
        for item in row["components"]:
            assert 1 <= len(item["custom_id"]) <= 100 and item["custom_id"] not in seen
            seen.add(item["custom_id"])
            assert len(item.get("label") or "") <= 80
            if item["type"] == 3:
                assert 1 <= len(item["options"]) <= 25
                for option in item["options"]:
                    assert 1 <= len(option["label"]) <= 100 and 1 <= len(option["value"]) <= 100
    for f in files:
        assert not f.fp.closed and f.fp.read(), "an upload was already consumed"


class Reply:
    """What one interaction got back."""

    def __init__(self, token):
        self.token, self.callback, self.messages, self.original = token, None, [], None

    @property
    def text(self):
        out = []
        for m in self.messages:
            out.append(m.get("content") or "")
            for e in m.get("embeds") or []:
                out += [e.get("title", ""), e.get("description", "")]
        return "\n".join(out)

    @property
    def ephemeral(self):
        return bool(self.messages[-1].get("flags", 0) & 64)


class FakeDiscord:
    def __init__(self, bot):
        self.bot = bot
        self.ids = itertools.count(10_000)
        self.channels, self.messages, self.replies, self.events = {}, {}, {}, []
        self.fail_posts = False

    # ---- storage
    def store(self, channel_id, body, files, author=APP, flags=0):
        mid = next(self.ids)
        message = {"id": str(mid), "channel_id": str(channel_id), "type": 0, "author": user(author), "pinned": False,
                   "content": body.get("content") or "", "embeds": body.get("embeds") or [],
                   "components": body.get("components") or [], "flags": body.get("flags", flags), "tts": False,
                   "mentions": [], "mention_roles": [], "mention_everyone": False, "edited_timestamp": None,
                   "timestamp": STAMP, "attachments": [self.attachment(f.filename) for f in files]}
        self.messages[mid] = message
        return message

    def attachment(self, name):
        aid = next(self.ids)
        return {"id": str(aid), "filename": name, "size": 4, "url": f"https://cdn/{aid}/{name}",
                "proxy_url": f"https://cdn/{aid}/{name}", "content_type": "image/png"}

    def patch(self, mid, body, files):
        message = self.messages[mid]
        replaced = "attachments" in body
        check_message({**message, **body}, files, [] if replaced else [a["filename"] for a in message["attachments"]])
        message.update({k: v for k, v in body.items() if k in ("content", "embeds", "components")})
        if replaced:
            message["attachments"] = [self.attachment(f.filename) for f in files]
        return message

    def in_channel(self, name):
        cid = db.get_setting(self.bot.conn, f"channel:{name}")
        return [m for m in self.messages.values() if m["channel_id"] == cid and not m["flags"] & 64]

    @staticmethod
    def error(cls, status):
        response = type("R", (), {"status": status, "reason": "x"})()
        return cls(response, "fake")

    # ---- REST (bot token)
    async def rest(self, route, *, files=None, form=None, **kwargs):
        body = kwargs.get("json")
        if form:
            body = discord.utils._from_json(form[0]["value"])
        files = files or []
        method, path = route.method, route.path
        url = route.url.split("/api/v10")[1].split("/")
        if path == "/guilds/{guild_id}/members/{member_id}":
            uid = int(url[-1])
            if uid not in NAMES:
                raise self.error(discord.NotFound, 404)
            return member(uid)
        if (method, path) == ("POST", "/guilds/{guild_id}/channels"):
            for o in body.get("permission_overwrites", []):
                assert not (int(o["allow"]) | int(o["deny"])) & ~INVITE, "overwrite beyond the bot's permissions"
            cid = next(self.ids)
            data = {"id": str(cid), "guild_id": str(GUILD), "name": body["name"], "type": body["type"], "position": 0,
                    "parent_id": body.get("parent_id"), "permission_overwrites": body.get("permission_overwrites", [])}
            self.channels[cid] = data
            self.bot._connection.parse_channel_create(data)
            return data
        if (method, path) == ("PATCH", "/channels/{channel_id}"):
            data = self.channels[int(url[-1])]
            data.update(body)
            return data
        if (method, path) == ("POST", "/channels/{channel_id}/messages"):
            if self.fail_posts:
                raise self.error(discord.HTTPException, 500)
            check_message(body, files)
            return self.store(int(url[2]), body, files)
        if path == "/channels/{channel_id}/messages/{message_id}":
            mid = int(url[-1])
            if mid not in self.messages:
                raise self.error(discord.NotFound, 404)
            if method == "PATCH":
                return self.patch(mid, body, files)
            if method == "DELETE":
                del self.messages[mid]
                return None
            return self.messages[mid]
        if "pins" in path:
            return None
        if path == "/guilds/{guild_id}/scheduled-events":
            eid = next(self.ids)
            self.events.append(body)
            return {"id": str(eid), "guild_id": str(GUILD), "name": body["name"], "scheduled_start_time": STAMP,
                    "privacy_level": 2, "status": 1, "entity_type": 3, "entity_metadata": body["entity_metadata"]}
        raise AssertionError(f"unexpected request {method} {path}")

    # ---- interaction webhooks
    async def webhook(self, route, *, payload=None, multipart=None, files=None, params=None):
        files = files or []
        if multipart:
            payload = discord.utils._from_json(multipart[0]["value"])
        path, parts = route.path, route.url.split("/api/v10")[1].split("/")
        if path.startswith("/interactions/"):
            reply = self.replies[parts[3]]
            assert reply.callback is None, "interaction answered twice"
            kind, data = payload["type"], payload.get("data") or {}
            reply.callback = payload
            if kind == 4:
                check_message(data, files)
                reply.original = self.store(reply.channel, data, files)
                reply.messages.append(reply.original)
            elif kind == 5:
                reply.thinking = data.get("flags", 0)
            elif kind == 7:
                reply.original = self.patch(int(reply.source["id"]), data, files)
                reply.messages.append(reply.original)
            elif kind == 6:
                reply.original = reply.source
            elif kind == 9:
                assert 1 <= len(data["title"]) <= 45
                for row in data["components"]:
                    item = row["components"][0]
                    assert 1 <= len(item["label"]) <= 45 and len(item.get("placeholder") or "") <= 100
                    assert len(item.get("value") or "") <= item.get("max_length", 4000)
            out = {"interaction": {"id": parts[2], "type": 2}}
            if kind in (4, 7):
                out["resource"] = {"type": kind, "message": reply.original}
            return out
        reply = self.replies[parts[3]]
        assert reply.callback is not None, "followup before any response"
        if path.endswith("@original"):
            reply.messages.append(self.patch(int(reply.original["id"]), payload, files))
            return reply.original
        check_message(payload, files)
        flags = payload.get("flags", 0)
        if reply.callback["type"] == 5 and reply.original is None:
            flags = reply.thinking  # the first followup fills the "thinking" message and keeps its visibility
        message = self.store(reply.channel, {**payload, "flags": flags}, files)
        reply.original = reply.original or message
        reply.messages.append(message)
        return message

    # ---- people
    async def _send(self, kind, uid, data, *, channel=LOBBY, message=None, manage=None):
        iid = next(self.ids)
        token = f"t{iid}"
        reply = self.replies[token] = Reply(token)
        reply.channel, reply.source = channel, message
        permissions = discord.Permissions.all() if (uid == ANN if manage is None else manage) else discord.Permissions(2048)
        payload = {"id": str(iid), "application_id": str(APP), "type": kind, "token": token, "version": 1,
                   "guild_id": str(GUILD), "channel_id": str(channel), "data": data,
                   "channel": {"id": str(channel), "type": 0, "name": "here", "position": 0, "guild_id": str(GUILD)}, "member": member(uid, permissions.value),
                   "app_permissions": str(INVITE), "locale": "en-US", "entitlements": [], "attachment_size_limit": 10485760}
        if message is not None:
            payload["message"] = message
        before = asyncio.all_tasks()
        self.bot._connection.parse_interaction_create(payload)
        for _ in range(20):
            new = [t for t in asyncio.all_tasks() - before
                   if t.get_name().startswith(("CommandTree", "discord-ui-view", "discord-ui-modal", "discord-ui-dynamic"))]
            if not new:
                break
            await asyncio.wait_for(asyncio.gather(*new), 20)
            before |= set(new)
        return reply

    def _command_data(self, cmd, options):
        parts = cmd.split()
        command = self.bot.tree.get_command(parts[0], guild=None)
        if len(parts) > 1:
            command = command.get_command(parts[1])
        out, resolved = [], {}
        for key, value in options.items():
            param = command.get_parameter(key)
            assert param is not None, f"/{cmd} has no option {key}"
            kind = param.type.value
            if kind == 6:
                resolved.setdefault("users", {})[str(value)] = user(value)
                partial = member(value, 0)
                del partial["user"]
                resolved.setdefault("members", {})[str(value)] = partial
                value = str(value)
            elif kind == 11:
                attachment = self.attachment(value)
                resolved["attachments"] = {attachment["id"]: attachment}
                value = attachment["id"]
            out.append({"name": key, "type": kind, "value": value})
        data = {"id": "7", "type": 1, "name": parts[0], "options": out}
        if len(parts) > 1:
            data["options"] = [{"name": parts[1], "type": 1, "options": out}]
        if resolved:
            data["resolved"] = resolved
        return data

    async def command(self, uid, cmd, /, *, channel=LOBBY, manage=None, **options):
        reply = await self._send(2, uid, self._command_data(cmd, options), channel=channel, manage=manage)
        assert reply.callback is not None, f"/{cmd} was never answered"
        assert reply.callback["type"] != 5 or reply.messages, f"/{cmd} was left thinking"
        return reply

    async def suggest(self, uid, cmd, option, typed="", /, **options):
        data = self._command_data(cmd, {**options, option: typed})
        leaf = data["options"][0]["options"] if " " in cmd else data["options"]
        next(o for o in leaf if o["name"] == option)["focused"] = True
        reply = await self._send(4, uid, data)
        assert reply.callback and reply.callback["type"] == 8, f"no suggestions for /{cmd} {option}"
        choices = reply.callback["data"]["choices"]
        assert len(choices) <= 25 and all(1 <= len(c["name"]) <= 100 and 1 <= len(str(c["value"])) <= 100 for c in choices)
        return choices

    def button(self, message, label):
        for row in message["components"]:
            for item in row["components"]:
                if (item["type"] == label if isinstance(label, int) else
                        label in (item.get("label") or "") or label == item["custom_id"]):
                    return item
        raise AssertionError(f"no button {label!r} in {message['components']}")

    async def click(self, uid, message, label, values=None):
        item = self.button(message, label)
        data = {"custom_id": item["custom_id"], "component_type": item["type"]}
        if values:
            data["values"] = values
        if item["type"] == 5:  # user select: Discord sends the picked people along
            people = {v: member(int(v), 0) for v in values}
            data["resolved"] = {"users": {v: people[v].pop("user") for v in values}, "members": people}
        reply = await self._send(3, uid, data, channel=int(message["channel_id"]), message=message)
        assert reply.callback is not None, f"button {label!r} was never answered"
        assert reply.callback["type"] != 5 or reply.messages, f"button {label!r} was left thinking"
        return reply

    async def submit(self, uid, opened, *values):
        modal = opened.callback["data"]
        rows = [{"type": 1, "components": [{"type": 4, "custom_id": row["components"][0]["custom_id"], "value": v}]}
                for row, v in zip(modal["components"], values)]
        reply = await self._send(5, uid, {"custom_id": modal["custom_id"], "components": rows}, channel=opened.channel)
        assert reply.callback is not None, "modal was never answered"
        return reply


@pytest.fixture
def run(monkeypatch, caplog):
    """run(scenario): a logged-in looking bot with every cog, talking to FakeDiscord."""

    def go(scenario, *, expected=(), now=datetime(2027, 1, 13, 18, 0, tzinfo=TZ)):
        async def main():
            conn = db.connect(":memory:")
            bot = HomebaseBot(Config("x", GUILD, TZ, Path(":memory:")), conn=conn)
            await bot._async_setup_hook()
            bot.wait_until_ready = lambda: asyncio.Event().wait()
            clock = [now]
            bot.now = lambda: clock[0]
            fake = FakeDiscord(bot)
            fake.clock = clock
            monkeypatch.setattr(bot.http, "request", fake.rest)

            async def cdn(url):
                return b"png!"

            monkeypatch.setattr(bot.http, "get_from_cdn", cdn)

            async def hook(adapter, route, session=None, **kwargs):
                kwargs.pop("proxy", None), kwargs.pop("proxy_auth", None)
                return await fake.webhook(route, **kwargs)

            monkeypatch.setattr(AsyncWebhookAdapter, "request", hook)
            state = bot._connection
            state.application_id = APP
            state.user = discord.ClientUser(state=state, data=user(APP))
            roles = [{"id": str(GUILD), "name": "@everyone", "permissions": str(1024 | 2048)},
                     {"id": str(BOTROLE), "name": "Wilson", "permissions": str(INVITE)}]
            for position, role in enumerate(roles):
                role.update(position=position, color=0, hoist=False, managed=False, mentionable=False)
            state._add_guild_from_data({"id": str(GUILD), "name": "Home", "owner_id": str(ANN), "roles": roles,
                                        "members": [member(APP)], "channels": [], "member_count": 3})
            await bot.load_cogs()
            refreshes = []
            bot.refresh_dashboard = lambda: refreshes.append(1)  # the real one waits 3 s; tests call refresh directly
            try:
                await scenario(bot, fake)
            finally:
                for cog in list(bot.cogs):
                    await bot.remove_cog(cog)
                conn.close()

        with caplog.at_level(logging.WARNING):
            asyncio.run(main())
        bad = [r for r in caplog.records if r.levelno >= logging.ERROR
               and not r.getMessage().startswith(tuple(expected) or ("\0",))]
        assert not bad, [(r.getMessage(), r.exc_info) for r in bad]

    return go


async def household(fake):
    await fake.command(ANN, "setup")
    await fake.command(ANN, "join", partner=BEN)


def test_setup_join_and_the_starter_button(run):
    async def scenario(bot, fake):
        setup = await fake.command(ANN, "setup")
        assert setup.ephemeral and len(fake.channels) == 5
        early = await fake.click(ANN, setup.messages[-1], "starter")
        assert "Join the house first" in early.text and early.ephemeral
        await fake.command(ANN, "join")
        added = await fake.command(ANN, "join", partner=BEN)
        assert "Welcome home, Ben" in added.text
        for name in ("category", "dashboard", "home", "groceries", "photos"):
            channel = fake.channels[int(db.get_setting(bot.conn, f"channel:{name}"))]
            allowed = {int(o["id"]) for o in channel["permission_overwrites"] if int(o["allow"]) & 1024}
            assert allowed == {APP, ANN, BEN}, name
        done = await fake.click(ANN, setup.messages[-1], "starter")
        assert "are in" in done.text
        again = await fake.command(BEN, "setup", manage=True)
        assert "ready" in again.text and len(fake.channels) == 5

    run(scenario)


def test_join_before_setup_and_strangers_are_refused(run):
    async def scenario(bot, fake):
        await fake.command(ANN, "join", partner=BEN)
        await fake.command(BEN, "setup", manage=True)
        channel = fake.channels[int(db.get_setting(bot.conn, "channel:home"))]
        assert {int(o["id"]) for o in channel["permission_overwrites"]} >= {ANN, BEN}
        for name in ("me", "chore list", "wilson shop", "grocery list"):
            reply = await fake.command(STRANGER, name)
            assert "private household bot" in reply.text and reply.ephemeral
        assert await fake._send(4, STRANGER, fake._command_data("chore done", {"chore": ""})) is not None
        await bot.get_cog("Dashboard").refresh()
        dashboard = fake.in_channel("dashboard")[0]
        for label in ("Wilson", "Add", "Store", "Grocery list", "Log workout"):
            reply = await fake.click(STRANGER, dashboard, label)
            assert "private household bot" in reply.text and reply.ephemeral, label

    run(scenario)


def test_chore_add_done_together_undo(run):
    async def scenario(bot, fake):
        await household(fake)
        added = await fake.command(ANN, "chore add", name="Dishes", schedule="daily", points=20, who="rotate")
        assert added.ephemeral
        await fake.command(BEN, "chore add", name="Trash", schedule="once")
        await fake.command(ANN, "chore list")
        await fake.suggest(ANN, "chore add", "schedule", "every")
        await fake.suggest(ANN, "chore add", "who")
        await fake.suggest(ANN, "chore edit", "chore")
        dishes = next(c for c in await fake.suggest(ANN, "chore done", "chore") if "Dishes" in c["name"])
        reply = await fake.command(ANN, "chore done", chore=dishes["value"])
        assert reply.ephemeral
        posted = next(m for m in fake.in_channel("home") if "did **Dishes**" in m["content"])
        await fake.click(BEN, posted, "together")
        assert points.balance(bot.conn, ANN) == points.balance(bot.conn, BEN) == 10
        await fake.click(BEN, posted, "Undo")
        assert points.balance(bot.conn, ANN) == points.balance(bot.conn, BEN) == 0 and "undid" in posted["content"]
        await bot.get_cog("Dashboard").refresh()
        dashboard = fake.in_channel("dashboard")[0]
        pressed = await fake.click(BEN, dashboard, "Trash")
        assert pressed.ephemeral and points.balance(bot.conn, BEN) == 10
        twice = await fake.click(ANN, dashboard, "Trash")
        assert "already taken care of" in twice.text and twice.ephemeral
        await fake.command(BEN, "undo")
        nothing = await fake.command(BEN, "undo")
        assert nothing.ephemeral and "Nothing of yours" in nothing.text
        dishes = next(c for c in await fake.suggest(ANN, "chore skip", "chore") if "Dishes" in c["name"])
        await fake.command(ANN, "chore skip", chore=dishes["value"])
        gone = await fake.command(ANN, "chore skip", chore=dishes["value"])
        assert gone.ephemeral and "taken care of" in gone.text

    run(scenario)


def test_store_buy_fulfil_decline_and_goal(run):
    async def scenario(bot, fake):
        await household(fake)
        points.earn(bot.conn, ANN, 500, "chore", "seed", "", bot.now())
        empty = await fake.command(ANN, "store browse")
        assert "empty" in empty.text
        await fake.command(ANN, "store add", name="Dessert run", cost=100)
        await fake.suggest(ANN, "store edit", "reward")
        await fake.suggest(ANN, "store remove", "reward")

        async def buy():
            shop = await fake.command(ANN, "store browse")
            value = fake.button(shop.messages[-1], 3)["options"][0]["value"]
            await fake.click(ANN, shop.messages[-1], 3, values=[value])
            bought = await fake.click(ANN, shop.messages[-1], "Buy")
            assert "is yours" in bought.text
            return fake.in_channel("home")[-1]

        offer = await buy()
        own = await fake.click(ANN, offer, "Fulfilled")
        assert own.ephemeral and "partner" in own.text
        await fake.click(BEN, offer, "Fulfilled")
        assert "fulfilled" in offer["content"] and offer["components"] == []
        await fake.click(BEN, await buy(), "Decline")
        assert points.balance(bot.conn, ANN) == 400
        await buy()
        waiting = await fake.command(ANN, "store pending")
        await fake.click(ANN, waiting.messages[-1], "Cancel")
        assert points.balance(bot.conn, ANN) == 400
        await fake.command(ANN, "store goal_create", name="Trip", target=50)
        await fake.command(ANN, "store goal_add", amount=80)
        await fake.command(ANN, "me", chart=True)

    run(scenario)


def test_grocery_buttons_and_meals(run):
    async def scenario(bot, fake):
        await household(fake)
        await fake.command(ANN, "grocery add", items=", ".join(f"thing {i}" for i in range(30)))
        listing = fake.in_channel("groceries")[0]
        await fake.click(BEN, listing, "thing 0")
        assert fake.button(listing, "thing 0")["label"].startswith("✓")
        await fake.click(BEN, listing, "Next")
        assert fake.button(listing, "thing 25")
        await fake.click(BEN, listing, "Prev")
        await fake.click(BEN, listing, "Clear")
        opened = await fake.click(BEN, listing, "Add")
        await fake.submit(BEN, opened, "milk, 2 eggs")
        await fake.command(ANN, "grocery list")
        recipe = await fake.command(ANN, "meal recipe_add")
        await fake.submit(ANN, recipe, "Tacos", "shells, beans", "")
        await fake.suggest(ANN, "meal plan", "recipe", day="today")
        choice = (await fake.suggest(ANN, "meal plan", "recipe"))[0]["value"]
        await fake.command(ANN, "meal plan", day="today", recipe=choice, cook=BEN)
        for name in ("meal week", "meal shop", "meal recipe_list"):
            await fake.command(ANN, name)
        await fake.command(BEN, "meal cooked")
        assert points.balance(bot.conn, BEN) == 20

    run(scenario)


def test_bills_paid_and_reminders(run):
    async def scenario(bot, fake):
        await household(fake)
        await fake.command(ANN, "bill add", name="Rent", amount="1200", due="today", payer=BEN)
        await fake.command(ANN, "bill add", name="Net", amount="$60", due="today", autopay=True)
        await bot.get_cog("Bills").remind(bot.today())
        reminders = {m["content"]: m for m in fake.in_channel("home")}
        rent = next(m for text, m in reminders.items() if "Rent" in text)
        net = next(m for text, m in reminders.items() if "Net" in text)
        paid = await fake.click(BEN, rent, "Paid")
        assert "paid" in paid.text
        assert not rent["flags"] & 4096 and not net["flags"] & 4096  # bills always buzz, payer or not
        await fake.click(BEN, paid.messages[-1], "Undo")
        opened = await fake.click(ANN, net, "Paid")
        assert "60.00" in (await fake.submit(ANN, opened, "61")).text.replace("61.00", "60.00")
        choice = (await fake.suggest(ANN, "bill paid", "bill"))[0]["value"]
        await fake.command(ANN, "bill paid", bill=choice)
        await fake.suggest(ANN, "bill edit", "category")
        await fake.command(ANN, "bill list")
        await fake.command(ANN, "bill chart")

    run(scenario)


def test_refusals_stay_private(run):
    async def scenario(bot, fake):
        await household(fake)
        for name, words in (("bill chart", "Nothing paid"), ("undo", "Nothing of yours")):
            reply = await fake.command(ANN, name)
            assert reply.ephemeral and words in reply.text, name
        await fake.command(ANN, "project new", name="Garden")
        project = (await fake.suggest(ANN, "project task", "project"))[0]["value"]
        await fake.command(ANN, "project task", project=project, title="Dig")
        task = (await fake.suggest(ANN, "project done", "task"))[0]["value"]
        await fake.command(ANN, "project done", task=task)
        again = await fake.command(ANN, "project done", task=task)
        assert again.ephemeral and "already done" in again.text

    run(scenario)


def test_button_messages_are_not_tracked_so_no_timeout_can_unregister_them(run):
    async def scenario(bot, fake):
        await household(fake)
        points.earn(bot.conn, ANN, 500, "chore", "seed", "", bot.now())
        await fake.command(ANN, "store add", name="Dessert run", cost=100)
        store = bot._connection._view_store
        before = dict(store._dynamic_items)
        shop = await fake.command(ANN, "store browse")
        await fake.click(ANN, shop.messages[-1], 3, values=[fake.button(shop.messages[-1], 3)["options"][0]["value"]])
        await fake.click(ANN, shop.messages[-1], "Buy")
        waiting = await fake.command(ANN, "store pending")
        sent = int(waiting.messages[-1]["id"])
        assert sent not in store._synced_message_views and sent not in store._views
        assert not ui.persistent(PetButton()).timeout and ui.persistent(PetButton()).is_finished()
        assert store._dynamic_items == before
        await fake.click(ANN, waiting.messages[-1], "Cancel")

    run(scenario)

    run(scenario)


def test_photos_projects_events_fitness(run):
    async def scenario(bot, fake):
        await household(fake)
        await fake.command(ANN, "project new", name="Garden")
        project = (await fake.suggest(ANN, "project task", "project"))[0]["value"]
        await fake.command(ANN, "project task", project=project, title="Dig")
        await fake.command(ANN, "project task", project=project, title="Plant")
        shown = await fake.command(ANN, "project view", project=project)
        await fake.click(BEN, shown.messages[-1], "Dig")
        task = (await fake.suggest(ANN, "project done", "task"))[0]["value"]
        await fake.command(ANN, "project done", task=task)
        await fake.command(ANN, "project list")
        await fake.suggest(ANN, "photo add", "project", picture="a.png")
        saved = await fake.command(ANN, "photo add", picture="a.png", caption="us", project=project)
        assert saved.ephemeral and fake.in_channel("photos")[0]["attachments"]
        browse = await fake.command(BEN, "photo browse")
        await fake.click(BEN, browse.messages[-1], "Next")
        await fake.command(BEN, "photo random")
        await fake.command(ANN, "event add", title="Dentist", day="friday", time="3pm")
        assert len(fake.events) == 1
        event = (await fake.suggest(ANN, "event remove", "event"))[0]["value"]
        await fake.command(ANN, "event agenda")
        await fake.command(ANN, "event export")
        await fake.command(ANN, "event add", title="Trash night", day="friday", repeats="weekly")
        assert event
        await fake.command(ANN, "fit log", kind="Walk", minutes=20)
        await bot.get_cog("Dashboard").refresh()
        opened = await fake.click(BEN, fake.in_channel("dashboard")[0], "Log workout")
        await fake.submit(BEN, opened, "Gym", "45", "")
        for name in ("fit week", "fit history", "recap"):
            await fake.command(ANN, name)
        for reply in (await fake.command(ANN, "fit weight", pounds=180.0), await fake.command(ANN, "fit weight_chart"),
                      await fake.command(ANN, "fit delete_weight")):
            assert reply.ephemeral
        await fake.click(ANN, reply.messages[-1], "Delete all")
        await fake.command(ANN, "away", end="friday", who="household")
        await fake.command(ANN, "away", cancel=True, who="household")

    run(scenario)


def test_wilson_shop_and_dashboard_refresh(run):
    async def scenario(bot, fake):
        await household(fake)
        points.earn(bot.conn, ANN, 500, "chore", "seed", "", bot.now())
        cog = bot.get_cog("Dashboard")
        await cog.refresh()
        dashboard = fake.in_channel("dashboard")[0]
        await cog.refresh()
        assert len(fake.in_channel("dashboard")) == 1 and len(dashboard["attachments"]) == 1
        seen = await fake.command(ANN, "wilson see")
        await fake.click(ANN, seen.messages[-1], "Pet")
        await fake.click(ANN, dashboard, "Wilson")
        await fake.click(ANN, dashboard, "Store")
        await fake.click(ANN, dashboard, "Grocery list")
        shop = await fake.command(ANN, "wilson shop")
        assert shop.ephemeral
        await fake.click(ANN, shop.messages[-1], 3, values=["bowtie"])
        await fake.click(ANN, shop.messages[-1], "Buy")
        assert "bow tie" in fake.in_channel("home")[-1]["content"]
        del fake.messages[int(dashboard["id"])]
        await cog.refresh()
        assert len(fake.in_channel("dashboard")) == 1

    run(scenario)


def test_digest_that_could_not_be_posted_is_retried(run):
    async def scenario(bot, fake):
        await household(fake)
        morning = datetime(2027, 1, 14, 8, 0, tzinfo=TZ)
        fake.clock[0], fake.fail_posts = morning, True
        bot.jobs = [j for j in bot.jobs if j.name == "digest"]
        await bot.run_due_jobs(morning)
        assert len(fake.in_channel("home")) == 1  # only the welcome from /setup
        fake.fail_posts = False
        await bot.run_due_jobs(morning + timedelta(minutes=1))
        assert "Good morning" in fake.in_channel("home")[-1]["embeds"][0]["title"]

    run(scenario, expected=("could not post", "job digest failed"))


def test_setup_and_add_menu_need_no_commands(run):
    async def scenario(bot, fake):
        setup = await fake.command(ANN, "setup")
        panel = setup.messages[-1]
        assert "Join the house first" in (await fake.click(ANN, panel, "starter")).text
        await fake.click(ANN, panel, "Join the house")
        await fake.click(ANN, panel, 5, values=[str(BEN)])
        assert [m["user_id"] for m in db.members(bot.conn)] == [ANN, BEN]
        await fake.click(ANN, panel, "starter")
        assert fake.button(panel, 5)  # still there for whoever does these in another order
        await fake.command(ANN, "setup")
        welcome, = [m for m in fake.in_channel("home") if "Welcome home!" in m["content"]]
        assert welcome["attachments"]
        rooms = {c["name"] for c in fake.channels.values()}
        assert {"🐾・wilsons-spot", "🏡・living-room", "🛒・groceries", "📸・photo-wall"} <= rooms

        helped = await fake.click(BEN, welcome, "Help")
        assert helped.ephemeral
        await fake.click(BEN, helped.messages[-1], 3, values=["meals"])
        assert f"<#{db.get_setting(bot.conn, 'channel:groceries')}>" in helped.messages[-1]["embeds"][0]["description"]

        menu = await fake.click(BEN, welcome, "Add")
        assert menu.ephemeral

        async def add(button, *values):
            opened = await fake.click(BEN, menu.messages[-1], button)
            return await fake.submit(BEN, opened, *values)

        for button, values, words in (
                ("Chore", ("Feed the plants", "mondays and thursdays", "", "take turns"), "every Mon, Thu"),
                ("Dinner", ("Tacos", "", "me"), "Tacos (Ben cooking)"),
                ("Event", ("Vet", "friday", "3pm", "every week"), "every Fri"),
                ("Bill", ("Water", "$40", "1/20", ""), "monthly on day 20"),
                ("Project task", ("Garden", "Dig", ""), "New task for Garden")):
            reply = await add(button, *values)
            assert reply.ephemeral and "Done, it's in <#" in reply.text, (button, reply.text)
            assert words in fake.in_channel("home")[-1]["content"], button
        assert "milk" in (await add("Groceries", "milk, bread")).text

        picking = await fake.click(BEN, menu.messages[-1], "Project task")
        project = fake.button(picking.messages[-1], 3)["options"][0]["value"]
        opened = await fake.click(BEN, picking.messages[-1], 3, values=[project])
        await fake.submit(BEN, opened, "Plant", "5")
        assert "Plant" in fake.in_channel("home")[-1]["content"]

        bad = await add("Bill", "Gas", "lots", "friday", "")
        assert bad.ephemeral and "amount" in bad.text
        again = await fake.click(BEN, bad.messages[-1], "Try again")
        typed = [row["components"][0].get("value") for row in again.callback["data"]["components"]]
        assert typed[:3] == ["Gas", "lots", "friday"]
        await fake.submit(BEN, again, "Gas", "30", "friday", "")
        assert "Gas" in fake.in_channel("home")[-1]["content"]

        # errors raised after the form was accepted keep the typing too
        late = await add("Chore", "Feed the plants", "", "", "")
        assert "already a chore" in late.text and fake.button(late.messages[-1], "Try again")
        picking = await fake.click(BEN, menu.messages[-1], "Project task")
        opened = await fake.click(BEN, picking.messages[-1], 3, values=["new"])
        assert "1 to 20" in (await fake.submit(BEN, opened, "Shed", "Sweep", "99")).text
        assert not bot.conn.execute("SELECT 1 FROM projects WHERE name='Shed'").fetchone()

    run(scenario)


def test_wilson_care_panel_and_dinner_nudge(run):
    async def scenario(bot, fake):
        await household(fake)

        def later(**gap):
            fake.clock[0] += timedelta(**gap)

        start = fake.clock[0]
        for back in (3, 2, 1):
            fake.clock[0] = start - timedelta(days=back)
            await fake.command(ANN, "wilson walked")
        fake.clock[0] = start.replace(hour=19, minute=30)
        bot.jobs = [j for j in bot.jobs if j.name == "wilson_dinner"]
        await bot.run_due_jobs(fake.clock[0])
        nudge = fake.in_channel("home")[-1]
        assert nudge["content"] == "🍽️ Wilson's dinner isn't logged yet"
        assert (await fake.click(BEN, nudge, "Fed")).ephemeral
        assert "Ben fed Wilson" in fake.in_channel("home")[-1]["content"]

        seen = await fake.command(ANN, "wilson see")
        opened = await fake.click(ANN, seen.messages[-1], "Wilson")
        assert opened.ephemeral
        panel = opened.messages[-1]
        later(minutes=1)
        await fake.click(ANN, panel, "Fed")
        assert "Ben fed him at 7:30 PM" in panel["content"]
        await fake.click(ANN, panel, "Yes, log it")
        assert "Meal logged" in panel["content"] and "(Ann)" in panel["embeds"][0]["description"]
        later(minutes=1)
        await fake.click(ANN, panel, "We both walked")
        walk = fake.in_channel("home")[-1]
        assert "Ann and Ben walked Wilson. +5 pts each" in walk["content"]
        await fake.click(BEN, walk, "Undo")
        assert "undid Wilson's walk" in walk["content"]
        assert walk["flags"] & 4096  # nobody is pinged, so no phone buzzes
        for _ in range(3):
            later(minutes=1)
            await fake.click(ANN, panel, "Walked")
        posts = len(fake.in_channel("home"))
        later(minutes=1)
        await fake.click(ANN, panel, "Walked")  # past the paid walks
        assert "No extra points" in panel["content"] and len(fake.in_channel("home")) == posts
        for label in ("Walked", "Groomed", "Pet"):
            later(minutes=1)
            await fake.click(ANN, panel, label)
        await fake.command(BEN, "wilson groomed")

        # Outfits: preview first, no Buy button until it is affordable
        await fake.click(ANN, panel, "Outfits")
        await fake.click(ANN, panel, 3, values=["crown"])
        assert panel["attachments"][0]["filename"] == "preview.png" and "to go" in panel["content"]
        assert not any(i.get("label") == "Buy" for row in panel["components"] for i in row["components"])
        await fake.click(ANN, panel, "Back")
        assert panel["embeds"] and fake.button(panel, "Fed")
        await fake.command(ANN, "undo")

    run(scenario)


def test_notes_tuck_in_wilson_photos_surprise_and_countdown(run):
    async def scenario(bot, fake):
        await fake.command(ANN, "setup")
        await fake.command(ANN, "join")
        alone = await fake.command(ANN, "note", text="hi")
        assert alone.ephemeral and "/join" in alone.text
        await fake.command(ANN, "join", partner=BEN)

        now = await fake.command(ANN, "note", text="love you @everyone")
        posted = fake.in_channel("home")[-1]
        assert now.ephemeral and posted["content"] == f"<@{BEN}>" and "trots" in posted["embeds"][0]["title"]
        held = await fake.command(ANN, "note", text="good luck today", when="tomorrow")
        assert held.ephemeral and fake.in_channel("home")[-1] is posted
        opened = await fake._send(3, BEN, {"custom_id": NoteButton().item.custom_id, "component_type": 2},
                                  message={**posted, "components": [{"type": 1, "components": [NoteButton().item.to_component_dict()]}]})
        await fake.submit(BEN, opened, "coffee is on", "tomorrow")

        await fake.command(ANN, "photo add", picture="a.png", wilson=True)
        shown = await fake.command(BEN, "photo wilson")
        assert shown.messages[-1]["embeds"][0]["image"]["url"]

        await fake.command(ANN, "meal surprise")
        recipe = await fake.command(ANN, "meal recipe_add")
        await fake.submit(ANN, recipe, "Tacos", "shells", "")
        pick = await fake.command(ANN, "meal surprise")
        await fake.click(BEN, pick.messages[-1], "Pick again")
        await fake.click(BEN, pick.messages[-1], "Plan it tonight")
        assert "Tonight's dinner" in pick.messages[-1]["content"]

        await fake.command(ANN, "event add", title="Japan trip", day="2027-01-25", countdown=True)
        assert "⏳ Japan trip in 12 days" in events.summary(bot.conn, bot.today())

        cog = bot.get_cog("Notes")
        await cog.tuck_in(bot.today())
        assert "1 new photo" in fake.in_channel("home")[-1]["embeds"][0]["description"]

        morning = datetime(2027, 1, 14, 8, 0, tzinfo=TZ)
        fake.clock[0], fake.fail_posts = morning, True
        bot.jobs = [j for j in bot.jobs if j.name == "digest"]
        await bot.run_due_jobs(morning)
        assert len(notes.due(bot.conn, bot.today())) == 2
        fake.fail_posts = False
        await bot.run_due_jobs(morning + timedelta(minutes=1))
        digest = fake.in_channel("home")[-1]["embeds"][0]
        assert [f["value"] for f in digest["fields"][:2]] == ["good luck today", "coffee is on"]
        assert digest["image"]["url"] and not notes.due(bot.conn, bot.today())

    run(scenario, expected=("could not post", "job digest failed"))


def test_a_busy_care_day_stays_readable_on_the_dashboard(run):
    async def scenario(bot, fake):
        await household(fake)
        bot.conn.execute("UPDATE members SET name=name || ' of the Very Long Display Name'")
        for minute, kind in enumerate(("fed", "fed", "fed", "walk", "walk", "walk", "groom")):
            care.log(bot.conn, kind, ANN, bot.now() + timedelta(minutes=minute), together=True, again=True)
        await bot.get_cog("Dashboard").refresh()
        fields = fake.in_channel("dashboard")[0]["embeds"][0]["fields"]
        shown = next(f["value"] for f in fields if f["name"] == "🐾 Wilson")
        assert "Fed" in shown and "Walked" in shown and "Groomed" in shown

    run(scenario)


def test_anything_but_now_holds_a_note(run):
    async def scenario(bot, fake):
        await household(fake)
        await bot.get_cog("Dashboard").refresh()
        dashboard = fake.in_channel("dashboard")[0]
        for when in ("tmrw", "Tomorrow", "in the morning"):
            opened = await fake.click(ANN, dashboard, "Note")
            await fake.submit(ANN, opened, "surprise!", when)
        assert bot.conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 3
        assert not any(m["embeds"] for m in fake.in_channel("home"))
        for when in ("", " Now "):
            opened = await fake.click(ANN, dashboard, "Note")
            await fake.submit(ANN, opened, "hi", when)
        assert sum(bool(m["embeds"]) for m in fake.in_channel("home")) == 2

    run(scenario)


def test_setup_brings_back_a_deleted_welcome(run):
    async def scenario(bot, fake):
        def welcomes():
            return [m for m in fake.in_channel("home") if "Welcome home!" in m["content"]]

        await household(fake)
        await fake.command(ANN, "setup")
        assert len(welcomes()) == 1
        del fake.messages[int(welcomes()[0]["id"])]
        await fake.command(ANN, "setup")
        assert len(welcomes()) == 1

    run(scenario)


def test_surprise_dinner_keeps_tonights_cook(run):
    async def scenario(bot, fake):
        await household(fake)
        meals.add_recipe(bot.conn, "Tacos", "shells")
        meals.plan(bot.conn, bot.today(), "dinner", "Soup", cook=BEN)
        picked = await fake.command(ANN, "meal surprise")
        await fake.click(ANN, picked.messages[-1], "Plan it tonight")
        tonight = meals.find(bot.conn, bot.today(), "dinner")
        assert tonight["title"] == "Tacos" and tonight["cook"] == BEN

    run(scenario)


def labels(message):
    return [item.get("label") for row in message["components"] for item in row["components"]]


def survives_a_restart(bot, message):
    """Nothing in memory answers this message's buttons, only the registered templates."""
    store = bot._connection._view_store
    return int(message["id"]) not in store._views and int(message["id"]) not in store._synced_message_views


MORNING = datetime(2027, 1, 14, 8, 0, tzinfo=TZ)


def only_jobs(bot, *names):
    bot.jobs = [job for job in bot.jobs if job.name in names]


def test_a_dream_is_told_once_even_when_the_post_fails_first(run, postcards):
    async def scenario(bot, fake):
        await household(fake)
        points.earn(bot.conn, ANN, 25, "chore", "a", "", bot.now())
        points.earn(bot.conn, BEN, 15, "wilson", "b", "", bot.now())
        only_jobs(bot, "day_rollover", "digest")
        fake.clock[0], fake.fail_posts = MORNING, True  # the bot was off at 3 AM, so the rollover is late too
        for minute in range(3):
            fake.clock[0] = MORNING + timedelta(minutes=minute)
            await bot.run_due_jobs(fake.clock[0])
        assert dreams.untold(bot.conn)
        fake.fail_posts = False
        for minute in range(3, 6):
            fake.clock[0] = MORNING + timedelta(minutes=minute)
            await bot.run_due_jobs(fake.clock[0])
        hello, = [m for m in fake.in_channel("home") if m["embeds"]]
        greeting, dream = hello["embeds"]
        assert "Good morning" in greeting["title"] and dream["title"] == "🌙 Wilson's dream"
        assert "woke up with" in dream["description"] and dream["footer"]["text"] == "1 of 40 finds"
        assert dream["image"]["url"] == "attachment://dream.png" and len(hello["attachments"]) == 2
        assert dreams.untold(bot.conn) is None

        fake.clock[0] = MORNING + timedelta(days=1)  # a quiet day in between, so only the greeting
        await bot.run_due_jobs(fake.clock[0])
        assert len(fake.in_channel("home")[-1]["embeds"]) == 1
        assert bot.conn.execute("SELECT COUNT(*) FROM dreams").fetchone()[0] == 1

    run(scenario, expected=("could not post", "job digest failed"))


def test_the_digest_dreams_without_the_night_job_and_never_about_today(run, postcards):
    async def scenario(bot, fake):
        await household(fake)
        points.earn(bot.conn, ANN, 40, "chore", "a", "", bot.now())
        fake.clock[0] = MORNING
        points.earn(bot.conn, ANN, 40, "chore", "b", "", bot.now())
        only_jobs(bot, "digest")
        await bot.run_due_jobs(MORNING)
        assert [row["day"] for row in bot.conn.execute("SELECT day FROM dreams")] == ["2027-01-13"]
        assert len(fake.in_channel("home")[-1]["embeds"]) == 2

    run(scenario)


def test_a_morning_full_of_notes_leaves_room_for_the_dream(run, postcards):
    async def scenario(bot, fake):
        await household(fake)
        points.earn(bot.conn, ANN, 40, "chore", "a", "", bot.now())
        for _ in range(12):
            notes.hold(bot.conn, ANN, "x" * 500, bot.now())
        fake.clock[0] = MORNING
        only_jobs(bot, "digest")
        await bot.run_due_jobs(MORNING)  # FakeDiscord refuses more than 6000 characters over all embeds
        assert len(fake.in_channel("home")[-1]["embeds"]) == 2
        assert 0 < len(notes.due(bot.conn, bot.today())) < 12

    run(scenario)


def test_the_scrapbook_fills_up_and_opens_at_a_place(run, postcards):
    async def scenario(bot, fake):
        await household(fake)
        await bot.get_cog("Dashboard").refresh()
        dashboard = fake.in_channel("dashboard")[0]
        panel = (await fake.click(ANN, dashboard, "Wilson")).messages[-1]
        await fake.click(ANN, panel, "Pet")
        await fake.click(ANN, panel, "Scrapbook")
        assert not panel["content"] and labels(panel) == ["Back"]
        assert "waiting for its first dream" in panel["embeds"][0]["description"] and "0 of 40" in panel["embeds"][0]["description"]
        assert [a["filename"] for a in panel["attachments"]] == ["scrapbook.png"]
        await fake.click(ANN, panel, "Back")
        assert fake.button(panel, "Fed")

        for place, find in (("moon", 0), ("beach", 1), ("moon", 2)):
            bot.conn.execute("INSERT INTO dreams(day,place,find) VALUES((SELECT COUNT(*) FROM dreams),?,?)", (place, find))
        book = await fake.command(BEN, "wilson scrapbook")
        assert book.ephemeral
        page = book.messages[-1]
        assert "3 of 40 finds" in page["embeds"][0]["description"]
        assert [(o["label"], o["description"]) for o in fake.button(page, 3)["options"]] == [
            ("The beach", "1 of 4 finds"), ("The moon", "2 of 4 finds")]
        await fake.click(BEN, page, 3, values=["moon"])
        shown = page["embeds"][0]
        assert shown["title"] == "📖 The moon" and "Crumb of moon cheese" in shown["description"]
        assert shown["description"].count("Still to find") == 2 and "Toy rocket" not in shown["description"]
        assert [a["filename"] for a in page["attachments"]] == ["dream.png"]
        await fake.click(BEN, page, "Back")
        assert page["embeds"][0]["title"] == "📖 Wilson's scrapbook"
        await fake.click(BEN, page, "Back")
        assert fake.button(page, "Fed")
        assert "private household bot" in (await fake.command(STRANGER, "wilson scrapbook")).text

    run(scenario)


def test_thanks_joins_the_post_once_and_undo_still_works(run):
    async def scenario(bot, fake):
        await household(fake)
        await fake.command(ANN, "chore add", name="Dishes", schedule="daily", points=20)

        async def dishes(who):
            chore = (await fake.suggest(who, "chore done", "chore"))[0]["value"]
            await fake.command(who, "chore done", chore=chore)
            return [m for m in fake.in_channel("home") if "did **Dishes**" in m["content"]][-1]

        post = await dishes(ANN)
        assert labels(post) == ["Thanks", "Undo", "We did it together"]
        own = await fake.click(ANN, post, "Thanks")
        assert own.ephemeral and "your partner" in own.text
        assert "private household bot" in (await fake.click(STRANGER, post, "Thanks")).text
        assert "says thanks" not in post["content"]

        before, posts, done = copy.deepcopy(post), len(fake.in_channel("home")), post["content"]
        await fake.click(BEN, post, "Thanks")
        await fake.click(BEN, before, "Thanks")  # a double tap, sent before the button went away
        assert post["content"] == done + "\n💛 Ben says thanks" and labels(post) == ["Undo", "We did it together"]
        assert survives_a_restart(bot, post)
        assert bot.conn.execute("SELECT COUNT(*) FROM thanks").fetchone()[0] == 1
        assert len(fake.in_channel("home")) == posts and points.balance(bot.conn, BEN) == 0
        await fake.click(BEN, post, "Undo")
        assert "undid **Dishes**" in post["content"] and labels(post) == [] and points.balance(bot.conn, ANN) == 0

        again = await dishes(ANN)
        await fake.click(BEN, again, "Thanks")
        await fake.click(BEN, again, "We did it together")
        assert "Ann & Ben did" in again["content"] and labels(again) == ["Undo"]
        assert points.balance(bot.conn, ANN) == points.balance(bot.conn, BEN) == 10
        await bot.get_cog("Notes").tuck_in(bot.today())
        assert "💛 2 thank-yous" in fake.in_channel("home")[-1]["embeds"][0]["description"]

    run(scenario)


def test_thanks_on_care_and_workouts_but_not_on_shared_or_solo_ones(run):
    async def scenario(bot, fake):
        await fake.command(ANN, "setup")
        await fake.command(ANN, "join")
        await fake.command(ANN, "wilson fed")
        assert labels(fake.in_channel("home")[-1]) == ["Undo"]  # nobody else lives here yet
        await fake.command(ANN, "join", partner=BEN)
        care.log(bot.conn, "walk", ANN, bot.now(), together=True)

        await fake.command(BEN, "wilson walked")
        walk = fake.in_channel("home")[-1]
        await fake.click(ANN, walk, "Thanks")
        assert walk["content"].endswith("💛 Ann says thanks") and labels(walk) == ["Undo"]
        await fake.click(ANN, walk, "Undo")
        assert "undid Wilson's walk" in walk["content"]

        seen = await fake.command(ANN, "wilson see")
        panel = (await fake.click(ANN, seen.messages[-1], "Wilson")).messages[-1]
        fake.clock[0] += timedelta(minutes=1)
        await fake.click(ANN, panel, "We both walked")
        assert labels(fake.in_channel("home")[-1]) == ["Undo"]

        await bot.get_cog("Dashboard").refresh()
        opened = await fake.click(BEN, fake.in_channel("dashboard")[0], "Log workout")
        await fake.submit(BEN, opened, "Gym", "45", "")
        gym = fake.in_channel("home")[-1]
        assert "Gym" in gym["content"] and labels(gym) == ["Thanks"]
        for message in range(8):
            bot.conn.execute("INSERT INTO thanks VALUES(?,?,'2027-01-01')", (message, ANN))
        await fake.click(ANN, gym, "Thanks")
        assert labels(gym) == [] and "Ten thank-yous" in fake.in_channel("home")[-1]["content"]

    run(scenario)


def test_pick_for_me_offers_one_chore_and_pays_like_any_other(run):
    async def scenario(bot, fake):
        await household(fake)
        await bot.post("home", "x", view=ui.persistent(PickButton()))
        start = fake.in_channel("home")[-1]
        assert labels(start) == ["Pick for me"]
        assert "private household bot" in (await fake.click(STRANGER, start, "Pick for me")).text
        empty = await fake.click(ANN, start, "Pick for me")
        assert empty.ephemeral and "nothing left to pick" in empty.text and labels(empty.messages[-1]) == []

        for name, who in (("Dishes", None), ("Mop", None), ("Trash", str(BEN))):
            await fake.command(ANN, "chore add", name=name, schedule="daily", points=10, **({"who": who} if who else {}))
        picked = (await fake.click(ANN, start, "Pick for me")).messages[-1]
        first = picked["content"]
        assert labels(picked) == ["Did it", "Another"] and "Trash" not in first and "10 pts" in first
        await fake.click(ANN, picked, "Another")
        assert picked["content"] != first and "Trash" not in picked["content"] and survives_a_restart(bot, picked)
        again = copy.deepcopy(picked)
        await fake.click(ANN, picked, "Did it")
        done, = [m for m in fake.in_channel("home") if "Ann did" in m["content"]]
        assert labels(done) == ["Thanks", "Undo", "We did it together"] and points.balance(bot.conn, ANN) == 10
        assert "already taken care of" in (await fake.click(ANN, again, "Did it")).text and points.balance(bot.conn, ANN) == 10

        await fake.click(ANN, picked, "Another")
        assert picked["content"] == first and labels(picked) == ["Did it"]
        await fake.click(ANN, picked, "Did it")
        last = (await fake.click(ANN, start, "Pick for me")).messages[-1]
        assert "nothing left for you today" in last["content"] and "surprising Ben" in last["content"] and "Trash" in last["content"]
        await fake.click(ANN, last, "Did it")
        assert points.balance(bot.conn, ANN) == 30
        assert "nothing left to pick" in (await fake.click(ANN, start, "Pick for me")).text

    run(scenario)
