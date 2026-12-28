"""End-to-end flows through discord.py's real dispatch, against a fake Discord that enforces its limits.

Only the two HTTP doors are replaced (REST and interaction webhooks), so command parsing, autocomplete binding,
DynamicItem templates, gating, views and modals are all the library's own code.
"""
import asyncio
import copy
import io
import itertools
import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import discord
import pytest
from discord.webhook.async_ import AsyncWebhookAdapter

from homebase import icons, ui
from homebase.bot import CHANNELS, HomebaseBot
from homebase.cogs import household as household_cog
from homebase.cogs.chores import PickButton
from homebase.cogs.notes import NoteButton
from homebase.cogs.wilson import PetButton
from homebase.config import Config
from homebase.core import (achievements, away, bills, care, chores, db, dreams, events, fitness, food, groceries, meals, notes, plans, points,
                           prefs, projects, store)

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


V2 = 1 << 15  # the message flag for Components V2
BUTTON, SELECT, SECTION, TEXT, THUMBNAIL, GALLERY, SEPARATOR, CONTAINER, CHECKBOXES = 2, 3, 9, 10, 11, 12, 14, 17, 22
CONTAINED = (1, SECTION, TEXT, GALLERY, SEPARATOR)
PLAIN_EMOJI = set("✅➕❓↩✏✨⏳⚖")  # the ones we use from outside the emoji blocks; a symbol like ☰ is refused


def nested(components):
    """Every component, however deep."""
    for item in components:
        yield item
        yield from nested(item.get("components") or [])
        if "accessory" in item:
            yield item["accessory"]


def shown(message) -> str:
    """All the text on a Components V2 message."""
    return "\n".join(i["content"] for i in nested(message["components"]) if i["type"] == TEXT)


def check_v2(components: list, everything: list):
    assert len(everything) <= 40, "over 40 components"
    texts = [i["content"] for i in everything if i["type"] == TEXT]
    assert all(texts), "empty text"
    assert sum(map(len, texts)) <= 4000, "over 4000 characters"
    assert {i["type"] for i in components} <= {*CONTAINED, CONTAINER}
    for item in everything:
        inside = item.get("components") or []
        if item["type"] == CONTAINER:
            assert inside and {i["type"] for i in inside} <= set(CONTAINED)
        elif item["type"] == SECTION:
            assert 1 <= len(inside) <= 3 and {i["type"] for i in inside} == {TEXT}
            assert (item.get("accessory") or {}).get("type") in (BUTTON, THUMBNAIL), "a section needs its accessory"
        elif item["type"] == GALLERY:
            assert 1 <= len(item["items"]) <= 10


def check_message(body: dict, files: list, kept: list = ()):
    """What Discord would reject."""
    assert len(body.get("content") or "") <= 2000, "content too long"
    names = [f.filename for f in files] + list(kept)
    pictures = []
    total = 0
    for embed in body.get("embeds") or []:
        parts = [embed.get("title", ""), embed.get("description", ""), embed.get("footer", {}).get("text", "")]
        assert len(parts[0]) <= 256 and len(parts[1]) <= 4096
        assert len(embed.get("fields", [])) <= 25
        for field in embed.get("fields", []):
            assert 1 <= len(field["name"]) <= 256 and 1 <= len(field["value"]) <= 1024, field["name"]
            parts += [field["name"], field["value"]]
        total += sum(map(len, parts))
        pictures += [embed.get(key, {}).get("url", "") for key in ("image", "thumbnail")]
    assert total <= 6000, "embeds too long"
    components = body.get("components") or []
    everything = list(nested(components))
    if (body.get("flags") or 0) & V2:
        assert not body.get("content") and not body.get("embeds"), "content or embeds next to V2 components"
        check_v2(components, everything)
        pictures += [i["media"]["url"] for g in everything if g["type"] == GALLERY for i in g["items"]]
        pictures += [i["media"]["url"] for i in everything if i["type"] == THUMBNAIL]
    else:
        assert len(components) <= 5 and all(row["type"] == 1 for row in components), "V2 components without the flag"
    for url in pictures:
        if url.startswith("attachment://"):
            assert url[len("attachment://"):] in names, f"{url} has no file"
    seen = set()
    for item in everything:
        if item["type"] == 1:
            kinds = [i["type"] for i in item["components"]]
            assert 1 <= len(kinds) <= 5 and (len(kinds) == 1 or set(kinds) == {BUTTON})
        if "custom_id" not in item:
            assert item["type"] != BUTTON
            continue
        assert 1 <= len(item["custom_id"]) <= 100 and item["custom_id"] not in seen
        seen.add(item["custom_id"])
        assert len(item.get("label") or "") <= 80
        emoji = item.get("emoji") or {}
        emoji = "" if emoji.get("id") else emoji.get("name")
        assert not emoji or ord(emoji[0]) >= 0x1F000 or emoji[0] in PLAIN_EMOJI, f"{emoji} is not an emoji"
        if item["type"] == SELECT:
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
            out.append(shown(m))
        return "\n".join(out)

    @property
    def ephemeral(self):
        return bool(self.messages[-1].get("flags", 0) & 64)


