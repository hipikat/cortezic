"""Local participants and their optional introductions. Callers own the transaction."""

import sqlite3
from dataclasses import dataclass
from importlib.resources import files
from typing import Literal

_SCHEMA = files("cortez").joinpath("profile.sql").read_text(encoding="utf-8")
type Kind = Literal["human", "agent"]


@dataclass(frozen=True, slots=True)
class Participant:
    id: str
    kind: Kind


@dataclass(frozen=True, slots=True)
class Profile:
    participant_id: str
    name: str | None = None
    address: str | None = None
    pronouns: str | None = None
    introduction: str | None = None


def create_participant(db: sqlite3.Connection, *, kind: Kind) -> Participant:
    """Register a human or agent without requiring a profile."""
    db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_FKEY, True)
    # executescript() can implicitly commit a caller's pending work.
    statement = ""
    for line in _SCHEMA.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""

    row = db.execute(
        "INSERT INTO participant (kind) VALUES (?) RETURNING id, kind", (kind,)
    ).fetchone()
    return Participant(*row)


def get_participant(db: sqlite3.Connection, participant_id: str) -> Participant | None:
    row = db.execute(
        "SELECT id, kind FROM participant WHERE id = ?", (participant_id,)
    ).fetchone()
    return Participant(*row) if row is not None else None


def create_profile(
    db: sqlite3.Connection,
    *,
    participant_id: str,
    name: str | None = None,
    address: str | None = None,
    pronouns: str | None = None,
    introduction: str | None = None,
) -> Profile:
    """Add the first introduction for an existing participant."""
    for value in (address, pronouns, introduction):
        if value is not None and (not value.strip() or "\0" in value):
            raise ValueError("Profile fields cannot be blank or contain NUL")
    # Unlike PRAGMA foreign_keys this works inside a caller's transaction.
    db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_FKEY, True)
    row = db.execute(
        "INSERT INTO profile (participant_id, name, address, pronouns, introduction) "
        "VALUES (?, ?, ?, ?, ?) RETURNING participant_id, name, address, pronouns, introduction",
        (participant_id, name, address, pronouns, introduction),
    ).fetchone()
    return Profile(*row)


def get_profile(db: sqlite3.Connection, participant_id: str) -> Profile | None:
    """Look up an exact ID in an initialised database without writing to it."""
    row = db.execute(
        "SELECT participant_id, name, address, pronouns, introduction FROM profile WHERE participant_id = ?",
        (participant_id,),
    ).fetchone()
    return Profile(*row) if row is not None else None
