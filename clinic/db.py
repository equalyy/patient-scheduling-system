"""Dates are naive wall times in Europe/Moscow everywhere, including SQLite."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import current_app, g

MOSCOW = ZoneInfo("Europe/Moscow")
sqlite3.register_adapter(date, date.isoformat)
sqlite3.register_adapter(datetime, lambda d: d.isoformat(" "))
sqlite3.register_converter("DAY", lambda b: date.fromisoformat(b.decode()))
sqlite3.register_converter("STAMP", lambda b: datetime.fromisoformat(b.decode()))


def now():
    return current_app.config["CLOCK"]()


def local_clock():
    return datetime.now(MOSCOW).replace(tzinfo=None, microsecond=0)


class Invalid(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def connection():
    if "db" not in g:
        db = sqlite3.connect(
            current_app.config["DATABASE"],
            timeout=15,
            isolation_level=None,
            detect_types=sqlite3.PARSE_DECLTYPES,
        )
        db.row_factory = lambda cur, row: dict(zip((c[0] for c in cur.description), row))
        db.execute("PRAGMA foreign_keys=ON")
        g.db = db
    return g.db


def initialize():
    connection().executescript(Path(__file__).with_name("schema.sql").read_text("utf8"))


def close(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def write():
    db = connection()
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield


def execute(sql, *args):
    return connection().execute(sql, args)


def one(sql, *args):
    return execute(sql, *args).fetchone()


def rows(sql, *args):
    return execute(sql, *args).fetchall()


def get(table, key, field="id"):
    if table not in {
        "doctors",
        "patients",
        "services",
        "shifts",
        "visits",
        "lessons",
        "manual_lessons",
    }:
        raise ValueError("Неизвестный справочник")
    item = one(f"SELECT * FROM {table} WHERE id=?", key)
    if not item:
        raise Invalid(field, "Объект не найден. Обновите страницу.")
    return item


def audit(kind, target, action, previous=None, current=None, at=None):
    def encode(data):
        return json.dumps(data or {}, default=str, ensure_ascii=False, sort_keys=True)

    execute(
        """INSERT INTO history(at,kind,target,action,previous,current)
               VALUES (?,?,?,?,?,?)""",
        at or now(),
        kind,
        target,
        action,
        encode(previous),
        encode(current),
    )
