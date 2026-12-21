import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

# Times are stored as Tbilisi local "YYYY-MM-DDTHH:MM" text, which sorts correctly.
TBILISI = timezone(timedelta(hours=4))

SCHEMA = """
CREATE TABLE IF NOT EXISTS spot(
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL CHECK(category IN ('standard', 'vip', 'disabled', 'ev'))
) STRICT;
CREATE TABLE IF NOT EXISTS vehicle(
    plate TEXT PRIMARY KEY,
    owner TEXT NOT NULL DEFAULT '',
    vip INTEGER NOT NULL DEFAULT 0,
    disabled INTEGER NOT NULL DEFAULT 0,
    electric INTEGER NOT NULL DEFAULT 0,
    blocked INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE IF NOT EXISTS reservation(
    id INTEGER PRIMARY KEY,
    plate TEXT NOT NULL,
    spot_id TEXT NOT NULL REFERENCES spot(id),
    category TEXT NOT NULL,
    building TEXT NOT NULL,
    starts TEXT NOT NULL,
    ends TEXT NOT NULL,
    hold_minutes INTEGER NOT NULL,
    no_show_risk REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'booked'
        CHECK(status IN ('booked', 'active', 'completed', 'cancelled', 'no_show')),
    simulated INTEGER NOT NULL DEFAULT 0,
    CHECK(ends > starts)
) STRICT;
CREATE TABLE IF NOT EXISTS session(
    id INTEGER PRIMARY KEY,
    plate TEXT NOT NULL,
    spot_id TEXT NOT NULL REFERENCES spot(id),
    reservation_id INTEGER REFERENCES reservation(id),
    entered TEXT NOT NULL,
    exited TEXT,
    delta_minutes INTEGER,           -- actual minus booked arrival; NULL for walk-ins
    fee INTEGER,                     -- tetri
    simulated INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS one_car_per_spot ON session(spot_id) WHERE exited IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS one_spot_per_car ON session(plate) WHERE exited IS NULL;
CREATE INDEX IF NOT EXISTS session_exited ON session(exited);
CREATE TABLE IF NOT EXISTS tariff(   -- a band runs until the next band starts, so there are no gaps
    start_hour INTEGER PRIMARY KEY CHECK(start_hour BETWEEN 0 AND 23),
    price INTEGER NOT NULL CHECK(price >= 0),          -- tetri per hour
    vip_price INTEGER NOT NULL CHECK(vip_price >= 0)
) STRICT;
"""


def connect(path) -> sqlite3.Connection:
    con = sqlite3.connect(path, autocommit=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    return con


@contextmanager
def write(con):
    """Take the write lock before reading, so two requests cannot claim the same bay."""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def now() -> datetime:
    return datetime.now(TBILISI).replace(tzinfo=None, second=0, microsecond=0)


def text(moment: datetime) -> str:
    return moment.isoformat(timespec="minutes")
