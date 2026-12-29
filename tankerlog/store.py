"""SQLite store for thinned tanker positions."""

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS days (day TEXT PRIMARY KEY, positions INTEGER, tankers INTEGER);
CREATE TABLE IF NOT EXISTS ships (
    mmsi INTEGER, day TEXT, imo INTEGER, name TEXT, callsign TEXT, cargo TEXT,
    length REAL, width REAL, PRIMARY KEY (mmsi, day));
CREATE TABLE IF NOT EXISTS positions (
    mmsi INTEGER, ts INTEGER, lat REAL, lon REAL, sog REAL, heading REAL, status TEXT,
    draught REAL, destination TEXT, PRIMARY KEY (mmsi, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS looks (
    mmsi INTEGER, ts INTEGER, scene TEXT, lat REAL, lon REAL, sog REAL,
    length REAL, width REAL, red REAL, green REAL, blue REAL, PRIMARY KEY (mmsi, scene));
"""


def connect(path):
    db = sqlite3.connect(path, timeout=300)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db
