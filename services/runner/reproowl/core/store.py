"""SQLite: the one memory of builds, runs, checks and issues. Survives the service, the Player and the chat that asked."""

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

SCHEMA = """
create table if not exists builds(id text primary key, project text not null, command text not null, args text not null default '[]',
  fault text not null default '', commit_id text not null default '', dirty integer not null default 0, checksum text not null default '', note text not null default '', created text not null);
create table if not exists runs(id integer primary key autoincrement, request_id text unique, project text not null, build text not null, mode text not null, status text not null,
  reason text not null default '', plan text not null, limits text not null, ai_mode text not null, profile_rev integer not null, parent_issue text, step text not null default '',
  created text not null, started text, ended text, deadline text);
create table if not exists attempts(id integer primary key autoincrement, run integer not null references runs(id), case_id text not null, n integer not null, kind text not null,
  verdict text, reason text not null default '', valid integer not null default 1, folder text not null, started text, ended text, data text not null default '{}');
create table if not exists checks(id integer primary key autoincrement, attempt integer not null references attempts(id), rule text not null, rule_rev integer not null, step integer not null,
  verdict text not null, expected text not null, observed text not null, shot text);
create table if not exists issues(id text primary key, project text not null, case_id text not null, rule text not null, severity text not null, verdict text not null, title text not null,
  signature text not null, status text not null, first_run integer not null, last_run integer not null, build text not null, expected text not null, observed text not null,
  reproduced integer not null default 0, tried integer not null default 0, evidence text not null default '[]', decision text not null default '');
create table if not exists retests(id integer primary key autoincrement, issue text not null, run integer not null, build text not null, outcome text not null, at text not null);
create table if not exists artifacts(id text primary key, run integer not null, attempt integer, kind text not null, path text not null, sha256 text not null, bytes integer not null);
create table if not exists routes(project text not null, build text not null, epoch integer not null default 0, source text not null, action text not null, target text not null, count integer not null, primary key(project, build, epoch, source, action, target));
create table if not exists places(project text not null, key text not null, label text not null, primary key(project, key));
create table if not exists epochs(project text not null, build text not null, epoch integer not null, at text not null, primary key(project, build, epoch));
create table if not exists ai_calls(id integer primary key autoincrement, at text not null, task text not null, run integer, ms integer not null, prompt integer not null default 0, completion integer not null default 0,
  images integer not null default 0, ok integer not null, why text not null default '');
create table if not exists knowledge(project text primary key, data text not null, at text not null);
create table if not exists lessons(id integer primary key autoincrement, project text not null, text text not null, run integer, at text not null, seen integer not null default 1, dropped integer not null default 0);
create table if not exists drafts(id integer primary key autoincrement, project text not null, kind text not null, data text not null, source text not null default '', at text not null, status text not null default 'new', case_id text not null default '');
create table if not exists issue_log(id integer primary key autoincrement, issue text not null, at text not null, who text not null, what text not null, data text not null default '{}');
create table if not exists prefs(project text not null, key text not null, value text not null, primary key(project, key));
create table if not exists cards(id integer primary key autoincrement, project text not null, card text not null, run integer, outcome text not null, note text not null default '', at text not null);
create table if not exists stretches(id integer primary key autoincrement, project text not null, n integer not null, chapter text not null, title text not null, goal text not null, done text not null default '', right text not null default '',
  source text not null default '', status text not null default 'new', times integer not null default 0, run integer, note text not null default '', at text not null);
create table if not exists loops(issue text primary key, project text not null, stage text not null, round integer not null default 1, says text not null default '', session text not null default '',
  run integer, at text not null, data text not null default '{}');
create index if not exists cards_project on cards(project, card);
create index if not exists issue_log_issue on issue_log(issue);
create index if not exists attempts_run on attempts(run);
create index if not exists checks_attempt on checks(attempt);
"""

# Columns that came after the first release: (table, column, definition).
ADDED = (
    ("runs", "goal", "text not null default ''"),
    ("issues", "ai", "text not null default ''"),
    ("issues", "kind", "text not null default 'logic'"),
    ("issues", "spot", "text not null default '{}'"),
    ("issues", "recipe", "text not null default '{}'"),
    ("issues", "repro", "text not null default ''"),
)

LIVE = ("QUEUED", "STARTING", "RUNNING", "RECOVERING")


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def run_name(number: int) -> str:
    return f"r{number}"


def run_number(name: str) -> int:
    if not name.startswith("r") or not name[1:].isdigit():
        raise KeyError(name)
    return int(name[1:])


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma foreign_keys=on")
        self.db.executescript(SCHEMA)
        for table, column, what in ADDED:
            if column not in {r["name"] for r in self.db.execute(f"pragma table_info({table})")}:
                self.db.execute(f"alter table {table} add column {column} {what}")

    def all(self, sql, *args) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def one(self, sql, *args) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def do(self, sql, *args) -> int:
        with self.lock:
            return self.db.execute(sql, args).lastrowid

    def insert(self, table: str, **row) -> int:
        row = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in row.items()}
        return self.do(f"insert into {table}({','.join(row)}) values({','.join('?' * len(row))})", *row.values())

    def update(self, table: str, key, **row):
        row = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in row.items()}
        self.do(f"update {table} set {','.join(k + '=?' for k in row)} where id=?", *row.values(), key)

    def pref(self, project: str, key: str, value=...):
        """One remembered choice of a project. With a value: keeps it (None forgets it)."""
        if value is ...:
            row = self.one("select value from prefs where project=? and key=?", project, key)
            return json.loads(row["value"]) if row else None
        self.do(
            "insert into prefs values(?,?,?) on conflict(project, key) do update set value=excluded.value",
            project,
            key,
            json.dumps(value, ensure_ascii=False),
        )

    def run(self, number: int) -> dict:
        row = self.one("select * from runs where id=?", number)
        if row is None:
            raise KeyError(run_name(number))
        row["plan"], row["limits"], row["goal"] = (
            json.loads(row["plan"]),
            json.loads(row["limits"]),
            json.loads(row["goal"] or "{}"),
        )
        return row

    def epoch(self, project: str, build: str) -> int:
        """Learned routes belong to an epoch. Forgetting them starts a new one; the old stay as history."""
        return self.one("select coalesce(max(epoch), 0) e from epochs where project=? and build=?", project, build)["e"]

    def adopt(self) -> list[int]:
        """After a restart: whatever was on the way did not finish. Queued jobs stay queued."""
        cut = [r["id"] for r in self.all("select id from runs where status in ('STARTING','RUNNING','RECOVERING')")]
        for number in cut:
            self.do(
                "update attempts set verdict='BLOCKED', valid=0, reason='Dịch vụ khởi động lại giữa phiên', ended=? where run=? and verdict is null",
                now(),
                number,
            )
        return cut
