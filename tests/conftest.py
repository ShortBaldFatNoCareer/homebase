from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from homebase.core import db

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
def now():
    """Wednesday 2027-01-13, 18:00 local."""
    return datetime(2027, 1, 13, 18, 0, tzinfo=TZ)