class FakeDiscord:
    def __init__(self, bot):
        self.bot = bot
        self.ids = itertools.count(10_000)
        self.channels, self.messages, self.replies = {}, {}, {}
        self.events = {}  # Discord's own scheduled events
        self.emojis = []  # the ones that belong to the bot
        self.fail_posts, self.refuse_events = False, ()  # the methods Discord turns down for its events

    # ---- storage
    def store(self, channel_id, body, files, author=APP, flags=0):
        if body.get("enforce_nonce"):
            for message in self.messages.values():
                if message["nonce"] == body["nonce"]:
                    return message
        mid = next(self.ids)
        message = {"id": str(mid), "nonce": body.get("nonce"), "channel_id": str(channel_id), "type": 0, "author": user(author), "pinned": False,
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
        flags = message["flags"] | (body.get("flags") or 0) & V2  # an edit can turn V2 on, never off
        check_message({**message, **body, "flags": flags}, files, [] if replaced else [a["filename"] for a in message["attachments"]])
        message.update({k: v for k, v in body.items() if k in ("content", "embeds", "components")}, flags=flags)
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
        if path == "/applications/{application_id}/emojis":
            if method == "GET":
                return {"items": self.emojis}
            assert re.fullmatch(r"\w{2,32}", body["name"]) and len(body["image"]) < 256 * 1024 * 4 / 3
            self.emojis.append({"id": str(10 ** 18 + next(self.ids)), "name": body["name"]})
            return self.emojis[-1]
        if (method, path) == ("POST", "/guilds/{guild_id}/channels"):
            await asyncio.sleep(0.001)  # time enough for someone else to have the same idea
            for o in body.get("permission_overwrites", []):
                assert not (int(o["allow"]) | int(o["deny"])) & ~INVITE, "overwrite beyond the bot's permissions"
            cid = next(self.ids)
            data = {"id": str(cid), "guild_id": str(GUILD), "name": body["name"], "type": body["type"], "topic": body.get("topic"),
                    "position": 1 + max((c["position"] for c in self.channels.values()), default=0),  # at the bottom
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
        if (method, path) == ("GET", "/channels/{channel_id}/messages"):
            return [m for m in reversed(self.messages.values()) if m["channel_id"] == url[2].split("?")[0] and not m["flags"] & 64]
        if (method, path) == ("PUT", "/channels/{channel_id}/messages/pins/{message_id}"):
            self.messages[int(url[-1])]["pinned"] = True
            self.store(url[2], {}, [])["type"] = 6  # Discord's own notice about the pin
            return None
        if (method, path) == ("GET", "/guilds/{guild_id}/channels"):
            return list(self.channels.values())
        if (method, path) == ("PATCH", "/guilds/{guild_id}/channels"):
            for place in body:
                self.channels[int(place["id"])]["position"] = place["position"]
            return None
        if "/scheduled-events" in path:
            await asyncio.sleep(0)
            if method in self.refuse_events:
                raise self.error(discord.Forbidden, 403)
            eid = next(self.ids) if method == "POST" else int(url[4].split("?")[0])
            if method == "POST":
                assert 1 <= len(body["name"]) <= 100 and 1 <= len(body["entity_metadata"]["location"]) <= 100
                assert self.clock[0] < datetime.fromisoformat(body["scheduled_start_time"]) < datetime.fromisoformat(body["scheduled_end_time"])
                self.events[eid] = body
            elif eid not in self.events:
                raise self.error(discord.NotFound, 404)
            body = self.events.pop(eid) if method == "DELETE" else self.events[eid]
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
                assert 1 <= len(data["title"]) <= 45 and 1 <= len(data["components"]) <= 5
                for row in data["components"]:
                    item = row["component"] if row["type"] == 18 else row["components"][0]
                    assert 1 <= len(row.get("label") or item["label"]) <= 45 and len(row.get("description") or "") <= 100 and len(item.get("placeholder") or "") <= 100
                    assert len(item.get("value") or "") <= item.get("max_length", 4000) <= 4000
                    if item["type"] in (SELECT, CHECKBOXES):
                        assert row["type"] == 18 and 1 <= len(item["options"]) <= (25 if item["type"] == SELECT else 10)
                        assert item["min_values"] or not item["required"]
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
        for item in nested(message["components"]):
            if (item["type"] == label if isinstance(label, int) else
                    label in (item.get("label") or "") or label == item.get("custom_id")):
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
        rows, uploads = [], {}
        for row, v in zip(modal["components"], values):
            box = row["component"] if row["type"] == 18 else row["components"][0]  # a label holds one, a row a list
            answer = {"type": box["type"], "custom_id": box["custom_id"], "value": v}
            if box["type"] in (SELECT, CHECKBOXES):
                answer = {"type": box["type"], "custom_id": box["custom_id"], "values": list(v)}
            if box["type"] == 19:  # a file upload is answered with ids, and the files come along
                uploads = {a["id"]: a for a in [self.attachment(v)]}
                answer = {"type": 19, "custom_id": box["custom_id"], "values": list(uploads)}
            rows.append({"type": 18, "component": answer} if row["type"] == 18 else {"type": 1, "components": [answer]})
        data = {"custom_id": modal["custom_id"], "components": rows, **({"resolved": {"attachments": uploads}} if uploads else {})}
        reply = await self._send(5, uid, data, channel=opened.channel, message=opened.source)  # the message whose button opened it, if one did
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
        assert setup.ephemeral and len(fake.channels) == 10
        early = await fake.click(ANN, setup.messages[-1], "starter")
        assert "Join the house first" in early.text and early.ephemeral
        await fake.command(ANN, "join")
        added = await fake.command(ANN, "join", partner=BEN)
        assert "Welcome home, Ben" in added.text
        for name in ("category", *CHANNELS):
            channel = fake.channels[int(db.get_setting(bot.conn, f"channel:{name}"))]
            allowed = {int(o["id"]) for o in channel["permission_overwrites"] if int(o["allow"]) & 1024}
            assert allowed == {APP, ANN, BEN}, name
        done = await fake.click(ANN, setup.messages[-1], "starter")
        assert "are in" in done.text
        again = await fake.command(BEN, "setup", manage=True)
        assert "ready" in again.text and len(fake.channels) == 10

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
        for label in ("Wilson", "Add", "Undo", "Workout", "More", "Plan dinner"):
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
        private, post = reply.messages[-1], fake.in_channel("home")[-2]  # a badge came after it
        assert "Next: tomorrow" in private["content"] and "Next:" not in post["content"]
        await fake.click(ANN, private, "together")
        assert points.balance(bot.conn, ANN) == points.balance(bot.conn, BEN) == 10
        assert "Ann & Ben did **Dishes** together" in private["content"] and "Ann & Ben did **Dishes** together" in post["content"]
        await fake.click(ANN, private, "Undo")
        assert points.balance(bot.conn, ANN) == points.balance(bot.conn, BEN) == 0 and "undid" in private["content"]
        assert "Dishes** together" not in post["content"]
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
        assert "No rewards yet" in empty.text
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
        own = await fake.click(ANN, offer, "It happened")
        assert own.ephemeral and "partner" in own.text
        await fake.click(BEN, offer, "It happened")
        assert "Ben made this happen" in offer["content"] and offer["components"] == []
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
        assert "Page 1 of 2" in shown(listing)
        opened = await fake.click(BEN, listing, "Add")
        await fake.submit(BEN, opened, "milk, 2 eggs")
        await fake.command(ANN, "grocery list")
        recipe = await fake.command(ANN, "meal recipe_add")
        await fake.submit(ANN, recipe, "Tacos", "4", "shells, beans", "")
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
        paid = await fake.submit(BEN, await fake.click(BEN, rent, "Paid"), "1200", "")
        assert "paid" in paid.text
        assert not rent["flags"] & 4096 and not net["flags"] & 4096  # bills always buzz, payer or not
        await fake.click(BEN, paid.messages[-1], "Undo")
        opened = await fake.click(ANN, net, "Paid")
        assert "60.00" in (await fake.submit(ANN, opened, "61", "me")).text.replace("61.00", "60.00")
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
        opened = await fake.click(BEN, fake.in_channel("dashboard")[0], "Workout")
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
        shop = await fake.command(ANN, "wilson shop")
        assert shop.ephemeral
        await fake.click(ANN, shop.messages[-1], 3, values=["bowtie"])
        await fake.click(ANN, shop.messages[-1], "Buy")
        assert "bow tie" in fake.in_channel("home")[-1]["content"]
        del fake.messages[int(dashboard["id"])]
        await cog.refresh()
        assert len(fake.in_channel("dashboard")) == 1

    run(scenario)


@pytest.mark.parametrize("why,wrong", [
    ("content or embeds", {"content": "hi"}),
    ("content or embeds", {"embeds": [{"title": "hi"}]}),
    ("without the flag", {"flags": 0}),
    ("over 40", {"components": [{"type": TEXT, "content": "x"}] * 41}),
    ("over 40", {"components": [{"type": CONTAINER, "components": [
        {"type": SECTION, "components": [{"type": TEXT, "content": "x"}], "accessory": {"type": THUMBNAIL}}] * 14}]}),
    ("over 4000", {"components": [{"type": TEXT, "content": "x" * 2001}] * 2}),
    ("needs its accessory", {"components": [{"type": SECTION, "components": [{"type": TEXT, "content": "x"}]}]}),
    ("has no file", {"components": [{"type": GALLERY, "items": [{"media": {"url": "attachment://gone.png"}}]}]}),
    ("not an emoji", {"components": [{"type": 1, "components": [{"type": BUTTON, "custom_id": "x", "emoji": {"name": "☰"}}]}]}),
])
def test_the_fake_refuses_what_discord_refuses(why, wrong):
    fine = {"flags": V2, "components": [{"type": CONTAINER, "components": [{"type": TEXT, "content": "x"}]}]}
    check_message(fine, [])
    with pytest.raises(AssertionError, match=why):
        check_message({**fine, **wrong}, [])


async def redraw(bot, fake):
    """The dashboard after a refresh. Unpacking fails if anything else is left in Wilson's room."""
    await bot.get_cog("Dashboard").refresh()
    message, = fake.in_channel("dashboard")
    return message


def labels(message):
    return [i.get("label") for i in nested(message["components"]) if i["type"] == BUTTON]


def test_dashboard_shows_the_day_and_a_button_for_each_thing(run):
    async def scenario(bot, fake):
        await fake.command(ANN, "setup")
        assert "**Together**" not in shown(await redraw(bot, fake))  # nobody has joined yet
        await fake.command(ANN, "join", partner=BEN)
        conn, today = bot.conn, bot.today()
        board = await redraw(bot, fake)
        text = shown(board)
        assert board["pinned"] and board["attachments"] and board["flags"] & 4096  # nobody's phone buzzes
        assert "Wednesday, January 13" in text and "Wilson is napping" in text and "No chores on the list today." in text
        assert labels(board) == ["Plan dinner", "Feed or walk Wilson", "Add", "Workout", "Undo", "☰ More"]
        assert "0 of 400" in text and "waiting from before" not in text
        room = f"<#{db.get_setting(conn, 'channel:calendar')}>"
        assert f"📅 Nothing planned. Add something in {room}" in text
        events.add(conn, "Dentist", today + timedelta(days=2), today)
        assert f"📅 Nothing today or tomorrow. More in {room}" in shown(await redraw(bot, fake))
        events.add(conn, "Vet", today, today)
        assert f"📅 All day Vet\n📅 More in {room}" in shown(await redraw(bot, fake))

        chores.add(conn, "Dishes", 10, "daily", today)
        chores.add(conn, "Trash", 5, "weekly:mon", today - timedelta(days=2), "person", BEN)
        meals.plan(conn, today, "dinner", "Tacos", cook=BEN)
        bills.add(conn, "Rent", 120000, "monthly:12", today - timedelta(days=1))
        bills.add(conn, "Net", 6000, "monthly:13", today)
        bills.add(conn, "Water", 4000, "monthly:15", today)
        groceries.add(conn, "milk, eggs", ANN, bot.now())
        text = shown(board := await redraw(bot, fake))
        assert labels(board)[:5] == ["Trash · 5 pts · Ben", "Dishes · 10 pts", "Pick for me", "Cooked", "Paid"]
        assert "0 of 2 chores done today" in text and "waiting from before" in text
        assert "Trash" not in text and "Dishes" not in text  # the buttons already say it
        assert "Dinner: Tacos (Ben cooking)" in text and "Rent $1,200.00, still open from Jan 12" in text
        assert text.count("Rent") == 1 and "Net $60.00, due today" in text and "Water $40.00, due Fri Jan 15" in text
        assert f"2 things to get in <#{db.get_setting(conn, 'channel:groceries')}>" in text

        store.create_goal(conn, "Weekend trip", 200, bot.now())
        points.earn(conn, ANN, 100, "chore", "seed", "", bot.now())
        store.contribute(conn, ANN, 50, bot.now())
        store.buy(conn, store.add_reward(conn, "Dessert run", 30), ANN, bot.now())
        text = shown(await redraw(bot, fake))
        assert "Wilson is happy" in text and "100 of 400" in text
        assert "Weekend trip: 50 of 200 pts\n▰▰▱▱▱▱▱▱▱▱" in text and "Waiting to happen: Dessert run" in text
        assert "Ann 20 pts · Ben 0 pts" in text

        for number in range(12):
            chores.add(conn, f"Chore {number}", 1, "once", today)
        board = await redraw(bot, fake)
        assert labels(board).index("Cooked") == 13 and "and 2 more in ☰ More > All chores" in shown(board)

        away.add(conn, None, today, today, today)
        board = await redraw(bot, fake)
        assert "Away from home" in shown(board) and "of 14" not in shown(board) and labels(board)[0] == "Cooked"

    run(scenario)


def test_fullest_dashboard_stays_inside_discords_limits(run):
    async def scenario(bot, fake):
        await household(fake)
        conn, today, now = bot.conn, bot.today(), bot.now()
        week_ago = today - timedelta(days=7)
        conn.execute("UPDATE members SET name=?", ("_" * 32,))  # every character is escaped, so text doubles
        for n in range(30):
            name = f"{n}{'_' * 60}"
            chores.add(conn, name[:60], 50, "once", week_ago, "person", BEN)
            bills.add(conn, name[:60], 99999999, "monthly:7" if n < 15 else "monthly:14", week_ago)
            for day in (today, today + timedelta(days=1)):
                events.add(conn, name[:100], day, today, at="7pm", location="_" * 100)
            projects.add_task(conn, projects.create(conn, name, "", now), "Dig")
        for n in range(9):
            for kind in ("fed", "walk", "groom"):
                care.log(conn, kind, ANN, now + timedelta(minutes=n), together=True, again=True)
        meals.plan(conn, today, "dinner", "_" * 100, cook=BEN)
        groceries.add(conn, ",".join(f"thing {n}" for n in range(200)), ANN, now)
        for person in (ANN, BEN):
            points.earn(conn, person, 900000, "bonus", f"seed{person}", "", now)
            fitness.log(conn, person, "Run", 30, "", now)
        for n in range(5):
            store.buy(conn, store.add_reward(conn, f"{n}{'_' * 79}", 1), ANN, now)
        store.create_goal(conn, "_" * 80, 999999, now)
        store.contribute(conn, ANN, 1000, now)

        board = await redraw(bot, fake)  # the fake enforces 40 components and 4000 characters
        assert labels(board)[12:15] == ["Pick for me", "Cooked", "Paid"]
        for part in ("Fed", "Walked", "Dinner", "still open from", "Still open", "7:00 PM", "0/1 tasks", "workout days",
                     "200 things", "This week", "999999", "Waiting to happen", "To spend in", "dream", "and 18 more in"):
            assert part in shown(board), part

    run(scenario)


class Stopped(Exception):
    pass


@pytest.mark.parametrize("finished", [False, True])
@pytest.mark.parametrize("step", ["POST", "PUT", "DELETE"])
def test_old_embed_dashboard_is_replaced_once_even_if_we_stop_halfway(run, step, finished):
    async def scenario(bot, fake):
        await household(fake)
        old = fake.store(db.get_setting(bot.conn, "channel:dashboard"), {"embeds": [{"title": "Today"}]}, [])
        db.set_setting(bot.conn, "dashboard:message", old["id"])
        cog, working = bot.get_cog("Dashboard"), bot.http.request

        async def stop(route, **kwargs):  # post, pin, delete: stop just before or just after one of them
            if route.method != step:
                return await working(route, **kwargs)
            if finished:
                await working(route, **kwargs)
            raise Stopped

        bot.http.request = stop
        with pytest.raises(Stopped):
            await cog.refresh()
        bot.http.request = working
        await asyncio.gather(cog.refresh(), cog.refresh())
        board = await redraw(bot, fake)
        assert board["id"] != old["id"] and board["flags"] & V2 and board["pinned"]
        del fake.messages[int(board["id"])]  # deleted by hand
        again = await redraw(bot, fake)
        assert again["pinned"] and (await redraw(bot, fake))["id"] == again["id"]

    run(scenario)


def test_dashboard_buttons_leave_nothing_in_wilsons_room(run):
    async def scenario(bot, fake):
        await household(fake)
        await fake.command(BEN, "bill add", name="Rent", amount="1200", due="today")
        await fake.command(BEN, "bill add", name="Net", amount="60", due="today", autopay=True)
        board = await redraw(bot, fake)
        # the message isn't tracked, so its buttons work the same after a restart
        assert int(board["id"]) not in bot._connection._view_store._views

        opened = await fake.click(ANN, board, "Plan dinner")
        assert (await fake.submit(ANN, opened, "Tacos", "", "")).ephemeral
        assert "Tacos" in fake.in_channel("home")[-1]["content"]

        stale = board
        net = await fake.click(ANN, board, "Paid")
        assert (await fake.submit(ANN, net, "61.50", "me")).ephemeral
        assert "Net paid: $61.50 by Ann" in fake.in_channel("home")[-1]["content"]
        board = await redraw(bot, fake)
        rent = await fake.submit(BEN, await fake.click(BEN, board, "Paid"), "$1,200.00", "me")
        paid = fake.in_channel("home")[-1]
        assert rent.ephemeral and "Rent paid: $1,200.00 by Ben" in paid["content"]
        twice = await fake.click(ANN, stale, "Paid")
        assert twice.ephemeral and "already taken care of" in twice.text
        assert "Paid" not in labels(await redraw(bot, fake))
        await fake.click(ANN, paid, "Undo")
        board = await redraw(bot, fake)
        assert "Rent $1,200.00, due today" in shown(board)
        fake.fail_posts = True  # the answer, and so its Undo, stays with whoever tapped
        rent = await fake.submit(BEN, await fake.click(BEN, board, "Paid"), "$1,200.00", "me")
        fake.fail_posts = False
        await fake.click(BEN, rent.messages[-1], "Undo")
        assert "open again" in rent.messages[-1]["content"]
        assert [m["id"] for m in fake.in_channel("dashboard")] == [board["id"]]

    run(scenario, expected=("could not post",))


def test_cooked_button_pays_once_and_undo_checks_the_version(run):
    async def scenario(bot, fake):
        await household(fake)
        await fake.command(ANN, "meal plan", day="today", title="Tacos", cook=BEN)
        board = await redraw(bot, fake)
        assert "private household bot" in (await fake.click(STRANGER, board, "Cooked")).text
        told = await fake.click(BEN, board, "Cooked")
        post, private = fake.in_channel("home")[-1], told.messages[-1]
        assert told.ephemeral and "Ben cooked **Tacos** · +20 pts" in post["content"] and "+20 pts" in private["content"]
        twice = await fake.click(ANN, board, "Cooked")
        assert twice.ephemeral and "already marked cooked" in twice.text
        assert (points.balance(bot.conn, ANN), points.balance(bot.conn, BEN)) == (0, 20)
        board = await redraw(bot, fake)
        assert "Cooked" not in labels(board) and "Tacos (cooked by Ben)" in shown(board)

        first = copy.deepcopy(private)
        assert "private household bot" in (await fake.click(STRANGER, private, "Undo")).text
        await fake.click(BEN, private, "Undo")
        assert "Ben undid cooking Tacos" in private["content"] and private["components"] == []
        assert points.balance(bot.conn, BEN) == 0 and post not in fake.in_channel("home")
        again = (await fake.click(ANN, await redraw(bot, fake), "Cooked")).messages[-1]
        stale = await fake.click(BEN, first, "Undo")  # someone's phone still showed the old button
        assert stale.ephemeral and "already undone" in stale.text and points.balance(bot.conn, ANN) == 20
        fake.clock[0] += timedelta(hours=49)
        late = await fake.click(BEN, again, "Undo")
        assert late.ephemeral and "48 hours" in late.text and points.balance(bot.conn, ANN) == 20

        await fake.command(BEN, "meal plan", day="today", title="Soup")
        soup = await fake.command(BEN, "meal cooked")
        assert soup.ephemeral
        await fake.click(BEN, soup.messages[-1], "Undo")
        assert points.balance(bot.conn, BEN) == 0

    run(scenario)


def test_more_menu_looks_things_up_privately(run):
    async def scenario(bot, fake):
        await household(fake)
        board = await redraw(bot, fake)
        assert (await fake.click(STRANGER, board, "More")).ephemeral
        opened = await fake.click(ANN, board, "More")
        menu = opened.messages[-1]
        assert opened.ephemeral and [len(row["components"]) for row in menu["components"]] == [5, 5]
        for label in labels(menu):
            assert "private household bot" in (await fake.click(STRANGER, menu, label)).text, label
        posts = len(fake.in_channel("home"))

        async def tap(label):
            reply = await fake.click(ANN, menu, label)
            assert reply.ephemeral, label
            return reply

        mine = await tap("My points")
        assert "points start here" in mine.text and mine.messages[-1]["attachments"][0]["filename"] == "me.png"
        week = await tap("This week")
        assert "This week so far" in week.text and [a["filename"] for a in week.messages[-1]["attachments"]] == ["week.png"]
        assert "No chores yet" in (await tap("All chores")).text
        for n in range(14):
            chores.add(bot.conn, f"Chore {n}", 5, "once", bot.today())
        chores.add(bot.conn, "Windows", 5, "once", bot.today() + timedelta(days=9))
        everything = await tap("All chores")
        assert "**Windows** · Fri Jan 22 · 5 pts" in everything.text and labels(everything.messages[-1])[13:] == ["Chore 9", "Change a chore"]
        assert "No photos yet" in (await tap("Old photo")).text
        await fake.command(BEN, "photo add", picture="a.png", caption="us")
        assert "us" in (await tap("Old photo")).text
        assert "no recipes" in (await tap("Wilson picks dinner")).text
        assert "Nothing from the last 48 hours" in (await fake.click(ANN, fake.in_channel("dashboard")[0], "Undo")).text
        assert "Getting started" in (await tap("Help")).text
        assert len(fake.in_channel("home")) == posts  # looking is not news
        assert (await fake.click(ANN, everything.messages[-1], "Chore 13")).ephemeral
        assert any("did **Chore 13**" in m["content"] for m in fake.in_channel("home")[posts:])
        await redraw(bot, fake)

    run(scenario)


def test_more_menu_tells_home_what_changed(run):
    async def scenario(bot, fake):
        await household(fake)
        conn, today = bot.conn, bot.today()
        menu = (await fake.click(ANN, await redraw(bot, fake), "More")).messages[-1]

        def home():
            return fake.in_channel("home")[-1]["content"]

        async def form(label, *values):
            reply = await fake.submit(ANN, await fake.click(ANN, menu, label), *values)
            assert reply.ephemeral
            return reply

        # Wilson picks dinner
        meals.add_recipe(conn, "Tacos", "shells")
        pick = await fake.click(ANN, menu, "Wilson picks dinner")
        assert pick.ephemeral
        await fake.click(ANN, pick.messages[-1], "Pick again")
        await fake.click(ANN, pick.messages[-1], "Plan it tonight")
        assert "Tonight's dinner: **Tacos**" in home() and "Tacos" in shown(await redraw(bot, fake))

        # Shared goal: start it, then add to it
        assert "Try again" in labels((await form("Shared goal", "Trip", "lots")).messages[-1])
        await form("Shared goal", "Trip", "60")
        assert "Ann: 🎯 New shared goal: **Trip**, 60 points." in home()
        points.earn(conn, ANN, 50, "bonus", "seed", "", bot.now())
        asked = await fake.click(ANN, menu, "Shared goal")
        assert "You have 50" in asked.callback["data"]["components"][0]["components"][0]["label"]
        for wrong, words in ((" ", "at least 1"), ("55", "you have 50"), ("-5", "whole number")):
            assert words in (await form("Shared goal", wrong)).text
        assert points.balance(conn, ANN) == 50
        await form("Shared goal", "20")
        assert "Ann added 20 to **Trip**: 20/60" in home() and points.balance(conn, ANN) == 30
        stale = await fake.click(ANN, menu, "Shared goal")
        store.cancel_goal(conn, bot.now())
        store.create_goal(conn, "Sofa", 90, bot.now())
        assert "saving for Sofa now" in (await fake.submit(ANN, stale, "20")).text and points.balance(conn, ANN) == 50

        # Away: a bad answer, just me, home early, then both of us
        assert "me or both" in (await form("Away", "Sam", "friday")).text
        assert "before the start" in (await form("Away", "", "yesterday")).text
        await form("Away", "", "friday")
        assert "Ann is away Wed Jan 13 to Fri Jan 15" in home()
        assert away.is_away(conn, ANN, today) and not away.is_away(conn, BEN, today)
        early = await fake.click(ANN, menu, "Away")
        assert early.ephemeral and "Home early?" in early.text
        await fake.click(ANN, early.messages[-1], "back home")
        assert "Welcome back! Ann" in home() and not away.is_away(conn, ANN, today)
        twice = await fake.click(ANN, early.messages[-1], "back home")
        assert twice.ephemeral and "no current or upcoming" in twice.text
        await form("Away", "both", "friday")
        assert "The household is away" in home() and "Away from home" in shown(await redraw(bot, fake))
        await fake.click(BEN, (await fake.click(BEN, menu, "Away")).messages[-1], "back home")
        assert not away.household_away(conn, today)

        await redraw(bot, fake)

    run(scenario)


def test_undo_my_last_names_it_first_and_takes_back_only_that(run):
    async def scenario(bot, fake):
        await household(fake)
        conn, today = bot.conn, bot.today()
        for name in ("Dishes", "Trash"):
            chores.add(conn, name, 10, "daily", today)
        board = await redraw(bot, fake)
        await fake.click(ANN, board, "Dishes")
        assert "Ann did **Dishes**" in fake.in_channel("home")[-2]["content"]
        asked = await fake.click(ANN, board, "Undo")
        assert asked.ephemeral and "Your latest: **Dishes**" in asked.text and points.balance(conn, ANN) == 10
        fake.clock[0] += timedelta(minutes=1)
        await fake.click(ANN, board, "Trash")
        asked = await fake.click(ANN, board, "Undo")
        assert "Your latest: **Trash**" in asked.text and [o["label"] for o in fake.button(asked.messages[-1], 3)["options"]] == ["Dishes"]
        again = copy.deepcopy(asked.messages[-1])
        done = await fake.click(ANN, asked.messages[-1], "Yes")
        assert done.ephemeral and "Undid Trash." in done.text and points.balance(conn, ANN) == 10
        assert not any("Trash" in m["content"] for m in fake.in_channel("home"))  # as if it never happened
        twice = await fake.click(ANN, again, "Yes")  # must not go on to undo Dishes
        assert "already undone" in twice.text and points.balance(conn, ANN) == 10

        # either of you can take back what the other tapped, or what both did
        care.log(conn, "walk", ANN, bot.now(), together=True)
        fake.clock[0] += timedelta(minutes=1)
        theirs = (await fake.click(BEN, board, "Undo")).messages[-1]
        assert "Your latest: **Wilson's walk**" in theirs["content"]
        dishes, = fake.button(theirs, 3)["options"]
        assert (dishes["label"], dishes["description"]) == ("Dishes", "Ann")
        stale = copy.deepcopy(theirs)
        await fake.click(BEN, theirs, 3, values=[dishes["value"]])
        assert "Ben: ↩️ Undid Dishes." in theirs["content"] and points.balance(conn, ANN) == 5
        await fake.click(ANN, await redraw(bot, fake), "Dishes")
        again = await fake.click(BEN, stale, 3, values=[dishes["value"]])  # doesn't reach the one done since
        assert "already undone" in again.text and points.balance(conn, ANN) == 15
        await fake.command(ANN, "undo")
        await fake.click(ANN, stale, "Yes")
        assert points.balance(conn, ANN) == points.balance(conn, BEN) == 0
        await redraw(bot, fake)

    run(scenario)


def test_a_workout_tapped_by_mistake_can_be_undone(run):
    async def scenario(bot, fake):
        await household(fake)
        chores.add(bot.conn, "Dishes", 10, "daily", bot.today())
        board = await redraw(bot, fake)
        await fake.click(ANN, board, "Dishes")
        for minutes in (30, 5):  # a short one pays nothing
            fake.clock[0] += timedelta(minutes=1)
            await fake.submit(ANN, await fake.click(ANN, board, "Workout"), "Gym", str(minutes), "")
        for minutes, left in ((5, 20), (30, 10)):
            asked = await fake.click(ANN, board, "Undo")
            assert f"Your latest: **Gym, {minutes} min**" in asked.text
            assert f"Gym, {minutes} min" in fake.in_channel("home")[-1]["content"]
            undone = await fake.click(ANN, asked.messages[-1], "Yes")
            assert f"Undid Gym, {minutes} min" in undone.text and points.balance(bot.conn, ANN) == left
            assert not any(f"Gym, {minutes} min" in m["content"] for m in fake.in_channel("home"))
        # a menu left open doesn't reach a newer workout, though the database gives it the same id
        await fake.command(ANN, "fit log", kind="Run", minutes=20)
        menu = await fake.click(ANN, board, "Undo")
        await fake.command(ANN, "fit undo_log")
        fake.clock[0] += timedelta(minutes=1)
        await fake.command(ANN, "fit log", kind="Yoga", minutes=20)
        assert "already undone" in (await fake.click(ANN, menu.messages[-1], "Yes")).text and points.balance(bot.conn, ANN) == 20
        fake.clock[0] += timedelta(minutes=1)
        await fake.command(ANN, "wilson walked")
        menu = (await fake.click(ANN, board, "Undo")).messages[-1]
        assert [o["label"] for o in fake.button(menu, 3)["options"]] == ["Yoga, 20 min", "Dishes"]
        await fake.command(ANN, "undo")
        await fake.command(ANN, "undo")
        assert "**Dishes**" in (await fake.click(ANN, board, "Undo")).text

    run(scenario)


def test_digest_that_could_not_be_posted_is_retried(run):
    async def scenario(bot, fake):
        await household(fake)
        morning = datetime(2027, 1, 14, 8, 0, tzinfo=TZ)
        fake.clock[0], fake.fail_posts = morning, True
        bot.jobs = [j for j in bot.jobs if j.name == "digest"]
        await bot.run_due_jobs(morning)
        assert [m["type"] for m in fake.in_channel("home")] == [0, 6]  # only the welcome from /setup, and the note that it was pinned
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
        assert {title for title, _ in household_cog.LOOKS.values()} <= {c["name"] for c in fake.channels.values()}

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
                ("Event", ("Vet", "friday", "3pm", "Main St", "every week"), "every Fri, 3:00 PM Vet · Main St"),
                ("Bill", ("Water", "$40", "1/20", ""), "monthly on day 20"),
                ("Project task", ("Garden", "Dig", ""), "New task for Garden")):
            reply = await add(button, *values)
            assert reply.ephemeral and "You both see this in <#" in reply.text, (button, reply.text)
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
        assert nudge["content"] == "🥣 Wilson's dinner isn't logged yet"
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
        assert "Ann and Ben walked Wilson · +5 pts each" in walk["content"]
        undone = await fake.command(BEN, "undo")
        assert "Undid Wilson's walk" in undone.text and "Ann and Ben walked" not in walk["content"]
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
        await fake.submit(ANN, recipe, "Tacos", "4", "shells", "")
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
        text = shown(fake.in_channel("dashboard")[0])
        assert "Fed" in text and "Walked" in text and "Groomed" in text

    run(scenario)


def test_anything_but_now_holds_a_note(run):
    async def scenario(bot, fake):
        await household(fake)
        await bot.get_cog("Dashboard").refresh()
        more = (await fake.click(ANN, fake.in_channel("dashboard")[0], "More")).messages[-1]
        for when in ("tmrw", "Tomorrow", "in the morning"):
            opened = await fake.click(ANN, more, "Note")
            await fake.submit(ANN, opened, "surprise!", when)
        assert bot.conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 3
        assert not any(m["embeds"] for m in fake.in_channel("home"))
        for when in ("", " Now "):
            opened = await fake.click(ANN, more, "Note")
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


async def do_chore(fake, who, name):
    found = await fake.suggest(who, "chore done", "chore", name)
    return (await fake.command(who, "chore done", chore=found[0]["value"])).messages[-1]


def test_small_things_share_one_post_and_thanks_joins_it_once(run):
    async def scenario(bot, fake):
        await household(fake)
        for uid in (ANN, BEN):  # no badge in between
            bot.conn.execute("INSERT INTO achievements VALUES(?,'first_chore','2027-01-01')", (uid,))
        for name in ("Dishes", "Trash", "Mop"):
            chores.add(bot.conn, name, 10, "daily", bot.today())
        posts = len(fake.in_channel("home"))
        private = await do_chore(fake, ANN, "Dishes")
        assert private["flags"] & 64 and labels(private) == ["Undo", "We did it together"]
        assert "private household bot" in (await fake.click(STRANGER, private, "Undo")).text
        await do_chore(fake, ANN, "Trash")
        assert len(fake.in_channel("home")) == posts + 1  # one post for both
        post = fake.in_channel("home")[-1]
        rows = post["content"].splitlines()
        assert [r for r in rows if "Ann did" in r] == rows[:2] and rows[2].startswith("-# 🐶") and len(rows) == 3
        assert labels(post) == ["Thanks"] and survives_a_restart(bot, post) and post["flags"] & 4096

        own = await fake.click(ANN, post, "Thanks")
        assert own.ephemeral and "your partner" in own.text and "says thanks" not in post["content"]
        assert "private household bot" in (await fake.click(STRANGER, post, "Thanks")).text
        await fake.click(BEN, post, "Thanks")
        await fake.click(BEN, post, "Thanks")
        assert post["content"].count("💛 Ben says thanks") == 1
        assert bot.conn.execute("SELECT COUNT(*) FROM thanks").fetchone()[0] == 1 and points.balance(bot.conn, BEN) == 0

        await do_chore(fake, BEN, "Mop")  # now both have something on it, so both can say it
        await fake.click(ANN, post, "Thanks")
        assert post["content"].count("says thanks") == 2 and "Ben did **Mop**" in post["content"]
        await bot.get_cog("Notes").tuck_in(bot.today())
        assert "💛 2 thank-yous" in fake.in_channel("home")[-1]["embeds"][0]["description"]

    run(scenario)


def test_the_running_post_starts_again_below_the_talk_on_a_new_day_and_when_full(run):
    async def scenario(bot, fake):
        await household(fake)
        await bot.post("home", "One")
        first = fake.in_channel("home")[-1]
        await bot.post("home", "Two")
        assert first["content"] == "One\nTwo" and labels(first) == []  # news, so nobody to thank
        fake.store(int(first["channel_id"]), {"content": "Are you home for lunch?"}, [], author=ANN)
        await bot.post("home", "Three")
        second = fake.in_channel("home")[-1]
        assert first["content"] == "One\nTwo" and second["content"] == "Three"
        fake.clock[0] += timedelta(days=1)
        await bot.post("home", "Four")
        third = fake.in_channel("home")[-1]
        assert second["content"] == "Three" and third["content"] == "Four"
        for _ in range(12):
            await bot.post("home", "x" * 200)
        assert third["content"] != "Four" and fake.in_channel("home")[-1] is not third
        assert all(len(m["content"]) <= 1600 for m in fake.in_channel("home"))
        # one that was deleted by hand doesn't swallow what comes next
        del fake.messages[int(fake.in_channel("home")[-1]["id"])]
        await bot.post("home", "Five")
        assert fake.in_channel("home")[-1]["content"] == "Five"
        # everything at once still lands, each once
        request = bot.http.request

        async def slow(route, **kwargs):
            await asyncio.sleep(0.001)
            return await request(route, **kwargs)

        bot.http.request = slow
        await asyncio.gather(*(bot.post("home", f"Six {n}") for n in range(5)))
        assert sorted(fake.in_channel("home")[-1]["content"].splitlines()[1:]) == [f"Six {n}" for n in range(5)]

    run(scenario)


def test_undo_clears_its_line_or_says_so_when_the_post_is_old(run):
    async def scenario(bot, fake):
        await household(fake)
        for name in ("Dishes", "Trash"):
            chores.add(bot.conn, name, 10, "daily", bot.today())
        private = await do_chore(fake, ANN, "Dishes")
        assert "First chore" in fake.in_channel("home")[-1]["content"]  # Dishes is on a post that is no longer the last
        old = fake.in_channel("home")[-2]
        await fake.click(BEN, old, "Thanks")
        await fake.click(ANN, private, "Undo")
        assert old not in fake.in_channel("home")  # nothing was left on it, and a thank-you for nothing goes too
        private = await do_chore(fake, ANN, "Trash")
        fake.clock[0] += timedelta(days=1)
        await bot.post("home", "Morning")
        await fake.click(ANN, private, "Undo")
        assert fake.in_channel("home")[-1]["content"].splitlines()[:2] == ["Morning", "↩️ Ann undid **Trash**."]
        assert points.balance(bot.conn, ANN) == 0

    run(scenario)


def test_the_running_post_keeps_up_with_what_changes_later(run):
    async def scenario(bot, fake):
        await household(fake)
        for uid in (ANN, BEN):
            bot.conn.execute("INSERT INTO achievements VALUES(?,'first_chore','2027-01-01')", (uid,))
        for name in ("Dishes", "Trash", "Mop", "Bins"):
            chores.add(bot.conn, name, 10, "daily", bot.today())
        home = lambda: fake.in_channel("home")[-1]["content"]
        dishes, trash = await do_chore(fake, ANN, "Dishes"), await do_chore(fake, BEN, "Trash")
        post = fake.in_channel("home")[-1]
        await fake.click(ANN, post, "Thanks")
        await fake.click(BEN, trash, "Undo")  # what Ann said thanks for is gone, and so is Wilson's cheer for it
        assert home().splitlines() == ["✅ Ann did **Dishes** · +10 pts"]

        mop = await do_chore(fake, ANN, "Mop")
        fake.store(int(post["channel_id"]), {"content": "Hi!"}, [], author=BEN)
        await bot.post("home", "Something else")
        await fake.click(ANN, dishes, "We did it together")  # that line is on the post above the talk
        assert "Ann & Ben did **Dishes** together" in home() and fake.in_channel("home")[-1] is not post

        fake.store(int(post["channel_id"]), {"content": "Hello!"}, [], author=ANN)
        await do_chore(fake, ANN, "Bins")
        latest, patch = fake.in_channel("home")[-1], fake.patch
        bins = (await fake.click(ANN, await redraw(bot, fake), "Undo")).messages[-1]

        def refuse(mid, *args):
            if mid == int(latest["id"]):
                raise fake.error(discord.HTTPException, 500)
            return patch(mid, *args)

        await bot.post("home", "One more thing")
        fake.patch = refuse
        await fake.click(ANN, bins, "Yes")
        assert "Bins" in latest["content"]  # Discord had a hiccup
        fake.patch = patch
        await bot.post("home", "And another")
        assert latest["content"].splitlines() == ["One more thing", "And another"] and mop

        for _ in range(4):
            fake.clock[0] += timedelta(minutes=1)
            extra = await fake.command(ANN, "wilson walked")
        before = home()
        assert "No extra points" in extra.text
        await fake.click(ANN, extra.messages[-1], "Undo")
        assert home() == before  # an unpaid extra was never mentioned

    run(scenario, expected=("could not take a line back",))


def test_a_button_on_an_older_kind_of_post_still_works(run):
    """Each thing had its own post, with Thanks and Undo on it, before the running post."""
    async def scenario(bot, fake):
        await household(fake)
        chore = chores.add(bot.conn, "Dishes", 10, "daily", bot.today())
        row = chores.due(bot.conn, bot.today())[0]
        chores.complete(bot.conn, row["id"], row["rev"], ANN, bot.now())
        from homebase.cogs.chores import UndoButton
        from homebase.cogs.notes import ThanksButton
        await bot.home_channel("home").send("✅ Ann did it", view=ui.persistent(ThanksButton(ANN), UndoButton(row["id"], row["rev"])))
        post = fake.in_channel("home")[-1]
        assert chore and (await fake.click(ANN, post, "Thanks")).ephemeral
        for _ in range(2):
            await fake.click(BEN, post, "Thanks")
        assert post["content"] == "✅ Ann did it\n💛 Ben says thanks"
        posts = len(fake.in_channel("home"))
        await fake.click(BEN, post, "Undo")
        assert "undid **Dishes**" in post["content"] and len(fake.in_channel("home")) == posts

    run(scenario)


def test_thanks_needs_a_partner_and_someone_who_did_something(run):
    async def scenario(bot, fake):
        await fake.command(ANN, "setup")
        await fake.command(ANN, "join")
        fed = await fake.command(ANN, "wilson fed")
        assert labels(fake.in_channel("home")[-1]) == [] and labels(fed.messages[-1]) == ["Undo"]
        await fake.command(ANN, "join", partner=BEN)
        await fake.command(BEN, "wilson walked")
        walk = fake.in_channel("home")[-1]
        assert labels(walk) == ["Thanks"] and "Ben walked Wilson" in walk["content"]
        await bot.get_cog("Dashboard").refresh()
        opened = await fake.click(BEN, fake.in_channel("dashboard")[0], "Workout")
        await fake.submit(BEN, opened, "Gym", "45", "")
        assert "Gym" in walk["content"]
        for message in range(9):
            bot.conn.execute("INSERT INTO thanks VALUES(?,?,'2027-01-01')", (message, ANN))
        await fake.click(ANN, walk, "Thanks")
        assert "Ten thank-yous" in fake.in_channel("home")[-1]["content"]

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
        assert labels(done) == ["Thanks"] and points.balance(bot.conn, ANN) == 10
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


# ---- the start-here room
def test_start_here_explains_the_server_with_buttons_that_exist(run):
    async def scenario(bot, fake):
        await household(fake)
        cog = bot.get_cog("Guide")
        await cog.refresh()
        await bot.get_cog("Groceries").refresh()
        guide, = fake.in_channel("guide")
        text = shown(guide)
        assert guide["pinned"] and [a["filename"] for a in guide["attachments"]] == ["start-here.png"] and "House rules" in text
        assert all(bot.where(name) in text for name in CHANNELS if name != "guide") and "{" not in text
        room = fake.channels[int(guide["channel_id"])]
        assert not any(int(o["allow"]) & 2048 for o in room["permission_overwrites"] if int(o["id"]) in (ANN, BEN))

        board = await redraw(bot, fake)
        panel = (await fake.click(ANN, board, "Wilson")).messages[-1]
        more = (await fake.click(ANN, board, "More")).messages[-1]
        store.starter(bot.conn)
        real = {label for message in (board, panel, more, await calendar(bot, fake), await rewards(bot, fake), fake.in_channel("groceries")[0])
                for label in labels(message)} | {"It happened"}
        named = re.findall(r"\*\*[^\w\s*]+ ?([\w ]+)\*\*", text)
        assert len(named) == 7 and "**Get**" in text and {name.strip() for name in named} <= {label.lstrip("☰ ") for label in real}

        helped = await fake.click(BEN, guide, "Help")
        assert helped.ephemeral and "Getting started" in str(helped.messages[-1]["embeds"])
        await cog.refresh()
        assert fake.in_channel("guide") == [guide]
        before = guide["components"]
        guide["components"], cog.shown = [], None  # a new version of the bot, with other words
        await cog.refresh()
        assert guide["components"] == before
        del fake.messages[int(guide["id"])]
        await cog.refresh()
        assert len(fake.in_channel("guide")) == 1  # it comes back

    run(scenario)


# ---- the bills room
async def money(bot, fake):
    await bot.get_cog("BillsRoom").refresh()
    message, = fake.in_channel("bills")
    return message


def test_bills_are_split_and_settled_in_one_total(run):
    async def scenario(bot, fake):
        await household(fake)
        conn = bot.conn

        def home():
            return fake.in_channel("home")[-1]["content"]

        empty = await money(bot, fake)
        assert empty["pinned"] and "You two are even" in shown(empty) and labels(empty) == ["Add a bill"]
        for name, amount, split in (("Rent", "1000", ""), ("Power", "100", "ben 30%"), ("Phone", "50.01", "me")):
            assert (await fake.submit(ANN, await fake.click(ANN, empty, "Add a bill"), name, amount, "today", "", split)).ephemeral
        board = await money(bot, fake)
        assert "Ann 70%, Ben 30%" in shown(board) and "Ann 100%, Ben 0%" in shown(board) and "half each" in shown(board)

        async def pay(uid, name, amount, who):
            row = next(r for r in bills.open_instances(conn) if r["name"] == name)
            form = await fake.click(uid, await money(bot, fake), f"hb:bill:paid:{row['bill_id']}:{row['id']}:{row['rev']}")
            return await fake.submit(uid, form, amount, who)

        await pay(ANN, "Rent", "1000", "me")
        assert "Rent paid: $1,000.00 by Ann. Ben's part is $500.00." in home() and "Ben owes Ann **$500.00**" in home()
        await pay(ANN, "Power", "120", "ben")  # Ann taps for Ben: her part is 70%
        assert "by Ben. Ann's part is $84.00" in home() and "Ben owes Ann **$416.00**" in home()
        undo = fake.in_channel("home")[-1]
        await pay(BEN, "Phone", "50.01", "")  # all Ann's
        assert "Ben owes Ann **$365.99**" in home() and "Ben owes Ann **$365.99**" in shown(await redraw(bot, fake))
        await fake.click(ANN, undo, "Undo")
        assert "Ben owes Ann **$449.99**" in undo["content"]

        bills.edit(conn, next(r["bill_id"] for r in bills.open_instances(conn) if r["name"] == "Rent"), bot.today(), split=(ANN, 100))
        board = await money(bot, fake)
        assert "Ben owes Ann **$449.99**" in shown(board)  # what was paid keeps the split it had
        form = await fake.click(BEN, board, "Paid back")
        assert form.callback["data"]["components"][0]["components"][0]["value"] == "$449.99"
        assert "up to $449.99" in (await fake.submit(BEN, form, "500")).text
        await fake.submit(ANN, await fake.click(ANN, board, "Paid back"), "49.99")
        assert "Ben paid Ann back $49.99" in home() and "Ben owes Ann **$400.00**" in home()
        part, both = fake.in_channel("home")[-1], [await fake.click(uid, board, "Paid back") for uid in (ANN, BEN)]
        await fake.submit(ANN, both[0], "400")
        assert "you two are even" in home()
        assert "settled already" in (await fake.submit(BEN, both[1], "400")).text
        board = await money(bot, fake)
        assert "Paid back" not in labels(board) and "You two are even" in shown(board) and "Ben paid Phone" in shown(board)
        twice = copy.deepcopy(part)
        await fake.click(BEN, part, "Undo")
        assert "Ben owes Ann **$49.99**" in part["content"] and "already undone" in (await fake.click(BEN, twice, "Undo")).text
        fake.clock[0] += timedelta(hours=49)
        assert "48 hours" in (await fake.click(BEN, fake.in_channel("home")[-1], "Undo")).text

    run(scenario)


def test_bills_change_from_their_room(run):
    async def scenario(bot, fake):
        await household(fake)
        await fake.command(ANN, "bill add", name="Rent", amount="1000", due="1/31", split="ben 60")
        board = await money(bot, fake)

        async def opened():
            asked = (await fake.click(ANN, board, "Change or remove")).messages[-1]
            await fake.click(ANN, asked, 3, values=[fake.button(asked, 3)["options"][0]["value"]])
            return asked, await fake.click(ANN, asked, "Change")

        card, form = await opened()
        filled = [row["components"][0].get("value") for row in form.callback["data"]["components"]]
        assert filled == ["Rent", "$1,000.00", "1/31/2027", "every month", "Ben 60%"]
        assert "Nothing was changed" in (await fake.submit(ANN, form, *filled)).text
        await fake.submit(ANN, (await opened())[1], "Rent", "1100", "1/31/2027", "every month", "")
        row, = bills.open_instances(bot.conn)
        assert (row["cents"], row["split_user"], row["due"]) == (110000, None, "2027-01-31")
        await fake.submit(ANN, (await opened())[1], "Rent", "$1,100.00", "2/3/2027", "every month", "")
        assert "monthly on day 3, next due Wed Feb 3, half each" in fake.in_channel("home")[-1]["content"]
        for wrong in ("ben 120", "sam"):
            assert "Try again" in labels((await fake.submit(ANN, (await opened())[1], *filled[:4], wrong)).messages[-1])
        await fake.click(ANN, card, "Remove")
        await fake.click(ANN, card, "Yes")
        assert not bills.open_instances(bot.conn) and "Removed **Rent**" in fake.in_channel("home")[-1]["content"]
        assert "no bill to change" in (await fake.click(ANN, board, "Change or remove")).text

    run(scenario)


def test_a_paid_form_left_open_pays_only_its_own_bill(run):
    async def scenario(bot, fake):
        await household(fake)
        rent = bills.add(bot.conn, "Rent", 100000, "monthly:13", bot.today())
        first, = bills.open_instances(bot.conn)
        bills.pay(bot.conn, first["id"], 0, ANN, None, bot.now())
        form = await fake.click(BEN, await money(bot, fake), "Paid")  # next month's
        bills.unpay(bot.conn, first["id"], bot.now())
        gum = bills.add(bot.conn, "Gum", 200, "once", bot.today())  # gets the id the undo freed
        assert "already taken care of" in (await fake.submit(BEN, form, "1000", "me")).text and bills.owed(bot.conn) is None
        row = next(r for r in bills.open_instances(bot.conn) if r["bill_id"] == gum)
        paid = bills.pay(bot.conn, row["id"], row["rev"], ANN, None, bot.now())
        bills.remove(bot.conn, gum)
        assert bills.owed(bot.conn) == (BEN, ANN, 100)
        bills.unpay(bot.conn, paid["id"], bot.now())  # a mistake can be undone after the bill is gone, and it stays gone
        assert bills.owed(bot.conn) is None and [r["bill_id"] for r in bills.open_instances(bot.conn)] == [rent]

    run(scenario)


def test_the_bills_room_at_its_fullest(run):
    async def scenario(bot, fake):
        await household(fake)
        for n in range(12):
            bills.add(bot.conn, f"{n:02}" + "_" * 58, 99999999, "monthly:13", bot.today(), split=(ANN, 33), autopay=True)
        for row in bills.open_instances(bot.conn)[:6]:
            bills.pay(bot.conn, row["id"], row["rev"], ANN, None, bot.now())
        board = await money(bot, fake)  # the fake enforces 40 components and 4000 characters
        assert labels(board) == ["Paid"] * 8 + ["Add a bill", "Paid back", "Change or remove", "What we spent"] and "4 more" in shown(board)

    run(scenario)


def test_nobody_owes_anything_while_living_alone(run):
    async def scenario(bot, fake):
        await fake.command(ANN, "setup")
        await fake.command(ANN, "join")
        await fake.command(ANN, "bill add", name="Rent", amount="1000", due="today")
        paid = await fake.submit(ANN, await fake.click(ANN, await money(bot, fake), "Paid"), "1000", "me")
        assert "⚖️" not in fake.in_channel("home")[-1]["content"] + shown(await money(bot, fake)) and paid.ephemeral
        await fake.command(ANN, "join", partner=BEN)
        assert bills.owed(bot.conn) is None

    run(scenario)


# ---- the rewards room
async def rewards(bot, fake):
    await bot.get_cog("Rewards").refresh()
    message, = fake.in_channel("rewards")
    return message


def test_points_are_spent_in_the_rewards_room(run):
    async def scenario(bot, fake):
        await household(fake)
        empty = await rewards(bot, fake)
        assert "Nothing here yet" in shown(empty) and labels(empty) == ["Add a reward", "Shared goal"]
        form = await fake.click(BEN, empty, "Add a reward")
        bad = await fake.submit(BEN, form, "Nap", "lots", "")
        form = await fake.click(BEN, bad.messages[-1], "Try again")
        assert (await fake.submit(BEN, form, "Nap *now*", "20", "An hour")).ephemeral
        assert "Added **Nap" in fake.in_channel("home")[-1]["content"]
        points.earn(bot.conn, ANN, 30, "chore", "seed", "", bot.now())
        board = await rewards(bot, fake)
        assert "**Ann** has 30 pts · **Ben** has 0 pts" in shown(board) and "Ann can get this now" in shown(board)

        assert "20 to go" in (await fake.click(BEN, board, "Get")).text
        asked = await fake.click(ANN, board, "Get")
        assert asked.ephemeral and "You'll have 10 left" in asked.text and points.balance(bot.conn, ANN) == 30
        await fake.click(ANN, asked.messages[-1], "Buy")
        assert points.balance(bot.conn, ANN) == 10 and "got **Nap" in fake.in_channel("home")[-1]["content"]
        assert "waiting to happen" in shown(await rewards(bot, fake)) and await rewards(bot, fake) is board
        await fake.click(BEN, fake.in_channel("home")[-1], "It happened")
        assert "waiting to happen" not in shown(await rewards(bot, fake))
        store.remove_reward(bot.conn, store.rewards(bot.conn)[0]["id"])
        assert "isn't there any more" in (await fake.click(ANN, copy.deepcopy(board), "Get")).text

    run(scenario)


def test_his_own_emoji_replace_the_ordinary_ones(run, monkeypatch):
    monkeypatch.setattr(icons, "_known", {})

    async def scenario(bot, fake):
        await household(fake)
        assert "✅" not in icons.STANDS_FOR.values() and icons.dress("✅ ▰▱") == "✅ ▰▱"
        await icons.load(bot)
        count = len(fake.emojis)
        await icons.load(bot)
        assert len(fake.emojis) == count == len(icons.BARS | set(icons.STANDS_FOR.values()))
        assert re.fullmatch(r"<:check_\w+:\d+> <:bar_start_on_\w+:\d+><:bar_mid_off_\w+:\d+><:bar_end_off_\w+:\d+>", icons.dress("✅ ▰▱▱"))
        assert icons.dress("✅" * 100) == "✅" * 100  # too long with his
        assert icons.dress("`🎁` 🎁").startswith("`🎁` <:gift_")

        store.create_goal(bot.conn, "Trip", 100, bot.now())
        board = await redraw(bot, fake)
        assert "<:target_" in shown(board) and "▱" not in shown(board) and fake.button(board, "Undo")["emoji"]["name"].startswith("undo_")
        await bot.post("home", "🎁 for you", ping=[ANN])
        assert fake.in_channel("home")[-1]["content"].endswith("🎁 for you")  # a notification can't show his
        for n in range(60):
            await bot.post("home", f"✅ Chore {n}")
        posts = [m["content"] for m in fake.in_channel("home") if "Chore" in m["content"]]
        assert len(posts) > 1 and not any("✅" in p for p in posts)

    run(scenario)


def test_what_was_spent_is_shown_from_the_bills_room(run):
    async def scenario(bot, fake):
        await household(fake)
        conn, today = bot.conn, bot.today()
        bills.add(conn, "Rent", 90000, "once", today)
        cog = bot.get_cog("BillsRoom")
        await cog.refresh()
        board = fake.in_channel("bills")[-1]
        assert "What we spent" not in labels(board)
        due = bills.open_instances(conn)[0]
        bills.pay(conn, due["id"], due["rev"], ANN, None, bot.now())
        await cog.refresh()
        spent = await fake.click(BEN, board, "What we spent")
        assert spent.ephemeral and [a["filename"] for a in spent.messages[-1]["attachments"]] == ["month.png"]

    run(scenario)


def test_the_rewards_room_at_its_fullest(run):
    async def scenario(bot, fake):
        await household(fake)
        for n in range(25):
            store.add_reward(bot.conn, f"{n:02}" + "_" * 78, 10, "_" * 200)
        points.earn(bot.conn, ANN, 500, "chore", "seed", "", bot.now())
        for item in store.rewards(bot.conn)[:9]:
            store.buy(bot.conn, item["id"], ANN, bot.now())
        store.create_goal(bot.conn, "_" * 80, 1000, bot.now())
        board = await rewards(bot, fake)  # the fake enforces 40 components and 4000 characters
        assert labels(board) == ["Get for 10"] * 8 + ["Waiting", "Add a reward", "Change or remove", "All rewards", "Shared goal"]
        assert [a["filename"] for a in board["attachments"]] == ["rewards.png", "goal.png"]
        await fake.bot.get_channel(int(board["channel_id"])).get_partial_message(int(board["id"])).delete()
        board = await rewards(bot, fake)
        assert [a["filename"] for a in board["attachments"]] == ["rewards.png", "goal.png"]
        assert (await fake.click(BEN, board, "All rewards")).ephemeral

    run(scenario)


def test_rewards_and_chores_change_without_a_command(run):
    async def scenario(bot, fake):
        await household(fake)
        conn, today = bot.conn, bot.today()

        async def pick(uid, message, button, name):
            asked = (await fake.click(uid, message, button)).messages[-1]
            await fake.click(uid, asked, 3, values=[next(o["value"] for o in fake.button(asked, 3)["options"] if o["label"] == name)])
            return asked

        store.add_reward(conn, "Nap", 20, "An hour")
        board = await rewards(bot, fake)
        card = await pick(BEN, board, "Change or remove", "Nap")
        form = await fake.click(BEN, card, "Change")
        assert [row["components"][0].get("value") for row in form.callback["data"]["components"]] == ["Nap", "20", "An hour"]
        form = await fake.click(BEN, (await fake.submit(BEN, form, "Nap", "free", "")).messages[-1], "Try again")
        store.edit_reward(conn, store.rewards(conn)[0]["id"], note="Two hours")  # meanwhile, by Ann
        assert (await fake.submit(BEN, form, "Long nap", "30", "An hour")).ephemeral
        row, = store.rewards(conn)
        assert (row["name"], row["cost"], row["note"]) == ("Long nap", 30, "Two hours") and "now costs 30" in fake.in_channel("home")[-1]["content"]
        same = await fake.click(BEN, card, "Change")
        assert "Nothing was changed" in (await fake.submit(BEN, same, "Long nap", "30", "Two hours")).text
        await fake.click(BEN, card, "Remove")
        await fake.click(BEN, card, "Keep it")
        stale = copy.deepcopy(card)
        await fake.click(BEN, card, "Remove")
        await fake.click(BEN, card, "Yes")
        assert not store.rewards(conn) and card["components"] == [] and "Removed **Long nap**" in fake.in_channel("home")[-1]["content"]
        assert "isn't there any more" in (await fake.click(ANN, stale, "Change")).text
        assert "no reward to change" in (await fake.click(ANN, board, "Change or remove")).text

        chores.add(conn, "Dishes", 10, "weekly:mon,thu", today)
        chores.add(conn, "Trash", 5, "daily", today, "person", BEN)
        menu = (await fake.click(ANN, await redraw(bot, fake), "More")).messages[-1]
        listed = (await fake.click(ANN, menu, "All chores")).messages[-1]
        form = await fake.click(ANN, await pick(ANN, listed, "Change a chore", "Trash"), "Change")
        filled = [row["components"][0].get("value") for row in form.callback["data"]["components"]]
        assert filled == ["Trash", "every day", "5", "Ben"]
        chores.edit(conn, next(c["id"] for c in chores.every(conn) if c["name"] == "Trash"), today, name="Bins")  # meanwhile, by Ben
        await fake.submit(ANN, form, "Trash", "every day", "8", "take turns")
        row = next(c for c in chores.every(conn) if c["name"] == "Bins")  # his new name stays
        assert (row["points"], row["assign"], row["rule"]) == (8, "rotate", "daily")
        assert "Ann updated **Bins**: 8 pts" in fake.in_channel("home")[-1]["content"]
        card = await pick(ANN, listed, "Change a chore", "Dishes")
        await fake.click(ANN, card, "Remove")
        await fake.click(ANN, card, "Yes")
        assert [c["name"] for c in chores.every(conn)] == ["Bins"]

    run(scenario)


def test_waiting_rewards_are_settled_in_the_rewards_room(run):
    async def scenario(bot, fake):
        await household(fake)
        points.earn(bot.conn, ANN, 50, "chore", "seed", "", bot.now())
        store.buy(bot.conn, store.add_reward(bot.conn, "Nap", 20), ANN, bot.now())
        board = await rewards(bot, fake)
        assert "Tap **⏳ Waiting**" in shown(board)
        before = copy.deepcopy(board)
        assert labels((await fake.click(ANN, board, "Waiting")).messages[-1]) == ["Cancel: Nap"]
        await fake.click(BEN, (await fake.click(BEN, board, "Waiting")).messages[-1], "✅ Nap")
        assert "Waiting" not in labels(await rewards(bot, fake)) and any("made this happen: **Nap**" in m["content"] for m in fake.in_channel("home"))
        assert "Nothing is waiting" in (await fake.click(BEN, before, "Waiting")).text

    run(scenario)


# ---- no room is empty, and each says what to do there
def test_the_grocery_and_photo_rooms_explain_themselves(run):
    async def scenario(bot, fake):
        await household(fake)
        for _ in range(2):
            await bot.get_cog("Groceries").refresh()
            await bot.get_cog("Photos").refresh()
        listed, = fake.in_channel("groceries")
        assert listed["pinned"] and "Tap **➕ Add**" in shown(listed) and labels(listed) == ["Add", "Recipes"]
        assert (await fake.command(BEN, "grocery add", channel=int(listed["channel_id"]), items="milk")).ephemeral
        assert fake.in_channel("groceries")[0] is listed and "milk" in labels(listed)

        del fake.messages[int(listed["id"])]
        await bot.get_cog("Groceries").refresh()
        assert "milk" in labels(fake.in_channel("groceries")[0])  # it comes back

        kept = fake.in_channel("groceries")[0]
        kept["flags"], kept["components"] = 0, []  # the list from before it looked like the other rooms
        db.set_setting(bot.conn, "groceries:format", "")
        bot.get_cog("Groceries").shown = None
        await bot.get_cog("Groceries").refresh()
        fresh, = fake.in_channel("groceries")
        assert fresh is not kept and fresh["pinned"] and "milk" in labels(fresh)

        intro, = fake.in_channel("photos")
        assert intro["pinned"] and "Add a photo" in shown(intro)
        assert "No photos yet" in (await fake.click(BEN, intro, "Show an old one")).text
        form = await fake.click(BEN, intro, "Add a photo")
        assert (await fake.submit(BEN, form, "a.png", "us", True)).ephemeral
        saved = fake.in_channel("photos")[-1]
        assert "us" in saved["content"] and saved["attachments"] and labels(saved) == ["Add a photo"]
        assert bot.conn.execute("SELECT caption, wilson FROM photos").fetchone()[:] == ("us", 1)
        await fake.submit(ANN, await fake.click(ANN, saved, "Add a photo"), "b.png", "", False)
        assert bot.conn.execute("SELECT COUNT(*), SUM(wilson) FROM photos").fetchone()[:] == (2, 1)
        assert "us" in (await fake.command(ANN, "photo wilson")).text

    run(scenario)


def test_projects_open_from_the_more_menu(run):
    async def scenario(bot, fake):
        await household(fake)
        menu = (await fake.click(ANN, await redraw(bot, fake), "More")).messages[-1]
        assert "No projects yet" in (await fake.click(ANN, menu, "Projects")).text
        for name in ("Garden", "Attic"):
            projects.add_task(bot.conn, projects.create(bot.conn, name, "", bot.now()), f"Sort the {name}", 10)
            shown_ = await fake.click(ANN, menu, "Projects")
            assert shown_.ephemeral
        listed = shown_.messages[-1]
        await fake.click(ANN, listed, 3, values=[fake.button(listed, 3)["options"][1]["value"]])
        await fake.click(ANN, listed, "Sort the Attic")
        assert "finished **Sort the Attic**" in fake.in_channel("home")[-1]["content"]
        assert len(fake.in_channel("dashboard")) == 1 or all(m["flags"] & 64 for m in fake.in_channel("dashboard")[1:])

    run(scenario)


# ---- pictures for the moments that deserve one
def test_every_picture_for_a_moment_is_there():
    names = [path for path, _ in ui.ART.values()] + [f"badges/{code}.png" for code in achievements.ACHIEVEMENTS]
    assert [name for name in names if not (ui.ASSETS / name).is_file()] == []


def test_special_moments_come_with_a_picture(run):
    async def scenario(bot, fake):
        await household(fake)

        def pictures(message):
            return [a["filename"] for a in message["attachments"]]

        def home(words):
            return next(m for m in reversed(fake.in_channel("home")) if words in m["content"])

        for name, day in (("Dishes", 0), ("Trash", 0), ("Windows", 5)):
            chores.add(bot.conn, name, 50, "once", bot.today() + timedelta(days=day))

        async def do(name):
            done = await fake.command(ANN, "chore done", chore=(await fake.suggest(ANN, "chore done", "chore", name))[0]["value"])
            assert f"did **{name}**" in home(f"did **{name}**")["content"]
            return done.messages[-1]

        assert pictures(await do("Dishes")) == []
        assert pictures(home("First chore")) == ["first_chore.png"]
        last = await do("Trash")
        assert pictures(last) == ["allclear.png"] and "last one for today" in last["content"]
        assert pictures(home("reached level 2")) == ["celebrate.gif"] and "last one for today" in home("Ann did **Trash**")["content"]
        await fake.click(ANN, last, "We did it together")
        assert pictures(last) == ["allclear.png"] and "last one for today" in last["content"]
        assert "last one for today" in home("Ann & Ben did **Trash**")["content"]
        await fake.click(ANN, last, "Undo")
        assert pictures(last) == [] and "undid" in last["content"]
        assert not any("last one for today" in m["content"] for m in fake.in_channel("home"))
        await do("Trash")
        assert pictures(await do("Windows")) == []  # it wasn't due, so the day was done already

        assert pictures((await fake.command(ANN, "wilson pet")).messages[-1]) == ["pet.gif"]
        assert pictures((await fake.command(ANN, "wilson treat")).messages[-1]) == ["zoomies.gif"]
        assert "gave Wilson a treat" in fake.in_channel("home")[-1]["content"]
        panel = (await fake.click(ANN, await redraw(bot, fake), "Wilson")).messages[-1]
        await fake.click(ANN, panel, "Pet")
        assert pictures(panel) == ["pet.gif"] and panel["embeds"][0]["image"]["url"] == "attachment://pet.gif"

        store.create_goal(bot.conn, "Weekend", 20, bot.now())
        assert pictures((await fake.command(ANN, "store goal_add", amount=10)).messages[-1]) == []
        assert pictures((await fake.command(ANN, "store goal_add", amount=10)).messages[-1]) == ["goal.png"]
        assert pictures(home("Goal reached")) == ["goal.png"]

    run(scenario)


# ---- the calendar room

async def calendar(bot, fake):
    """The calendar after a refresh. Unpacking fails if anything else is left in its room."""
    await bot.get_cog("Calendar").refresh()
    message, = fake.in_channel("calendar")
    return message


def lose_room(bot, fake, name, *, forget):
    """Take a room away. With forget=True, as if this house was set up before the bot knew about it."""
    cid = int(db.get_setting(bot.conn, f"channel:{name}"))
    bot.get_guild(GUILD)._channels.pop(cid)
    del fake.channels[cid]
    for message in fake.in_channel(name):
        del fake.messages[int(message["id"])]
    if forget:
        bot.conn.execute("DELETE FROM settings WHERE key=?", (f"channel:{name}",))


def rooms(fake):
    """Names from top to bottom, without the category."""
    return [c["name"].partition("・")[2] for c in sorted(fake.channels.values(), key=lambda c: (c["position"], int(c["id"]))) if c["type"] == 0]


@pytest.mark.parametrize("new", ["guide", "calendar", "bills", "rewards", "fitness"])
def test_a_house_from_before_a_room_gets_it_once(run, new):
    async def scenario(bot, fake):
        home, make = bot.get_cog("Household"), bot.http.request
        await home.on_ready()
        assert not fake.channels  # nothing is made before /setup
        await household(fake)
        every = rooms(fake)
        lose_room(bot, fake, new, forget=True)
        assert len(rooms(fake)) == 8 and (new != "calendar" or "Add something in #calendar" in shown(await redraw(bot, fake)))
        overwrites = copy.deepcopy([c["permission_overwrites"] for c in fake.channels.values()])

        async def refuse(route, **kwargs):
            if route.method == "POST":
                raise fake.error(discord.Forbidden, 403)
            return await make(route, **kwargs)

        bot.http.request = refuse
        await home.on_ready()  # only logged
        bot.http.request = make
        assert len(rooms(fake)) == 8 and bot.where(new) == f"#{new}"

        await asyncio.gather(home.on_ready(), fake.command(ANN, "setup"), home.on_ready())
        await home.on_ready()
        assert rooms(fake) == every == ["start-here", "today", "calendar", "bills", "rewards", "workouts-and-food", "chat", "groceries", "photos"]
        room = fake.channels[int(db.get_setting(bot.conn, f"channel:{new}"))]
        assert room["topic"] == household_cog.LOOKS[new][1]
        access = {int(o["id"]): int(o["allow"]) for o in room["permission_overwrites"]}
        assert access[APP] & 2048 and not access[ANN] & 2048 and access[ANN] & access[BEN] & 1024
        assert [c["permission_overwrites"] for c in fake.channels.values() if c is not room] == overwrites
        first = await calendar(bot, fake)
        assert first["pinned"] and first["attachments"] and first["flags"] & 4096 and (await calendar(bot, fake)) is first

        for name in ("calendar", "photos"):
            lose_room(bot, fake, name, forget=False)
        await home.on_ready()
        assert len(rooms(fake)) == 7  # someone deleted these
        bot.conn.execute("DELETE FROM settings WHERE key='calendar:message'")  # and started over
        await fake.command(ANN, "setup")
        assert rooms(fake) == every
        again = await calendar(bot, fake)
        assert again["id"] != first["id"] and again["nonce"] != first["nonce"]  # Discord would look for the old room's message

    run(scenario)


def test_an_older_house_gets_new_rooms_and_clearer_names_together(run):
    async def scenario(bot, fake):
        await household(fake)
        every, old = rooms(fake), household_cog.OLD_LOOKS
        for name in ("guide", "rewards"):
            lose_room(bot, fake, name, forget=True)
        for name, (title, topic) in old.items():
            await bot.home_channel(name).edit(name=title, topic=topic)
            bot.home_channel(name).name, bot.home_channel(name).topic = title, topic  # as the gateway would tell it
        chat = bot.home_channel("home")
        await chat.edit(name="our-place")
        chat.name = "our-place"
        await bot.get_cog("Household").on_ready()
        looks = {c["name"]: c["topic"] for c in fake.channels.values()}
        assert looks["✅・today"] == household_cog.LOOKS["dashboard"][1] and "📸・photos" in looks
        room = next(c for c in fake.channels.values() if c["name"].endswith("groceries"))
        assert room["topic"] == household_cog.LOOKS["groceries"][1]
        assert not any(int(o["allow"]) & 2048 for o in room["permission_overwrites"] if int(o["id"]) in (ANN, BEN))
        assert looks["our-place"] == household_cog.LOOKS["home"][1]  # a name someone chose stays
        found = sorted((c for c in fake.channels.values() if c["type"] == 0), key=lambda c: c["position"])
        assert [c["name"].partition("・")[2] or "chat" for c in found] == every

    run(scenario)


def test_a_room_made_just_before_a_crash_is_not_made_again(run):
    async def scenario(bot, fake):
        await household(fake)
        bot.conn.execute("DELETE FROM settings WHERE key='channel:calendar'")
        await bot.get_cog("Household").on_ready()
        assert len(rooms(fake)) == 9 and bot.home_channel("calendar")

    run(scenario)


def test_the_calendar_shows_whats_coming_up(run):
    async def scenario(bot, fake):
        await household(fake)
        conn, today = bot.conn, bot.today()
        board = await calendar(bot, fake)
        assert "Nothing planned yet" in shown(board) and "Add event" in shown(board)
        assert labels(board) == ["Add event", "Change or remove", "Look ahead", "Add to my phone"]
        nothing = await fake.click(ANN, board, "Change or remove")
        assert nothing.ephemeral and "nothing on the calendar" in nothing.text
        for label in labels(board):
            assert "private household bot" in (await fake.click(STRANGER, board, label)).text

        def add(title, days, **kwargs):
            return events.add(conn, title, today + timedelta(days=days), today, **kwargs)

        add("Dinner with _Sam_", 0, at="7pm", location="Main St")
        add("Yoga", 1, at="6pm", rule="daily")
        add("Book club", 2, rule="weekly:fri")
        add("Dentist", 9, at="9am")
        add("Japan", 200, countdown=True)
        add("Too far off", 61)
        bills.add(conn, "Rent", 120000, "monthly", today + timedelta(days=5))
        bills.add(conn, "Late", 5000, "monthly:12", today - timedelta(days=1))
        away.add(conn, BEN, today + timedelta(days=3), today + timedelta(days=4), today)
        assert shown(await calendar(bot, fake)).splitlines() == [
            "**This week**",
            "**Today** 7:00 PM Dinner with \\_Sam\\_ · Main St",
            "**Tomorrow** 6:00 PM Yoga · every day",
            "**Fri Jan 15** Book club · every week",
            "**Sat Jan 16** 🧳 Ben away until Sun Jan 17",
            "**Mon Jan 18** 🧾 Rent",
            "**Later**",
            "**Fri Jan 22** 9:00 AM Dentist",
            "**Fri Feb 12** 🧾 Late",
            "**Sun Aug 1** ⏳ Japan · 200 days to go"]

    run(scenario)


def test_the_calendar_says_how_google_is_doing(run):
    async def scenario(bot, fake):
        await household(fake)
        assert "Google" not in shown(await calendar(bot, fake))
        db.set_setting(bot.conn, "google:note", "🔄 In step")
        assert shown(await calendar(bot, fake)).endswith("\n-# 🔄 In step")
        events.add(bot.conn, "Class", bot.today(), bot.today(), at="6pm")
        bot.conn.execute("UPDATE events SET rule='rrule:FREQ=WEEKLY;INTERVAL=3;BYDAY=MO,TU,WE,TH,FR,SA,SU;UNTIL=20270801', minutes=3000")
        board = shown(await calendar(bot, fake))
        assert "**Today** 6:00 PM Class until Fri Jan 15 · every 3 weeks on Mon" in board and board.endswith("In step")
        form = await fake.click(ANN, await card(bot, fake, ANN, "Class"), "Change")  # what it says about repeating fits its box
        assert filled(form)[4].endswith("…")
        moved = await fake.submit(ANN, form, "Class", "1/20/2027", *filled(form)[2:])
        assert "Move it in Google Calendar" in moved.text

    run(scenario)


def test_two_hundred_events_still_fit_in_one_message(run):
    async def scenario(bot, fake):
        await household(fake)
        first = await calendar(bot, fake)
        for number in range(200):  # every character is escaped, so text doubles
            events.add(bot.conn, "_" * 100, bot.today() + timedelta(days=number % 50), bot.today(), at="7pm", location="_" * 100, countdown=True)
        board = await calendar(bot, fake)  # the fake enforces 40 components and 4000 characters
        assert board["id"] == first["id"] and shown(board).count("more") == 2
        pick = (await fake.click(ANN, board, "Change or remove")).messages[-1]
        assert "/event change" in pick["content"] and len(fake.button(pick, SELECT)["options"]) == 25
        await fake.click(ANN, board, "Look ahead")
        assert len(await fake.suggest(ANN, "event change", "event")) == 25
        assert "More in" in shown(await redraw(bot, fake))

    run(scenario)


def test_the_calendar_is_only_drawn_again_when_it_would_look_different(run):
    async def scenario(bot, fake):
        await household(fake)
        drawn, render, send, edits = [], bot.render, bot.http.request, []

        async def rendered(*args, **kwargs):
            drawn.append(1)
            return await render(*args, **kwargs)

        async def sent(route, **kwargs):
            if route.method == "PATCH":
                edits.append(1)
                if len(edits) == 2:
                    raise fake.error(discord.HTTPException, 500)
            return await send(route, **kwargs)

        bot.render, bot.http.request = rendered, sent
        first = await calendar(bot, fake)
        chores.add(bot.conn, "Dishes", 10, "daily", bot.today())
        assert await calendar(bot, fake) is first and (len(drawn), len(edits)) == (1, 0)
        events.add(bot.conn, "Dentist", bot.today() + timedelta(days=1), bot.today())
        assert "**Tomorrow** Dentist" in shown(await calendar(bot, fake)) and (len(drawn), len(edits)) == (2, 1)

        fake.clock[0] += timedelta(hours=9)  # past the 3 AM rollover, and Discord is having a moment
        with pytest.raises(discord.HTTPException):
            await calendar(bot, fake)
        assert "**Today** Dentist" in shown(await calendar(bot, fake)) and len(edits) == 3
        del fake.messages[int(first["id"])]  # deleted by hand
        again = await calendar(bot, fake)
        assert again["pinned"] and again["attachments"] and "Dentist" in shown(again)
        bot.get_cog("Calendar").drawn = None  # a restart
        assert await calendar(bot, fake) is again

    run(scenario)


def copies(fake):
    """What Discord's own events list shows."""
    return [(e["name"], datetime.fromisoformat(e["scheduled_start_time"]).astimezone(TZ).strftime("%a %d %H:%M"),
             e["entity_metadata"]["location"]) for e in fake.events.values()]


def filled(form):
    return [row["components"][0].get("value", "") for row in form.callback["data"]["components"]]


async def card(bot, fake, uid, title):
    """The private card for an event, by way of the room's button and the picker."""
    pick = (await fake.click(uid, await calendar(bot, fake), "Change or remove")).messages[-1]
    value = next(o["value"] for o in fake.button(pick, SELECT)["options"] if o["label"] == title)
    reply = await fake.click(uid, pick, SELECT, values=[value])
    assert pick["flags"] & 64
    return reply.messages[-1]


def test_events_are_added_changed_and_removed_by_tapping(run):
    async def scenario(bot, fake):
        await household(fake)
        remind, home = bot.get_cog("Events").remind, lambda: fake.in_channel("home")[-1]["content"]
        form = await fake.click(ANN, await calendar(bot, fake), "Add event")
        assert (await fake.submit(ANN, form, "Dentist", "today", "7pm", "Main St", "")).ephemeral
        assert "Added: Wed Jan 13, 7:00 PM Dentist · Main St" in home() and copies(fake) == [("Dentist", "Wed 13 19:00", "Main St")]
        await remind()
        assert "Coming up: 7:00 PM Dentist" in home()

        # a new name isn't worth a second reminder
        seen = await card(bot, fake, BEN, "Dentist")
        assert "**Today** 7:00 PM Dentist · Main St" in seen["content"]
        form = await fake.click(BEN, seen, "Change")
        assert filled(form) == ["Dentist", "1/13/2027", "7:00 PM", "Main St", "once"]
        assert (await fake.submit(BEN, form, "Dentist (Ann)", *filled(form)[1:])).ephemeral
        assert home().endswith("✏️ Changed Dentist\nNow called Dentist (Ann)") and copies(fake) == [("Dentist (Ann)", "Wed 13 19:00", "Main St")]
        posts = len(fake.in_channel("home"))
        await remind()
        same = await fake.submit(BEN, await fake.click(BEN, seen, "Change"), *filled(await fake.click(BEN, seen, "Change")))
        assert same.ephemeral and "how it is already" in same.text and len(fake.in_channel("home")) == posts

        # another time is
        form = await fake.click(BEN, seen, "Change")
        bad = await fake.submit(BEN, form, "Dentist", "1/13/2027", "half past", "", "once")
        form = await fake.click(BEN, bad.messages[-1], "Try again")
        await fake.submit(BEN, form, "Dentist", "1/13/2027", "6:45pm", "", "once")
        assert home().splitlines()[-3:] == ["Now called Dentist", "Wed Jan 13, 7:00 PM → Wed Jan 13, 6:45 PM", "Where: no place set"]
        assert copies(fake) == [("Dentist", "Wed 13 18:45", "Home")]
        await remind()
        assert "Coming up: 6:45 PM Dentist" in home()
        await remind()

        form = await fake.click(BEN, seen, "Change")  # Ben has it open three times over when Ann removes it
        about_to = (await fake.click(BEN, await card(bot, fake, BEN, "Dentist"), "Remove")).messages[-1]
        asked = (await fake.click(ANN, await card(bot, fake, ANN, "Dentist"), "Remove")).messages[-1]
        assert "Remove **Dentist**?" in asked["content"] and "repeats" not in asked["content"]
        kept = (await fake.click(ANN, asked, "Keep it")).messages[-1]
        asked = (await fake.click(ANN, kept, "Remove")).messages[-1]
        twice = copy.deepcopy(asked)
        assert not (await fake.click(ANN, asked, "Yes, remove")).messages[-1]["components"]
        assert home().endswith("🗑️ Removed Dentist.") and not fake.events
        posts = len(fake.in_channel("home"))
        for uid, stale, label in ((ANN, twice, "Yes, remove"), (BEN, about_to, "Yes, remove"), (BEN, about_to, "Keep it"),
                                  (BEN, seen, "Change"), (BEN, seen, "Remove")):
            answer = await fake.click(uid, stale, label)
            assert answer.ephemeral and "already removed" in answer.text, label
        answer = await fake.submit(BEN, form, "Dentist", "1/14/2027", "", "", "")
        assert answer.ephemeral and "already removed" in answer.text
        assert len(fake.in_channel("home")) == posts and "Nothing planned yet" in shown(await calendar(bot, fake))
        pings = [m["content"] for m in fake.in_channel("home") if "<@" in m["content"]]
        assert len(pings) == 2 and all("Coming up" in text for text in pings)  # only the reminders

    run(scenario)


def test_the_two_of_you_hear_of_a_change_before_discord_is_done_copying_it(run):
    async def scenario(bot, fake):
        await household(fake)
        await fake.command(ANN, "event add", title="Dentist", day="friday", time="3pm")
        form = await fake.command(ANN, "event change", event="1")
        answer, request = asyncio.Event(), bot.http.request

        async def slow(route, **kwargs):
            if "scheduled-events" in route.path:
                await answer.wait()
            return await request(route, **kwargs)

        bot.http.request = slow
        told, heard = [], lambda: [m["content"] for m in fake.in_channel("home")]
        for step in (fake.submit(ANN, form, "Dentist", "friday", "4pm", "", ""),
                     fake.command(BEN, "event add", title="Vet", day="friday", time="5pm"),
                     fake.command(BEN, "event remove", event="1")):
            told.append(asyncio.create_task(step))
            before = heard()
            async with asyncio.timeout(5):
                while heard() == before:
                    await asyncio.sleep(0.01)
        board = shown(await calendar(bot, fake))
        assert "Vet" in board and "Dentist" not in board
        answer.set()
        await asyncio.gather(*told)
        assert copies(fake) == [("Vet", "Fri 15 17:00", "Home")]

    run(scenario)


def test_joining_from_a_board_room_leaves_nothing_there(run):
    async def scenario(bot, fake):
        await fake.command(ANN, "setup")
        for name, press in (("calendar", {}), ("dashboard", {"values": [str(BEN)]})):
            setup = await fake.command(ANN, "setup", channel=int(db.get_setting(bot.conn, f"channel:{name}")))
            await fake.click(ANN, setup.messages[-1], 5 if press else "Join the house", **press)  # 5 is a people picker
            hello = fake.in_channel("home")[-1]
            assert "Welcome home" in hello["content"] and hello["attachments"][0]["filename"] == "wag.gif"
            assert not [m for m in fake.in_channel(name) if "Welcome home" in m.get("content", "") and not m["flags"] & 64]
        assert len(db.members(bot.conn)) == 2

    run(scenario)


def test_a_series_is_changed_from_the_day_people_see(run):
    async def scenario(bot, fake):
        await household(fake)
        conn = bot.conn
        yoga = events.add(conn, "Yoga", datetime(2026, 10, 2).date(), bot.today(), at="6pm", rule="weekly:fri", countdown=True)
        await bot.get_cog("Events").mirror(yoga)
        club = events.add(conn, "Club", bot.today(), bot.today(), rule="weekly:mon,thu")
        form = await fake.command(ANN, "event change", event=(await fake.suggest(ANN, "event change", "event", "yoga"))[0]["value"])
        assert filled(form) == ["Yoga", "1/15/2027", "6:00 PM", "", "every week"] and "every one" in form.callback["data"]["title"]
        # Ben changes something else while Ann has the form open
        await fake.submit(BEN, await fake.command(BEN, "event change", event=str(yoga)), "Yoga", "1/15/2027", "6:00 PM", "Hall", "every week")
        assert events.get(conn, yoga)["date"] == "2026-10-02"  # the series still started when it did
        await fake.submit(ANN, form, "Yoga", "1/16/2027", "6:00 PM", "", "every week")
        row = events.get(conn, yoga)
        assert (row["date"], row["rule"], row["location"], row["countdown"]) == ("2027-01-16", "weekly:sat", "Hall", 1)
        assert copies(fake) == [("Yoga", "Sat 16 18:00", "Hall")]
        assert fake.in_channel("home")[-1]["content"].splitlines()[-2:] == ["Fri Jan 15, 6:00 PM → Sat Jan 16, 6:00 PM", "Repeats: every week"]
        fake.clock[0] += timedelta(days=5)
        await bot.get_cog("Events").remirror(bot.today())
        assert ("Yoga", "Sat 23 18:00", "Hall") in copies(fake)

        form = await fake.command(ANN, "event change", event=str(club))
        assert filled(form)[4] == "every Mon, Thu"
        await fake.submit(ANN, form, "Club night", *filled(form)[1:])
        assert events.get(conn, club)["rule"] == "weekly:mon,thu"
        asked = (await fake.click(ANN, await card(bot, fake, ANN, "Club night"), "Remove")).messages[-1]
        assert "all of them go" in asked["content"]

    run(scenario)


def test_discord_saying_no_never_gets_in_the_way_of_our_own_events(run):
    async def scenario(bot, fake):
        await household(fake)
        cog = bot.get_cog("Events")

        async def change(*values):
            await fake.submit(ANN, await fake.command(ANN, "event change", event="1"), *values)
            return shown(await calendar(bot, fake))

        fake.refuse_events = ("POST",)
        await fake.command(ANN, "event add", title="Dentist", day="friday", time="3pm")
        assert "Dentist" in shown(await calendar(bot, fake)) and not fake.events
        fake.refuse_events = ()
        await cog.remirror(bot.today())  # the night job
        assert copies(fake) == [("Dentist", "Fri 15 15:00", "Home")]

        fake.refuse_events = ("DELETE",)
        assert "**Fri Jan 15** 4:00 PM Dentist" in await change("Dentist", "friday", "4pm", "", "")
        assert ("Dentist", "Fri 15 16:00", "Home") in copies(fake)  # the new one doesn't wait for the old one to go
        fake.refuse_events = ("GET", "POST", "DELETE")
        assert "**Sat Jan 16** 4:00 PM Dentist" in await change("Dentist", "saturday", "4pm", "", "")
        fake.refuse_events = ()
        await cog.remirror(bot.today())
        assert copies(fake) == [("Dentist", "Sat 16 16:00", "Home")]

        fake.events.clear()  # cancelled by hand in Discord
        await cog.remirror(bot.today())
        assert not fake.events and "Dentist" in shown(await calendar(bot, fake))
        assert "5:00 PM Dentist" in await change("Dentist", "saturday", "5pm", "", "")
        assert copies(fake) == [("Dentist", "Sat 16 17:00", "Home")]
        events.edit(bot.conn, 1, bot.today(), title="Vet")  # we stop before Discord hears of it
        await cog.remirror(bot.today())
        assert copies(fake) == [("Vet", "Sat 16 17:00", "Home")]
        fake.refuse_events = ("DELETE",)
        await fake.command(ANN, "event remove", event="1")
        assert "Nothing planned yet" in shown(await calendar(bot, fake))
        fake.refuse_events = ()
        await cog.remirror(bot.today())
        assert not fake.events
        await fake.command(ANN, "event add", title="Lunch", day="friday")
        events.remove(bot.conn, 2)
        await cog.remirror(bot.today())
        assert not fake.events

    run(scenario)


def test_a_change_while_the_copy_is_still_being_made_leaves_one_right_copy(run):
    async def scenario(bot, fake):
        await household(fake)
        adding = asyncio.create_task(fake.command(ANN, "event add", title="Dentist", day="friday", time="3pm"))
        while not events.active(bot.conn):
            await asyncio.sleep(0)
        await fake.submit(BEN, await fake.command(BEN, "event change", event="1"), "Vet", "friday", "3pm", "", "")
        await adding
        assert copies(fake) == [("Vet", "Fri 15 15:00", "Home")]

    run(scenario)


def test_looking_ahead_and_the_phone_file_are_private(run):
    async def scenario(bot, fake):
        await household(fake)
        events.add(bot.conn, "Dentist", bot.today() + timedelta(days=1), bot.today())
        events.add(bot.conn, "Anniversary", bot.today() + timedelta(days=60), bot.today(), location="Lisbon")
        board = await calendar(bot, fake)
        looked = await fake.click(ANN, board, "Look ahead")
        page = looked.messages[-1]
        assert looked.ephemeral and page["attachments"] and page["content"] == "Nothing planned in February yet."
        assert labels(page) == ["◀ January", "March ▶"]
        page = (await fake.click(ANN, page, "March")).messages[-1]
        assert page["content"] == "**Sun Mar 14** Anniversary · Lisbon" and len(page["attachments"]) == 1
        for _ in range(2):
            page = (await fake.click(ANN, page, "◀")).messages[-1]
        assert "**Tomorrow** Dentist" in page["content"] and fake.button(page, "◀")["disabled"] and not fake.button(page, "▶")["disabled"]
        file = await fake.click(BEN, board, "phone")
        assert file.ephemeral and file.messages[-1]["attachments"][0]["filename"] == "homebase.ics"
        # whoever owns the server can type in here, and even then nothing is left behind
        room = int(board["channel_id"])
        await fake.command(ANN, "event add", channel=room, title="Lunch", day="friday")
        await fake.command(ANN, "event agenda", channel=room)
        await fake.command(ANN, "event remove", channel=room, event="1")
        await fake.command(ANN, "away", channel=room, end="friday")
        assert await calendar(bot, fake) is board and "Removed Dentist" in fake.in_channel("home")[-1]["content"]

    run(scenario)


# ---- the workouts and food room
async def gym(bot, fake):
    """The room after a refresh. Unpacking fails if anything else is left in it."""
    await bot.get_cog("Workouts").refresh()
    message, = fake.in_channel("fitness")
    return message


def words(message) -> str:
    """Everything a private answer says, its content, embeds and buttons."""
    parts = [message["content"] or "", *(e.get(key, "") for e in message["embeds"] for key in ("title", "description")),
             *(e.get("footer", {}).get("text", "") for e in message["embeds"]), *(label or "" for label in labels(message))]
    return "\n".join(parts)


def boxes(opened) -> list:
    """What is filled in on a form."""
    rows = opened.callback["data"]["components"]
    return [(row["component"] if row["type"] == 18 else row["components"][0]).get("value") for row in rows]


def values(message) -> list[str]:
    return [o["value"] for i in nested(message["components"]) if i["type"] == SELECT for o in i["options"]]


async def with_plan(bot, fake, body="Push\nPush-up 3x8-12\nPlank 3x30s\n\nLegs\nGoblet squat 3x8-12", weekdays=(2, 4), uid=ANN):
    await household(fake)
    plans.save(bot.conn, uid, "Mine", body, weekdays)
    return await gym(bot, fake)


def test_a_workout_plan_is_picked_and_followed_by_tapping(run):
    async def scenario(bot, fake):
        await household(fake)
        room = await gym(bot, fake)
        assert room["pinned"] and [a["filename"] for a in room["attachments"]] == ["fitness.png"]
        assert labels(room) == ["Workout", "Food", "My plan", "Progress", "What I share"] and "Tap **📝 My plan**" in shown(room)
        for label in labels(room):
            assert "private household bot" in (await fake.click(STRANGER, room, label)).text
        assert (await fake.click(ANN, room, "Workout")).callback["data"]["title"] == "Log a workout"  # as before, without a plan

        picking = await fake.click(ANN, room, "My plan")
        picked = picking.messages[-1]
        assert picking.ephemeral and values(picked) == [*plans.STARTERS] and labels(picked)[0] == "Write or paste my own"
        await fake.click(ANN, picked, 3, values=["dumbbells"])
        assert "Goblet squat 3x8-12" in words(picked) and "not medical advice" in words(picked) and plans.get(bot.conn, ANN) is None
        assert [o["value"] for o in fake.button(picked, 3)["options"] if o["default"]] == ["0", "2", "4"]
        await fake.click(ANN, picked, 3, values=["2", "1"])
        await fake.click(ANN, picked, "Start this plan")
        assert plans.get(bot.conn, ANN).weekdays == (1, 2) and "Tue, Wed" in words(picked) and "Full body B" in words(picked)
        room, board = await gym(bot, fake), await redraw(bot, fake)
        assert "**Ann** · 0 of 3 workout days this week\n💪 Today: Full body A\n\n**Ben** · 0 of 3 workout days this week" in shown(room)
        assert "Ann: 0 of 3 workout days this week · today: Full body A" in shown(board)

        opened = await fake.click(ANN, board, "Workout")
        card = opened.messages[-1]
        assert opened.ephemeral and "**Goblet squat** 3x8-12\n" in words(card) and "last time" not in words(card).split("About")[0]
        assert labels(card) == ["Did it", "Change the numbers", "Another day", "Something else"]
        stale = copy.deepcopy(card)
        posts = len(fake.in_channel("home"))
        await fake.click(ANN, card, "Did it")
        post, badge = fake.in_channel("home")[posts:][0], fake.in_channel("home")[posts + 1:]
        assert post["content"].startswith("💪 Ann: Full body A, 35 min. +10 points") and post["flags"] & 4096 and labels(post) == ["Thanks"] and not badge
        assert "Full body A, 35 min" in card["content"] and not card["components"] and not card["embeds"]
        twice = await fake.click(ANN, stale, "Did it")
        assert twice.ephemeral and "logged already" in twice.text and points.balance(bot.conn, ANN) == 10
        assert "✅ Full body A is done for today" in shown(await gym(bot, fake)) and "today:" not in shown(await redraw(bot, fake))

        card = (await fake.click(ANN, room, "Workout")).messages[-1]
        assert "You did one today" in words(card) and "Full body B" in words(card) and "on Tuesday" in words(card)
        await fake.click(ANN, card, "Another day")
        await fake.click(ANN, card, 3, values=["0"])
        assert "last time 8, 8, 8" in words(card) and "You did one today" not in words(card)
        form = await fake.click(ANN, card, "Change the numbers")
        assert boxes(form)[:2] == ["35", "Goblet squat: 8, 8, 8\nDumbbell floor press: 8, 8, 8\nDumbbell row: 8, 8, 8\n"
                                         "Dumbbell Romanian deadlift: 8, 8, 8\nPlank: 20s, 20s, 20s"]
        bad = await fake.submit(ANN, form, "40", "Goblet squat: heavy", "felt good")
        assert bad.ephemeral and 'read "Goblet squat: heavy"' in bad.text
        form = await fake.click(ANN, bad.messages[-1], "Try again")
        assert boxes(form) == ["40", "Goblet squat: heavy", "felt good"]
        fake.clock[0] += timedelta(minutes=1)
        await fake.submit(ANN, form, "40", "Goblet squat: 25 lb x 12, 12, 12\nPlank: 45s", "felt good")
        assert "⭐ New best: Plank, 45s" in bad.messages[-1]["content"]
        card = (await fake.click(ANN, room, "Workout")).messages[-1]
        await fake.click(ANN, card, "Another day")
        await fake.click(ANN, card, 3, values=["0"])
        assert "last time 25 lb x 12, 12, 12" in words(card) and "Maybe 30 lb?" in words(card)
        fake.clock[0] += timedelta(days=1)  # a rest day
        card = (await fake.click(ANN, room, "Workout")).messages[-1]
        assert "Today is a rest day. This one is next, on Tuesday" in words(card)
        assert "😌 Rest day, next: Full body B on Tuesday" in shown(await gym(bot, fake))
        other = await fake.submit(ANN, await fake.click(ANN, card, "Something else"), "Swim", "20", "")
        assert "Ann: Swim, 20 min" in other.text and "Swim" in fake.in_channel("home")[-1]["content"]
        await fake.click(ANN, card, "Did it")  # and the plan is still where it was
        assert "Full body B" in card["content"]
        asked = await fake.click(ANN, board, "Undo")
        assert "Your latest: **Full body B" in asked.text
        await fake.click(ANN, asked.messages[-1], "Yes")
        assert plans.today(bot.conn, ANN, bot.today()).day.name == "Full body B"
        told = "\n".join(m["content"] + str(m["embeds"]) for m in fake.in_channel("home"))
        assert not any(word in told for word in ("squat", "Plank", "lb", "best", "felt"))

    run(scenario)


def test_a_plan_is_written_changed_swapped_and_removed(run):
    async def scenario(bot, fake):
        await household(fake)
        room = await gym(bot, fake)
        mine = (await fake.click(BEN, room, "My plan")).messages[-1]
        assert plans.parse(words(mine).split("```")[1])  # the example is a plan
        form = await fake.click(BEN, mine, "paste my own")
        typed = "Push\nPush-up 3x8-12\nBench 60"
        bad = await fake.submit(BEN, form, "Ben's", typed)
        assert 'read "Bench 60"' in bad.text and plans.get(bot.conn, BEN) is None
        form = await fake.click(BEN, bad.messages[-1], "Try again")
        assert boxes(form) == ["Ben's", typed]
        await fake.submit(BEN, form, "Ben's", typed + "s\n\nWalk\nWalk 20min")
        saved = bad.messages[-1]
        assert "Which days suit you?" in words(saved) and "not medical advice" in words(saved)
        assert plans.get(bot.conn, BEN).body == "Push\nPush-up 3x8-12\nBench 1x60s\n\nWalk\nWalk 20 min"
        await fake.click(BEN, saved, 3, values=["6"])
        await fake.click(BEN, saved, "Use these days")
        assert plans.get(bot.conn, BEN).weekdays == (6,) and "What I share" in words(saved)

        mine = (await fake.click(BEN, room, "My plan")).messages[-1]
        assert labels(mine) == ["Change", "Days", "Pick another", "Remove"] and "Bench 1x60s" in words(mine) and "advice" not in words(mine)
        await fake.click(BEN, (await fake.click(BEN, room, "Workout")).messages[-1], "Did it")
        form = await fake.click(BEN, mine, "Change")
        assert boxes(form) == ["Ben's", plans.get(bot.conn, BEN).body]
        await fake.submit(BEN, form, "Ben's", "Push\nPush-up 3x8-12\n\nHike\nWalk 60 min")
        assert "Hike" in words(mine) and plans.today(bot.conn, BEN, bot.today()).day.name == "Hike"
        await fake.click(BEN, mine, "Days")
        await fake.click(BEN, mine, "Use these days")  # the ones it had
        assert plans.get(bot.conn, BEN).weekdays == (6,)
        await fake.click(BEN, mine, "Remove")
        await fake.click(BEN, mine, "Keep it")
        stale = copy.deepcopy(mine)
        await fake.click(BEN, mine, "Pick another")
        assert "takes the place" in words(mine) and plans.get(bot.conn, BEN).name == "Ben's"
        await fake.click(BEN, mine, 3, values=["walk"])
        await fake.click(BEN, mine, "Start this plan")
        assert plans.get(bot.conn, BEN).name == "Walk and stretch" and plans.today(bot.conn, BEN, bot.today()).index == 0
        await fake.click(BEN, mine, "Remove")
        await fake.click(BEN, mine, "Yes")
        assert plans.get(bot.conn, BEN) is None and not mine["components"]
        for label in ("Change", "Days"):
            gone = await fake.click(BEN, stale, label)
            assert gone.ephemeral and "don't have a plan" in gone.text
        assert [r["user_id"] for r in bot.conn.execute("SELECT user_id FROM workouts")] == [BEN]
        assert not any("plan" in m["content"] for m in fake.in_channel("home")[1:])  # nobody is told

    run(scenario)


def test_a_card_left_open_doesnt_log_a_plan_that_changed(run):
    async def scenario(bot, fake):
        room = await with_plan(bot, fake)
        card = (await fake.click(ANN, room, "Workout")).messages[-1]
        await fake.click(ANN, card, "Another day")
        plans.edit(bot.conn, ANN, "Mine", "Only one\nWalk 20 min")
        await fake.click(ANN, card, 3, values=["1"])
        assert "Only one" in words(card) and "Another day" not in labels(card)
        plans.edit(bot.conn, ANN, "Mine", "Other\nWalk 30 min")
        assert "your plan has changed" in (await fake.click(ANN, card, "Did it")).text
        plans.remove(bot.conn, ANN)
        assert "your plan has changed" in (await fake.click(ANN, card, "Did it")).text
        assert not bot.conn.execute("SELECT 1 FROM workouts").fetchone()

    run(scenario)


def test_progress_is_only_for_the_person_who_asks(run):
    async def scenario(bot, fake):
        room = await with_plan(bot, fake)
        fitness.log(bot.conn, BEN, "Run", 99, "", bot.now())
        drawn = []

        async def render(chart, *args, filename="chart.png"):
            drawn.append((chart.__name__, args))
            return discord.File(io.BytesIO(b"png!"), filename)

        draw, bot.render = bot.render, render
        await fake.click(ANN, (await fake.click(ANN, room, "Workout")).messages[-1], "Did it")
        opened = await fake.click(ANN, room, "Progress")
        page = opened.messages[-1]
        assert opened.ephemeral and page["attachments"] and "Only you see this" in page["content"] and labels(page) == ["Minutes", "Food", "Weight"]
        assert list(drawn[-1][1][0]) == ["Ann"] and sum(drawn[-1][1][0]["Ann"].values()) == 12
        assert values(page) == ["sec:Plank", "reps:Push-up"]
        await fake.click(ANN, page, 3, values=["reps:Push-up"])
        assert drawn[-1] == ("exercise_trend", ("Push-up", "reps", [(bot.today(), 8)]))
        await fake.click(ANN, page, "Food")
        assert drawn[-1][0] == "food_week"
        await fake.click(ANN, page, "Weight")
        form = await fake.click(ANN, page, "Log my weight")
        bad = await fake.submit(ANN, form, "heavy")
        assert "150.5" in bad.text and bad.ephemeral
        await fake.submit(ANN, await fake.click(ANN, bad.messages[-1], "Try again"), "150.5")
        assert drawn[-1] == ("weight_trend", ([(bot.today(), 150.5)],))
        await fake.click(ANN, page, "Minutes")
        assert drawn[-1][0] == "workout_minutes"
        bot.render = draw
        for label in ("Food", "Weight"):  # the real charts, empty and not
            await fake.click(BEN, (await fake.click(BEN, room, "Progress")).messages[-1], label)
        for exercise in values(page):
            await fake.click(ANN, page, 3, values=[exercise])

    run(scenario)


def test_food_is_written_down_in_a_tap_and_told_to_nobody(run):
    async def scenario(bot, fake):
        await household(fake)
        room, posts = await gym(bot, fake), len(fake.in_channel("home"))
        asked = await fake.click(ANN, room, "Food")
        panel = asked.messages[-1]
        assert asked.ephemeral and labels(panel) == ["Just me", "Both of us"]
        await fake.click(ANN, panel, "Just me")
        assert "Nothing written down yet" in words(panel) and "Only you see this" in words(panel) and labels(panel) == ["Something new", "Recipes", "Water"]
        form = await fake.click(ANN, panel, "Something new")
        what, when, groups = (row["component"] for row in form.callback["data"]["components"])
        assert [o["value"] for o in when["options"] if o.get("default")] == ["dinner"] and len(groups["options"]) == 5
        await fake.submit(ANN, form, "Oatmeal *hot*", ["breakfast"], ["grain", "fruit"])
        assert "**Breakfast** Oatmeal \\*hot\\*" in words(panel) and "Take back Oatmeal *hot*" in labels(panel)
        await fake.submit(ANN, await fake.click(ANN, panel, "Something new"), "Soup", [], [])  # the clock says when
        assert "**Dinner** Soup" in words(panel)
        await fake.click(ANN, panel, 3, values=[values(panel)[1]])
        assert words(panel).count("Oatmeal") == 3 and "**Dinner** Oatmeal" in words(panel)  # twice on the list, once on the button
        await fake.click(ANN, panel, "Water")
        await fake.click(ANN, panel, "Water")
        assert "2 glasses" in words(panel) and "Take back a glass" in labels(panel)
        await fake.click(ANN, panel, "Take back")
        assert "1 glass of water" in words(panel)
        panel = (await fake.click(ANN, room, "Food")).messages[-1]
        stale = copy.deepcopy(panel)
        await fake.click(ANN, panel, "Take back")
        assert words(panel).count("Oatmeal") == 1 and "Take back Soup" in labels(panel)
        assert "isn't on today's list" in (await fake.click(ANN, stale, "Take back")).text
        for _ in range(2):
            await fake.click(ANN, panel, "Take back")
        assert "Nothing written down yet" in words(panel) and "Take back a glass" in labels(panel)
        await fake.click(ANN, panel, "Take back")
        assert labels(panel) == ["Something new", "Recipes", "Water"] and points.balance(bot.conn, ANN) == 0

        bad = await fake.submit(ANN, await fake.click(ANN, panel, "Something new"), "   ", ["lunch"], ["grain"])
        form = await fake.click(ANN, bad.messages[-1], "Try again")
        assert [o["value"] for row in form.callback["data"]["components"][1:] for o in row["component"]["options"] if o.get("default")] == ["lunch", "grain"]
        await fake.submit(ANN, form, "Rice", ["lunch"], ["grain"])
        assert "**Lunch** Rice" in words(bad.messages[-1])
        assert len(fake.in_channel("home")) == posts and "Rice" not in shown(await gym(bot, fake)) + shown(await redraw(bot, fake))

        fake.clock[0] = fake.clock[0].replace(hour=2) + timedelta(days=1)
        panel = (await fake.click(ANN, room, "Food")).messages[-1]
        assert "**Lunch** Rice" in words(panel)  # still the same day at 2 AM
        fake.clock[0] += timedelta(hours=1)
        assert "isn't on today's list" in (await fake.click(ANN, panel, "Take back")).text
        await fake.click(ANN, panel, "Water")
        assert "Rice" not in words(panel).split("Take back")[0] and values(panel)

    run(scenario)


def test_macros_are_looked_up_or_typed_and_add_up_in_private(run):
    async def scenario(bot, fake):
        await household(fake)
        room, posts = await gym(bot, fake), len(fake.in_channel("home"))
        card = (await fake.click(ANN, room, "What I share")).messages[-1]
        await fake.click(ANN, card, "Turn on calories and macros")
        await fake.click(ANN, card, "Share my food")
        panel = (await fake.click(ANN, room, "Food")).messages[-1]
        assert labels(panel) == ["Something new", "Recipes", "Water", "Daily targets"] and "So far" not in words(panel)

        look = await fake.click(ANN, panel, "Something new")
        await fake.submit(ANN, look, "bananas", ["breakfast"])
        assert "Which one is closest?" in words(panel) and "USDA" in words(panel)
        form = await fake.click(ANN, panel, 3, values=[values(panel)[0]])
        size, count = (row["component"] for row in form.callback["data"]["components"])
        assert size["options"][0]["label"] == "1 banana" and size["options"][0]["default"] and "122 cal, 1 g protein, 29 g carbs, 0 g fat" in str(size)
        bad = await fake.submit(ANN, form, ["0"], "lots")
        assert "should be a number" in bad.text and not food.day(bot.conn, ANN, bot.today())
        form = await fake.click(ANN, bad.messages[-1], "Try again")
        await fake.submit(ANN, form, ["0"], "1 1/2")
        panel = bad.messages[-1]
        assert "**Breakfast** Banana, raw, 1.5 × banana · 183 cal, 1 g protein, 43 g carbs, 1 g fat" in words(panel)
        assert food.day(bot.conn, ANN, bot.today())[0]["groups"] == "fruit"

        await fake.submit(ANN, await fake.click(ANN, panel, "Something new"), "zzz *qqq*", ["snack"])
        assert "I don't know zzz \\*qqq\\* yet" in words(panel) and labels(panel) == ["Type the numbers", "Look again", "Back"]
        form = await fake.click(ANN, panel, "Type the numbers")
        assert boxes(form)[0] == "zzz *qqq*"
        bad = await fake.submit(ANN, form, "Bar", "190", "4", "a lot", "")
        assert "Carbs should be a number" in bad.text
        form = await fake.click(ANN, bad.messages[-1], "Try again")
        assert boxes(form)[:4] == ["Bar", "190", "4", "a lot"]
        await fake.submit(ANN, form, "Bar", "190", "4", "29g", "7,5")
        panel = bad.messages[-1]
        assert "**Snack** Bar · 190 cal, 4 g protein, 29 g carbs, 8 g fat" in words(panel)
        assert "**So far** 373 cal, 5 g protein, 72 g carbs, 9 g fat" in words(panel) and "no number" not in words(panel)

        low = await fake.submit(ANN, await fake.click(ANN, panel, "Daily targets"), "800", "", "", "")
        assert "1,200 or more" in low.text and food.targets(bot.conn, ANN) == {}
        await fake.submit(ANN, await fake.click(ANN, panel, "Daily targets"), "2000", "4", "", "")
        assert "Calories: 373 of 2,000\n▰▱" in words(panel) and "Protein: 5 of 4 g\n▰▰▰▰▰▰▰▰▰▰" in words(panel)
        assert "over" not in words(panel).lower() and "left" not in words(panel).lower()
        assert boxes(await fake.click(ANN, panel, "Daily targets"))[:2] == ["2000", "4"]
        await fake.click(ANN, panel, 3, values=[values(panel)[0]])
        assert "190 cal" in words(panel).split("Bar")[-1] or words(panel).count("190 cal") == 2
        await fake.submit(ANN, await fake.click(ANN, panel, "Something new"), "toast", [])
        await fake.click(ANN, panel, "Back")
        assert "## 🍎 Today" in words(panel)

        page = (await fake.click(ANN, room, "Progress")).messages[-1]
        assert labels(page) == ["Minutes", "Food", "Macros", "Weight"]
        await fake.click(ANN, page, "Macros")
        assert "Macros" not in labels((await fake.click(BEN, room, "Progress")).messages[-1])
        seen = shown(await gym(bot, fake))
        assert "Banana, raw" in seen and not any(secret in seen for secret in ("cal", "2,000", "protein", "▰")) and len(fake.in_channel("home")) == posts
        await fake.click(ANN, card, "Turn off calories and macros")
        panel = (await fake.click(ANN, room, "Food")).messages[-1]
        assert "190" not in words(panel) and "Daily targets" not in labels(panel)

    run(scenario)


def test_each_person_decides_what_the_other_sees(run):
    async def scenario(bot, fake):
        room = await with_plan(bot, fake, "Secret day\nSecret lift 3x8-12\n\nHidden day\nWalk 20 min")
        sharing = await fake.click(ANN, room, "What I share")
        card = sharing.messages[-1]
        assert sharing.ephemeral and "can read its database" in words(card) and "Food**: only you see it" in words(card)
        await fake.click(ANN, card, "Turn on calories")
        food.add(bot.conn, ANN, "Cake_with_cream", bot.now(), calories=451, protein=7)
        food.drink(bot.conn, ANN, 3, bot.today())
        assert "Secret day" in shown(await gym(bot, fake)) and "Cake" not in shown(await gym(bot, fake))
        await fake.click(ANN, card, "Share my food")
        text = shown(await gym(bot, fake))
        assert "🍎 Cake\\_with\\_cream\n💧 3 glasses of water" in text and "451" not in text
        await fake.click(ANN, card, "Keep my food private")
        await fake.click(ANN, card, "Keep my plan private")
        fitness.log_weight(bot.conn, ANN, 154.5, bot.today())

        posts = len(fake.in_channel("home"))
        workout = (await fake.click(ANN, room, "Workout")).messages[-1]
        await fake.submit(ANN, await fake.click(ANN, workout, "Change the numbers"), "45", "Secret lift: 185 lb x 5", "secret note")
        assert "Ann: Workout, 45 min" in fake.in_channel("home")[posts]["content"]
        for job in bot.jobs:
            await job.run(bot.today())
        for name in ("fit week", "fit history", "recap"):
            await fake.command(BEN, name)
        def told():
            return str([(m["content"], m["embeds"], m["components"]) for m in fake.messages.values() if not m["flags"] & 64])

        await gym(bot, fake), await redraw(bot, fake)
        everything = told()
        await fake.click(ANN, (await fake.click(ANN, await redraw(bot, fake), "Undo")).messages[-1], "Yes")
        await gym(bot, fake), await redraw(bot, fake)
        assert "Ann: Workout, 45 min" in everything and "Ann: Workout, 45 min" not in told()
        everything += told()
        for secret in ("ecret", "Hidden day", "185", "Cake", "451", "154.5", "glasses"):
            assert secret not in everything, secret

        await fake.click(ANN, card, "Share my plan")
        assert "Today: Secret day" in shown(await gym(bot, fake))
        await fake.click(ANN, card, "Delete my food log")
        await fake.click(ANN, card, "Keep it")
        assert food.day(bot.conn, ANN, bot.today())
        await fake.click(ANN, card, "Delete my food log")
        await fake.click(ANN, card, "Yes")
        assert not food.day(bot.conn, ANN, bot.today()) and not food.water(bot.conn, ANN, bot.today())

    run(scenario)


def test_the_workouts_room_and_its_answers_at_their_fullest(run):
    async def scenario(bot, fake):
        await household(fake)
        conn, now, line = bot.conn, bot.now(), "_" * 37
        conn.execute("UPDATE members SET name=?", ("_" * 32,))
        body = "\n\n".join("*" * 40 + "\n" + "\n".join(f"{line}{chr(97 + n)}{day} 10x90-100" for n in range(12)) for day in range(4))
        for uid in (ANN, BEN):
            plans.save(conn, uid, "`" * 40, body, (0, 1, 2))
            prefs.change(conn, uid, share_food=True, numbers=True)
            for n in range(40):
                food.add(conn, uid, f"{n:02}" + "_" * 78, now, groups=food.GROUPS, **food.MOST)
            food.set_targets(conn, uid, **food.MOST)
            food.drink(conn, uid, 30, bot.today())
            for _ in range(4):
                today = plans.today(conn, uid, bot.today())
                lifts = plans.parse_log("\n".join(f"{e.name}: 1494.5 lb x {', '.join(['100'] * 10)}" for e in today.day.exercises))
                plans.log_planned(conn, uid, today, today.index, 600, lifts, "x" * 200, now)
        room = await gym(bot, fake)  # the fake enforces 40 components and 4000 characters
        assert shown(room).count("🍎") == 2
        await redraw(bot, fake)
        card = (await fake.click(ANN, room, "Workout")).messages[-1]
        assert words(card).count("last time 1494.5 lb") == 12 and words(card).count("Maybe 1499.5 lb?") == 12
        await fake.click(ANN, card, "Another day")
        await fake.click(ANN, card, 3, values=["3"])
        form = await fake.click(ANN, card, "Change the numbers")
        typed = boxes(form)[1].replace("1494.5", "1500")
        await fake.submit(ANN, form, "600", typed, "x" * 200)
        assert card["content"].count("New best") == 12
        mine = (await fake.click(ANN, room, "My plan")).messages[-1]
        assert boxes(await fake.click(ANN, mine, "Change"))[1] == body
        for label in ("Food", "What I share"):
            await fake.click(ANN, room, label)
        panel = (await fake.click(ANN, room, "Food")).messages[-1]
        await fake.submit(ANN, await fake.click(ANN, panel, "Something new"), "chicken", [])
        for number in range(24):  # every name and size fits on its menu
            await fake.click(ANN, panel, 3, values=[values(panel)[number]])
        await fake.submit(ANN, await fake.click(ANN, panel, "Look again"), "*" * 80, [])
        page = (await fake.click(ANN, room, "Progress")).messages[-1]
        assert len(values(page)) == 25 and "Your plan this week: 1 of 3 days" in words(page)
        await fake.click(ANN, page, 3, values=[values(page)[0]])

    run(scenario)


def test_the_workouts_room_turns_over_at_three_and_keeps_to_one_message(run):
    async def scenario(bot, fake):
        room = await with_plan(bot, fake)
        fitness.log(bot.conn, ANN, "Walk", 30, "", bot.now())
        assert "1 of 3" in shown(await gym(bot, fake)) and "💪 Today: Push" in shown(room)
        for hour, line in ((2, "💪 Today: Push"), (3, "😌 Rest day, next: Push tomorrow")):
            fake.clock[0] = datetime(2027, 1, 14, hour, tzinfo=TZ)
            assert line in shown(await gym(bot, fake))
        fake.clock[0] = datetime(2027, 1, 18, 9, tzinfo=TZ)
        assert "**Ann** · 0 of 3 workout days" in shown(await gym(bot, fake))
        for name, options in (("fit log", {"kind": "Walk", "minutes": 20}), ("fit week", {}), ("fit history", {})):
            assert (await fake.command(ANN, name, channel=int(room["channel_id"]), **options)).ephemeral, name
        assert "Walk, 20 min" in fake.in_channel("home")[-1]["content"] and (await gym(bot, fake)) is room
        assert survives_a_restart(bot, room)

    run(scenario)


# ---- recipes
CHILI = "1 lb ground turkey\n1 (15 oz) can black beans, drained\n2 onions, chopped\n1 tbsp olive oil\nmagic dust\n2 cups water\nsalt to taste"


def test_a_recipe_is_saved_planned_shopped_for_and_eaten(run):
    async def scenario(bot, fake):
        await household(fake)
        conn, cook = bot.conn, bot.get_cog("Groceries")
        await cook.refresh()
        listing, = fake.in_channel("groceries")
        prefs.change(conn, ANN, numbers=True)
        opened = await fake.click(ANN, listing, "Recipes")
        panel = opened.messages[-1]
        assert opened.ephemeral and "Nothing saved yet" in words(panel) and labels(panel) == ["New recipe"]
        bad = await fake.submit(ANN, await fake.click(ANN, panel, "New recipe"), "Turkey *chili*", "a", CHILI, "")
        assert "whole number" in bad.text and not meals.recipes(conn)
        form = await fake.click(ANN, bad.messages[-1], "Try again")
        assert boxes(form)[:3] == ["Turkey *chili*", "a", CHILI]
        await fake.submit(ANN, form, "Turkey *chili*", "4", CHILI, "")
        card = bad.messages[-1]
        text = words(card)
        assert "Saved." in text and "Makes 4 servings." in text and "magic dust · ⚪ not counted" in text and "1 ingredient is not counted" in text
        assert "2 onions, chopped · onion, 220 g, 88 cal" in text and "**One serving** " in text

        await fake.click(BEN, listing, "Add")
        groceries.add(conn, "Onion x5", BEN, bot.now())
        await fake.click(ANN, card, "Plan it")
        meals.plan(conn, bot.today() + timedelta(days=1), "dinner", "Tacos", None, BEN)
        await fake.click(ANN, card, "Back")
        await fake.click(ANN, card, "Plan it")
        assert "Instead of Tacos" in str(card["components"]) and len(values(card)) == 7
        await fake.click(ANN, card, 3, values=[values(card)[1]])
        planned = meals.find(conn, bot.today() + timedelta(days=1), "dinner")
        assert planned["title"] == "Turkey *chili*" and planned["cook"] == BEN and "dinner: Turkey \\*chili\\*" in fake.in_channel("home")[-1]["content"]
        assert "Need anything for it?" in words(card) and "On the list already: onions" in words(card) and "water" not in str(card["components"])
        menu = next(i for i in nested(card["components"]) if i["type"] == 3)
        assert [o["label"] for o in menu["options"]] == ["ground turkey (1 lb)", "black beans (1 can)", "olive oil", "magic dust", "salt"]
        assert all(o["default"] for o in menu["options"]) and (menu["min_values"], menu["max_values"]) == (0, 5)
        await fake.click(ANN, card, 3, values=["0", "1"])  # the rest is at home
        await fake.click(ANN, card, "Add them")
        assert "Added ground turkey, black beans" in words(card)
        assert [(i["name"], i["qty"]) for i in groceries.items(conn)] == [("Onion", "5"), ("ground turkey", "1 lb"), ("black beans", "1 can")]
        assert "black beans (1 can)" in labels(listing)

        await fake.click(ANN, card, "Type its numbers")
        await fake.submit(ANN, await fake.click(ANN, card, "Type its numbers"), "450", "40", "30", "")
        assert "**One serving** 450 cal, 40 g protein, 30 g carbs" in words(card) and "Typed by hand" in words(card)
        form = await fake.click(ANN, card, "I had some")
        bad = await fake.submit(ANN, form, "0", ["dinner"])
        assert "should be a number" in bad.text
        posts = len(fake.in_channel("home"))
        await fake.submit(ANN, await fake.click(ANN, bad.messages[-1], "Try again"), "1 1/2", ["dinner"])
        assert "Turkey \\*chili\\*, 1.5 servings · 675 cal, 60 g protein, 45 g carbs" in words(bad.messages[-1])
        assert len(fake.in_channel("home")) == posts and food.day(conn, BEN, bot.today()) == []

        theirs = (await fake.click(BEN, listing, "Recipes")).messages[-1]  # they share recipes, and only one of them follows numbers
        await fake.click(BEN, theirs, 3, values=values(theirs)[:1])
        assert "ground turkey" in words(theirs) and "cal" not in words(theirs) and "Type its numbers" not in labels(theirs)
        await fake.submit(BEN, await fake.click(BEN, theirs, "Change"), "Chili", "6", CHILI, "")
        assert meals.recipes(conn)[0]["calories"] is None and "Makes 6 servings" in words(theirs)
        await fake.click(BEN, theirs, "Remove")
        await fake.click(BEN, theirs, "Keep it")
        await fake.click(BEN, theirs, "Remove")
        await fake.click(BEN, theirs, "Yes")
        assert not meals.recipes(conn) and "Removed Chili" in words(theirs)
        gone = await fake.click(ANN, card, "I had some")
        assert "can't find that recipe" in gone.text

    run(scenario)


def test_planning_a_dinner_leads_to_its_recipe(run):
    async def scenario(bot, fake):
        await household(fake)
        meals.add_recipe(bot.conn, "Tacos", "shells\n2 avocados", "", 2)
        for title, label in (("tacos", "Add its ingredients"), ("Soup", "Recipes")):
            form = await fake.click(ANN, await redraw(bot, fake), "Plan dinner") if title == "tacos" else None
            if form is None:
                bot.conn.execute("DELETE FROM meals")
                form = await fake.click(ANN, await redraw(bot, fake), "Plan dinner")
            answer = (await fake.submit(ANN, form, title, "today", "")).messages[-1]
            assert labels(answer) == [label] and label not in labels(fake.in_channel("home")[-1])
            assert (await fake.click(ANN, answer, label)).ephemeral and survives_a_restart(bot, answer)
        panel = (await fake.click(ANN, await gym(bot, fake), "Food")).messages[-1]
        await fake.click(ANN, panel, "Just me")
        await fake.click(ANN, panel, "Recipes")
        assert "## 📖 Recipes" in words(panel)

    run(scenario)


def test_recipes_at_their_fullest(run):
    async def scenario(bot, fake):
        await household(fake)
        prefs.change(bot.conn, ANN, numbers=True)
        for n in range(110):
            recipe = meals.add_recipe(bot.conn, f"{n:03}" + "*" * 77, "\n".join(f"{i + 1} cups {'_' * 60}{i}, chopped" for i in range(25)), "https://" + "x" * 290, 50)
        await bot.get_cog("Groceries").refresh()
        panel = (await fake.click(ANN, fake.in_channel("groceries")[0], "Recipes")).messages[-1]
        await fake.click(ANN, panel, 3, values=[str(recipe)])
        await fake.click(ANN, panel, "I had some")
        form = await fake.click(ANN, panel, "Change")
        await fake.submit(ANN, form, *(box or "" for box in boxes(form)))
        await fake.click(ANN, panel, "Add to groceries")
        await fake.click(ANN, panel, "Add them")
        assert len(groceries.items(bot.conn)) == 25
        bot.conn.execute("UPDATE recipes SET ingredients=? WHERE id=?", (json.dumps([f"thing {i}" for i in range(40)]), recipe))  # from before there was a most
        await fake.click(ANN, panel, "Add to groceries")
        assert "Only the first 25" in words(panel)

    run(scenario)
