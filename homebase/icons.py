"""Wilson's own emoji. Code writes ordinary emoji and ▰▱ bars; `dress` swaps in his drawings on the way to Discord.

The drawings are uploaded once, as emoji that belong to the bot. Until then, or if that fails, the ordinary ones show.
"""
import asyncio
import logging
import re
from pathlib import Path
from zlib import crc32

import discord

log = logging.getLogger("homebase")

FOLDER = Path(__file__).parent / "assets" / "emoji"
STANDS_FOR = {
    "🧹": "broom", "🥣": "bowl", "🍽": "dinner", "🍳": "wilson_chef", "🎁": "gift", "🧾": "bill", "📅": "calendar", "🐶": "wilson_happy",
    "🛒": "groceries", "📸": "camera", "🎯": "target", "⏳": "hourglass", "🐾": "paw", "💛": "heart", "💪": "workout", "💌": "love_note",
    "🔨": "hammer", "🧳": "suitcase", "🤝": "hands", "🎉": "wilson_party", "🏠": "house", "🏡": "house", "🌙": "dream", "🦴": "bone",
    "🔥": "flame", "🎲": "dice", "⚖": "scales", "⭐": "star", "🆙": "level", "🏅": "medal", "💰": "treat_coin", "🦮": "leash",
    "🛁": "bath", "✅": "check", "➕": "plus", "↩": "undo", "✏": "pencil",
}
BARS = {f"bar_{place}_{state}" for place in ("start", "mid", "end") for state in ("on", "off")}
_known: dict[str, discord.PartialEmoji] = {}
_FIND = re.compile(f"`[^`\\n]*`|[▰▱]{{2,}}|(?:{'|'.join(STANDS_FOR)})\ufe0f?")


def _name(path: Path) -> str:
    """With a mark of what is in the file, so a redrawn one is uploaded again and old messages keep the old one."""
    return f"{path.stem[:28]}_{crc32(path.read_bytes()) & 0xfff:03x}"


async def load(bot) -> None:
    """Upload what is missing and start using all of them. Never raises."""
    names = {path.stem: (_name(path), path) for path in FOLDER.glob("*.png") if path.stem in BARS | set(STANDS_FOR.values())}
    try:
        have = {emoji.name: emoji for emoji in await bot.fetch_application_emojis()}
        for name, path in names.values():
            if name not in have:
                have[name] = await bot.create_application_emoji(name=name, image=await asyncio.to_thread(path.read_bytes))
    except Exception:
        log.warning("could not upload every emoji; ordinary ones show instead", exc_info=True)
        return
    _known.update({stem: discord.PartialEmoji(name=name, id=have[name].id) for stem, (name, _) in names.items()})
    bot.refresh_dashboard()


def _swap(match: re.Match) -> str:
    found = match[0]
    if found[0] == "`":  # code shows as typed
        return found
    if found[0] in "▰▱":
        places = ["start", *["mid"] * (len(found) - 2), "end"]
        return "".join(str(_known[f"bar_{place}_{'on' if piece == '▰' else 'off'}"]) for place, piece in zip(places, found))
    return str(_known[STANDS_FOR[found[0]]])


def dress(text: str, limit: int = 2000) -> str:
    """The text with his drawings in it, or as it was if that would be longer than `limit`."""
    dressed = _FIND.sub(_swap, text) if _known else text
    return dressed if len(dressed) <= limit else text


def dress_view(view: discord.ui.View | discord.ui.LayoutView, limit: int = 4000) -> None:
    """The same for the words and buttons of a message."""
    if not _known:
        return
    items = [getattr(item, "item", item) for item in view.walk_children()]  # a DynamicItem holds its button
    texts = [item for item in items if isinstance(item, discord.ui.TextDisplay)]
    dressed = [dress(item.content, limit) for item in texts]
    if sum(map(len, dressed)) <= limit:
        for item, content in zip(texts, dressed):
            item.content = content
    for item in items:
        if isinstance(item, discord.ui.Button) and item.emoji and (stem := STANDS_FOR.get(item.emoji.name.rstrip("\ufe0f"))):
            item.emoji = _known[stem]
