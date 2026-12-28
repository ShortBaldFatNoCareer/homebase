"""The bot: gate, feed, dashboard refresh and a small job runner shared by every cog."""
import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from . import icons
from .config import Config
from .core import clock, db
from .core.errors import UserError

log = logging.getLogger("homebase")

COGS = ["household", "chores", "store", "meals", "groceries", "fitness", "workouts", "recipes", "bills", "events", "projects", "photos", "wilson", "quick", "notes", "calendar", "google", "guide", "rewards", "money", "dashboard"]
CHANNELS = ("guide", "dashboard", "calendar", "bills", "rewards", "fitness", "home", "groceries", "photos")  # from top to bottom
BOARDS = ("guide", "dashboard", "calendar", "bills", "rewards", "fitness", "groceries")  # one living message each, and only the bot posts there
OPEN_COMMANDS = {"setup", "join"}  # usable before you are a member; they do their own checks


@dataclass
class Job:
    name: str
    at: time
    run: Callable[[date], Awaitable[None]]
    grace: timedelta
    weekday: int | None = None  # Monday is 0; None means every day


async def say(interaction: discord.Interaction, text: str | None = None, *, ephemeral: bool = True, **kwargs) -> None:
    """Reply whether or not the interaction was already answered or deferred."""
    if text is not None:
        kwargs["content"] = icons.dress(text[:2000])
    if interaction.response.is_done():
        await interaction.followup.send(ephemeral=ephemeral, **kwargs)
    else:
        await interaction.response.send_message(ephemeral=ephemeral, **kwargs)


async def report_error(interaction: discord.Interaction, error: Exception) -> None:
    while isinstance(error, (app_commands.CommandInvokeError, app_commands.TransformerError)) and error.__cause__:
        error = error.__cause__
    if isinstance(error, UserError):
        text = str(error)
    elif isinstance(error, app_commands.AppCommandError) and not isinstance(error, app_commands.CommandInvokeError):
        text = str(error) or "You can't do that here."
    else:
        log.error("interaction failed", exc_info=error)
        text = "Something went wrong on my side. It's in the bot's log."
    try:
        await say(interaction, text)
    except discord.HTTPException:
        log.warning("could not deliver an error message")


class Tree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        name = (interaction.data or {}).get("name")
        bot: HomebaseBot = interaction.client
        if interaction.guild_id == bot.cfg.guild_id and name in OPEN_COMMANDS:
            return True
        return await bot.allowed(interaction)

    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if interaction.type is discord.InteractionType.autocomplete:
            log.error("autocomplete failed", exc_info=error)
            return
        await report_error(interaction, error)


