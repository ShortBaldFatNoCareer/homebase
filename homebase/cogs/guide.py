"""The start-here room: one message on how to use the server and the house rules. Change it here when what Wilson does changes."""
import discord
from discord.ui import ActionRow, Container, Separator, TextDisplay

from .. import ui
from ..bot import CHANNELS
from .quick import HelpButton

# {home}, {dashboard} and the other rooms become channel mentions
GUIDE = (
    "## 👋 Welcome to Wilson's house\n"
    "Wilson is your dog, and here he helps the two of you run your home. Tap what you did, collect points, spend them on treats "
    "for each other. The more you do together, the livelier he gets.",

    "**I want to…**\n"
    "✅ finish a chore: tap it in {dashboard}\n"
    "🍽️ plan dinner: {dashboard}\n"
    "💪 log a workout, follow a plan or write down what I ate: {fitness}\n"
    "🧾 pay a bill, or see who owes whom: {bills}\n"
    "🐾 say Wilson was fed or walked: tap **🐶 Feed or walk Wilson** in {dashboard}\n"
    "↩️ take back a chore, dinner or workout tapped by mistake: **↩️ Undo** in {dashboard}\n"
    "📅 see or add plans: {calendar}\n"
    "🎁 spend my points: {rewards}\n"
    "🛒 add milk to the list: {groceries}\n"
    "📖 save a recipe, plan it and shop for it: **📖 Recipes** in {groceries}\n"
    "📸 keep a picture: {photos}\n"
    "💬 just talk: {home}. Wilson posts there too, so you both see what got done",

    "**Can't find it?** Two buttons in {dashboard} have the rest.\n"
    "**➕ Add** puts in something new: a chore, a bill, a project.\n"
    "**☰ More** has all your chores and how to change them, projects, a note for Wilson to carry, "
    "and time away.",

    "**How to spend your points**\n"
    "1. In {rewards}, tap **Get** next to what you want. It asks before it takes any points.\n"
    "2. Wilson tells your partner in {home}.\n"
    "3. Once it has happened, your partner taps **✅ It happened** on that post.\n"
    "Saving for something big together? Tap **🎯 Shared goal** in the same room.",

    "**House rules**\n"
    "1. **We're on the same team.** Points are for fun, not for keeping score.\n"
    "2. **Tap it when it's done**, so the other one knows.\n"
    "3. **A reward is a promise.** When your partner gets one, make it happen.\n"
    "4. **Say thanks.** There's a 💛 button for it.\n"
    "5. **Rest is allowed.** A missed chore costs nothing and simply waits.\n"
    "6. **What's in here stays here.**",
)


class Guide(ui.Board):
    room = "guide"

    def draw(self) -> discord.ui.LayoutView:
        rooms = {name: self.bot.where(name) for name in CHANNELS}
        parts = [item for text in GUIDE for item in (Separator(), TextDisplay(text.format(**rooms)))]
        return ui.persistent_layout(Container(
            ui.board_picture("guide"), *parts[1:], Separator(),
            TextDisplay("-# Want to know more about something? Tap Help and pick a topic. Only you see the answer."),
            ActionRow(HelpButton()),
            accent_color=ui.COLOR))


async def setup(bot):
    await bot.add_cog(Guide(bot))
