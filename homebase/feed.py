"""The running post in #home. Small things that got done share one message, so the talk around them stays in view.

A new one starts each day, when somebody has written since, and when it is full. Old ones stay as they are.
"""
import json
import logging

import discord

from . import ui
from .core import db, wilson

log = logging.getLogger("homebase")

FULL = 1800  # Discord allows 2000, and thanks can still join a full one


def _load(conn) -> dict:
    stored = db.get_setting(conn, "feed")
    return json.loads(stored) if stored else {"message": 0, "day": "", "rows": [], "cheer": ""}


def _body(state: dict) -> str:
    return "\n".join([*(row["text"] for row in state["rows"]), *([f"-# 🐶 {state['cheer']}"] if state["cheer"] else [])])


def _view(bot, state: dict) -> discord.ui.View:
    from .cogs.notes import ThanksButton
    doers = {person for row in state["rows"] for person in row["who"]}
    if not doers or len(db.members(bot.conn)) < 2:
        return ui.persistent()
    return ui.persistent(ThanksButton(doers.pop() if len(doers) == 1 else 0))


async def _edit(bot, state: dict) -> bool:
    """False if the post is gone."""
    try:
        await bot.home_channel("home").get_partial_message(state["message"]).edit(
            content=_body(state), view=_view(bot, state), allowed_mentions=discord.AllowedMentions.none())
    except discord.NotFound:
        return False
    db.set_setting(bot.conn, "feed", json.dumps(state))
    return True


async def _is_last(bot, message_id: int) -> bool:
    async for message in bot.home_channel("home").history(limit=1):
        return message.id == message_id
    return False


async def add(bot, text: str, *, key: str = "", who: list[int] = (), cheer: str = "") -> bool:
    """Tell both people. `key` lets it be taken back, `who` did it, and `cheer` picks what Wilson makes of it. Never raises."""
    async with bot.feed_lock:
        if bot.home_channel("home") is None:
            log.warning("no #home channel yet; run /setup")
            return False
        state, today = _load(bot.conn), bot.today().isoformat()
        said = wilson.line(cheer, int(bot.now().timestamp())) if cheer else ""
        row = {"key": key, "text": ui.clip(text, FULL - 200), "who": list(who)}
        joined = {**state, "rows": [*state["rows"], row], "cheer": said or state["cheer"]}
        try:
            if (state["day"] == today and len(_body(joined)) <= FULL and await _is_last(bot, state["message"])
                    and await _edit(bot, joined)):
                return True
            fresh = {"day": today, "rows": [row], "cheer": said}
            message = await bot.home_channel("home").send(_body(fresh), view=_view(bot, fresh), silent=True)
            db.set_setting(bot.conn, "feed", json.dumps({**fresh, "message": message.id}))
            return True
        except discord.HTTPException:
            log.exception("could not write to #home")
            return False


async def take_back(bot, key: str, text: str) -> None:
    """After an undo: the line goes, as if it never happened. If it is on an older post, `text` says so instead. Never raises."""
    async with bot.feed_lock:
        state = _load(bot.conn)
        rows = [row for row in state["rows"] if row["key"] != key]
        if not any(row["who"] for row in rows):  # nothing left to be thanked for
            rows = [row for row in rows if not row["key"].startswith("thanks:")]
        try:
            if len(rows) < len(state["rows"]):
                if rows:
                    await _edit(bot, {**state, "rows": rows})
                    return
                db.set_setting(bot.conn, "feed", json.dumps({**state, "message": 0, "rows": []}))
                await bot.home_channel("home").get_partial_message(state["message"]).delete()
                return
        except discord.NotFound:
            return
        except (discord.HTTPException, AttributeError):  # AttributeError: the room is gone
            log.warning("could not take a line back from #home", exc_info=True)
            return
    await add(bot, text)


async def change(bot, key: str, text: str, who: list[int]) -> None:
    """Say it differently, for example once it turns out both did it. Never raises."""
    async with bot.feed_lock:
        state = _load(bot.conn)
        rows = [{**row, "text": text, "who": who} if row["key"] == key else row for row in state["rows"]]
        if rows != state["rows"] and bot.home_channel("home"):
            try:
                await _edit(bot, {**state, "rows": rows})
            except discord.HTTPException:
                log.warning("could not change a line in #home", exc_info=True)


async def undone(interaction: discord.Interaction, key: str, text: str) -> None:
    """Answer an Undo, and bring #home in line."""
    bot = interaction.client
    if interaction.type is discord.InteractionType.component:
        await interaction.response.edit_message(content=text, view=None, attachments=[])
        private = interaction.message.flags.ephemeral
    else:
        await interaction.response.send_message(text, ephemeral=True)
        private = True
    if private:  # a post from before the running one has just said so itself
        await take_back(bot, key, text)
    bot.refresh_dashboard()


async def thank(interaction: discord.Interaction, text: str) -> None:
    """Add the thank-you to the post it was pressed on, once per person."""
    bot, post, key = interaction.client, interaction.message, f"thanks:{interaction.user.id}"
    async with bot.feed_lock:
        state = _load(bot.conn)
        if state["message"] == post.id:
            state["rows"] = [*(row for row in state["rows"] if row["key"] != key), {"key": key, "text": text, "who": []}]
            await interaction.response.edit_message(content=_body(state), view=_view(bot, state))
            db.set_setting(bot.conn, "feed", json.dumps(state))
        elif text in post.content.splitlines():
            await interaction.response.defer()
        else:
            await interaction.response.edit_message(content=ui.clip(f"{post.content}\n{text}", 2000))