class HomebaseBot(commands.Bot):
    def __init__(self, cfg: Config, conn=None):
        intents = discord.Intents(guilds=True)
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, tree_cls=Tree, help_command=None,
                         allowed_mentions=discord.AllowedMentions.none())
        self.cfg = cfg
        self.conn = conn if conn is not None else db.connect(cfg.db_path)
        self.jobs: list[Job] = []
        self.chart_lock = asyncio.Lock()
        self.feed_lock = asyncio.Lock()
        self.refreshers: list[Callable[[], Awaitable[None]]] = []  # one for each living message
        self._refresh_task: asyncio.Task | None = None

    # ---- time
    def now(self) -> datetime:
        return datetime.now(self.cfg.tz)

    def today(self) -> date:
        return clock.household_day(self.now())

    # ---- access
    def is_member(self, user_id: int) -> bool:
        return self.conn.execute("SELECT 1 FROM members WHERE user_id=?", (user_id,)).fetchone() is not None

    async def allowed(self, interaction: discord.Interaction) -> bool:
        """The one gate for commands, autocomplete, buttons and modals."""
        if interaction.guild_id == self.cfg.guild_id and self.is_member(interaction.user.id):
            return True
        if interaction.type is not discord.InteractionType.autocomplete:
            await say(interaction, "This is a private household bot. If you live here, ask your partner to add you with /join.")
        return False

    # ---- posting
    def where(self, name: str) -> str:
        """A household channel as a tappable mention, whatever it has been renamed to."""
        channel_id = db.get_setting(self.conn, f"channel:{name}")
        return f"<#{channel_id}>" if channel_id else f"#{name}"

    def home_channel(self, name: str) -> discord.TextChannel | None:
        channel_id = db.get_setting(self.conn, f"channel:{name}")
        channel = self.get_channel(int(channel_id)) if channel_id else None
        return channel if isinstance(channel, discord.TextChannel) else None

    async def post(self, channel: str, text: str | None = None, *, ping: list[int] = (), quiet_ok: bool = False, **kwargs) -> discord.Message | bool | None:
        """Post to a household channel. Never raises. Pings are dropped in quiet hours unless quiet_ok.

        A plain line for #home, with nobody to ping and nothing attached, joins the running post there instead.
        """
        if channel == "home" and text and not ping and not kwargs:
            from . import feed
            return await feed.add(self, text)
        target = self.home_channel(channel)
        if target is None:
            log.warning("no #%s channel yet; run /setup", channel)
            return None
        ids = [] if (clock.is_quiet(self.now()) and not quiet_ok) else [i for i in ping if i]
        text = " ".join([*(f"<@{i}>" for i in ids), text or ""]).strip()
        kwargs.setdefault("silent", not ids)  # only a message meant for someone should buzz their phone
        text = text[:2000] if ids else icons.dress(text[:2000])  # a phone's notification spells our own emoji out as :broom:
        try:
            return await target.send(text or None, allowed_mentions=discord.AllowedMentions(users=[discord.Object(i) for i in ids]), **kwargs)
        except discord.HTTPException:
            log.exception("could not post to #%s", channel)
            return None

    def refresh_dashboard(self) -> None:
        """Ask for an update of the living messages. Bursts collapse into one edit."""
        if not self.refreshers or (self._refresh_task and not self._refresh_task.done()):
            return

        async def later():
            await asyncio.sleep(3)
            self._refresh_task = None  # changes from here on need another pass
            for error in await asyncio.gather(*(refresh() for refresh in self.refreshers), return_exceptions=True):
                if error is not None:
                    log.error("dashboard refresh failed", exc_info=error)

        self._refresh_task = asyncio.create_task(later())

    async def render(self, chart: Callable, *args, filename: str = "chart.png", alt: str | None = None) -> discord.File:
        """Run a function from homebase.charts or cards off the event loop and wrap the PNG. Defer the interaction first."""
        async with self.chart_lock:
            buffer = await asyncio.to_thread(chart, *args)
        return discord.File(buffer, filename=filename, description=alt and alt[:1024])

    # ---- jobs
    def add_job(self, name: str, at: time, run, *, grace: timedelta, weekday: int | None = None) -> None:
        """run(day) fires once per period at local time `at`, or later within `grace` if the bot was off."""
        self.jobs.append(Job(name, at, run, grace, weekday))

    async def run_due_jobs(self, now: datetime) -> None:
        for job in self.jobs:
            day = now.date()
            target = datetime.combine(day, job.at, now.tzinfo)
            while target > now or (job.weekday is not None and target.weekday() != job.weekday):
                day -= timedelta(days=1)
                target = datetime.combine(day, job.at, now.tzinfo)
            row = self.conn.execute("SELECT state, attempts FROM job_runs WHERE job=? AND period=?", (job.name, day.isoformat())).fetchone()
            if row and (row["state"] != "failed" or row["attempts"] >= 60):
                continue
            late = now.astimezone(timezone.utc) - target.astimezone(timezone.utc)
            state = "skipped" if late > job.grace else "sent"
            self._mark(job.name, day, state)
            if state == "skipped":
                continue
            try:
                await job.run(day)
            except Exception:
                log.exception("job %s failed", job.name)
                self._mark(job.name, day, "failed")

    def _mark(self, job: str, day: date, state: str) -> None:
        self.conn.execute(
            """INSERT INTO job_runs(job,period,state) VALUES(?,?,?) ON CONFLICT(job,period)
               DO UPDATE SET state=excluded.state, attempts=attempts+(excluded.state='failed')""", (job, day.isoformat(), state))

    @tasks.loop(seconds=60)
    async def ticker(self):
        try:
            await self.run_due_jobs(self.now())
        except Exception:
            log.exception("tick failed")

    @ticker.before_loop
    async def _wait(self):
        await self.wait_until_ready()

    # ---- lifecycle
    async def load_cogs(self) -> None:
        for name in COGS:
            await self.load_extension(f"homebase.cogs.{name}")

    async def setup_hook(self) -> None:
        await self.load_cogs()
        guild = discord.Object(self.cfg.guild_id)
        self.tree.copy_global_to(guild=guild)
        try:
            await self.tree.sync(guild=guild)
        except (discord.Forbidden, discord.NotFound):
            raise SystemExit(f"I can't reach the server with id {guild.id}. Check GUILD_ID, "
                             "and invite the bot with the link in README step 2.") from None
        self.ticker.start()
        self._icons = asyncio.create_task(icons.load(self))

    async def on_ready(self) -> None:
        log.info("signed in as %s", self.user)
        guild = self.get_guild(self.cfg.guild_id)
        if guild is None:
            log.error("I'm not in the server with id %s. Check GUILD_ID and the invite link.", self.cfg.guild_id)
        self.refresh_dashboard()
