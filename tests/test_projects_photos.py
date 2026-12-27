import asyncio
import re
from datetime import timedelta
from pathlib import Path

import pytest

from homebase.bot import HomebaseBot
from homebase.cogs.projects import TaskButton, project_view
from homebase.config import Config
from homebase.core import photos, points, projects
from homebase.core.errors import UserError

from .conftest import ANN, BEN, TZ


def test_weekly_cap_per_person_and_reset(conn, now):
    project = projects.create(conn, "Paint", "", now)
    tasks = [projects.add_task(conn, project, f"wall {i}", 20) for i in range(6)]
    assert [projects.complete_task(conn, t, 0, ANN, now)["paid"] for t in tasks[:4]] == [20, 20, 20, 0]
    assert projects.complete_task(conn, tasks[4], 0, BEN, now)["paid"] == 20
    assert projects.complete_task(conn, tasks[5], 0, ANN, now + timedelta(days=5))["paid"] == 20
    assert projects.progress(conn, project) == (6, 6)


def test_double_tap_and_reopen(conn, now):
    project = projects.create(conn, "Paint", "", now)
    task = projects.add_task(conn, project, "trim")
    projects.complete_task(conn, task, 0, ANN, now)
    with pytest.raises(UserError):
        projects.complete_task(conn, task, 0, BEN, now)
    projects.finish(conn, project)
    projects.reopen_task(conn, task, now)
    assert points.balance(conn, ANN) == 0 and projects.get(conn, project)["status"] == "active"
    with pytest.raises(UserError):
        projects.reopen_task(conn, task, now)
    with pytest.raises(UserError):
        projects.complete_task(conn, task, 0, ANN, now)  # stale button
    assert projects.complete_task(conn, task, 1, ANN, now)["paid"] == 10
    assert points.balance(conn, ANN) == 10


def test_project_rules(conn, now):
    project = projects.create(conn, "Paint", "", now)
    with pytest.raises(UserError):
        projects.create(conn, "paint", "", now)
    with pytest.raises(UserError):
        projects.add_task(conn, project, "x", 21)
    task = projects.add_task(conn, project, "x")
    assert projects.summary(conn, now.date()) == ["🔨 Paint: 0/1 tasks"]
    projects.finish(conn, project, archive=True)
    for blocked in (lambda: projects.add_task(conn, project, "y"), lambda: projects.finish(conn, project),
                    lambda: projects.complete_task(conn, task, 0, ANN, now)):
        with pytest.raises(UserError):
            blocked()
    assert projects.summary(conn, now.date()) == []


def test_photo_checks_and_index(conn, now):
    photos.check("image/png", 5)
    for bad in (("video/mp4", 5), (None, 5), ("image/jpeg", photos.MAX_BYTES + 1)):
        with pytest.raises(UserError):
            photos.check(*bad)
    assert photos.pick_random(conn) is None
    project = projects.create(conn, "Paint", "", now)
    first = photos.add(conn, 1, 10, "a", None, ANN, now)
    second = photos.add(conn, 1, 11, "b", project, BEN, now)
    with pytest.raises(UserError):
        photos.add(conn, 1, 12, "c", 99, ANN, now)
    assert photos.ids(conn) == [second, first] and photos.ids(conn, project) == [second]
    photos.mark_missing(conn, second)
    assert photos.ids(conn) == [first] and photos.pick_random(conn)["id"] == first


def test_cogs_load_and_task_button_round_trips(conn, now):
    async def run():
        bot = HomebaseBot(Config("x", 1, TZ, Path(":memory:")), conn=conn)
        for name in ("projects", "photos"):
            await bot.load_extension(f"homebase.cogs.{name}")
        assert {c.name for c in bot.tree.get_commands()} == {"project", "photo"}
        for command in bot.tree.get_commands():
            command.to_dict(bot.tree)
        project = projects.create(conn, "Paint", "", now)
        task = projects.add_task(conn, project, "trim")
        _, view = project_view(conn, project)
        (button,) = view.children
        match = re.fullmatch(TaskButton.__discord_ui_compiled_template__, button.item.custom_id)
        again = await TaskButton.from_custom_id(None, button.item, match)
        assert (again.task_id, again.rev) == (task, 0)

    asyncio.run(run())
