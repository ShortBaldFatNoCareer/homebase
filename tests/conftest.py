from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from homebase.core import db, dreams

TZ = ZoneInfo("America/New_York")
ANN, BEN = 1001, 1002


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    for user_id, name in ((ANN, "Ann"), (BEN, "Ben")):
        c.execute("INSERT INTO members(user_id,name,joined_at) VALUES(?,?,'2027-01-01')", (user_id, name))
    yield c
    c.close()


@pytest.fixture
def postcards(tmp_path, monkeypatch):
    """Plain postcards in a different red each. Returns the colour of every place."""
    colours = {code: (100 + 10 * i, 20, 20) for i, code in enumerate(dreams.PLACES)}
    for code, colour in colours.items():
        Image.new("RGB", (120, 75), colour).save(tmp_path / f"{code}.png")
    monkeypatch.setattr(dreams, "ASSETS", tmp_path)
    return colours


@pytest.fixture
def now():
    """Wednesday 2027-01-13, 18:00 local."""
    return datetime(2027, 1, 13, 18, 0, tzinfo=TZ)
