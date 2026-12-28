"""Single-worker SQLite inbox and outbox. Event times are epoch milliseconds. Frame offsets are seconds."""

import sqlite3
from pathlib import Path
from typing import NamedTuple

OVERLAP = 120_000
MAX_AGE = 900_000
RETENTION = 7 * 86_400_000
GROUP_WINDOW = 30_000
DELAYS = (15_000, 60_000, 180_000)


class Job(NamedTuple):
    id: str
    camera: str
    ts: int


class Alert(NamedTuple):
    id: int
    cameras: tuple[str, ...]
    ts: int


class Store:
    """One process owns this file. Opening it recovers interrupted deliveries."""

    def __init__(self, path: Path, now: int):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS checkpoint (
                id INTEGER PRIMARY KEY, started INTEGER, through INTEGER);
            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY, camera TEXT, ts INTEGER, alert INTEGER,
                status TEXT DEFAULT 'pending', due INTEGER DEFAULT 0, retries INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY, scope TEXT, ts INTEGER, due INTEGER,
                status TEXT DEFAULT 'queued', retries INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS pending ON events(status, ts);
            CREATE INDEX IF NOT EXISTS membership ON events(alert);
        """)
        # Additive migration also covers existing event queues. Older workers can
        # still use their explicit column lists if the release is rolled back.
        if "preview_second" not in {
            row[1] for row in self.db.execute("PRAGMA table_info(events)")
        }:
            self.db.execute("ALTER TABLE events ADD COLUMN preview_second REAL")
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO checkpoint VALUES (1,?,?)", (now, now)
            )
            # A crash between sending and recording the reply cannot be replayed safely.
            self.db.execute(
                "UPDATE alerts SET status='uncertain' WHERE status='sending'"
            )

    def close(self):
        self.db.close()

    def start(self, now: int) -> int:
        # Overlap catches late entries. The install time fences off historical footage.
        # Bound long outages too, even if this process was only suspended.
        start, end = self.db.execute(
            "SELECT started, through FROM checkpoint"
        ).fetchone()
        return max(start, end - OVERLAP, now - MAX_AGE)

    def ingest(self, events, end_ms: int):
        """Commit the poll watermark only after every page has been consumed."""
        events = list(events)
        start = self.start(end_ms)
        with self.db:
            # Signed links are short-lived credentials. Persist only lookup metadata.
            self.db.executemany(
                "INSERT OR IGNORE INTO events(id,camera,ts,due) VALUES (?,?,?,?)",
                # Wyze can publish the thumbnail before uploading the video.
                (
                    (e.id, e.camera, e.ts, 0 if e.url else e.ts + 90_000)
                    for e in events
                    if start <= e.ts <= end_ms
                ),
            )
            self.db.executemany(
                "UPDATE events SET due=0 WHERE id=? AND status='pending' AND retries=0 AND due>0",
                ((e.id,) for e in events if e.url),
            )
            self.db.execute("UPDATE checkpoint SET through=max(through,?)", (end_ms,))
            self.db.execute("DELETE FROM events WHERE ts < ?", (end_ms - RETENTION,))
            self.db.execute(
                "DELETE FROM alerts WHERE ts < ? AND NOT EXISTS (SELECT 1 FROM events WHERE alert=alerts.id)",
                (end_ms - RETENTION,),
            )

    def pending(self, now: int) -> Job | None:
        with self.db:
            self.db.execute(
                "UPDATE events SET status='stale' WHERE status='pending' AND ts < ?",
                (now - MAX_AGE,),
            )
            row = self.db.execute(
                "SELECT id,camera,ts FROM events WHERE status='pending' AND due<=? "
                "ORDER BY ts LIMIT 1",
                (now,),
            ).fetchone()
        return Job(*row) if row else None

    def resolve(
        self,
        job: Job,
        outcome: str,
        now: int,
        group: str | None = None,
        second: float | None = None,
    ) -> int | None:
        # Commit the verdict and outbox membership together, including on replay.
        with self.db:
            changed = self.db.execute(
                "UPDATE events SET status=? WHERE id=? AND status='pending'",
                (outcome, job.id),
            )
            if changed.rowcount and outcome == "person":
                alert = self._group(job.ts, group, now)
                # Keep only the selected offset. A retry can fetch the matching
                # clip without storing the JPEG or rerunning the reviewer.
                self.db.execute(
                    "UPDATE events SET alert=?, preview_second=? WHERE id=?",
                    (alert, second, job.id),
                )
                return alert
        return None

    def preview(self, alert: Alert) -> tuple[Job, float] | None:
        # Pick the same camera after restart, even for simultaneous events.
        # Older queued text alerts have no frame offset.
        row = self.db.execute(
            "SELECT id,camera,ts,preview_second FROM events WHERE alert=? "
            "AND preview_second IS NOT NULL ORDER BY ts,id LIMIT 1",
            (alert.id,),
        ).fetchone()
        return (Job(*row[:3]), row[3]) if row else None

    def _group(self, ts, scope, now):
        # A NULL scope never matches, so indoor events always get their own alert.
        row = self.db.execute(
            "SELECT id FROM alerts WHERE scope=? AND status='queued' AND retries=0 "
            "AND ts BETWEEN ? AND ? "
            "AND (SELECT max(ts) FROM events WHERE alert=alerts.id)<=? "
            "ORDER BY ts LIMIT 1",
            (scope, ts - GROUP_WINDOW, ts + GROUP_WINDOW, ts + GROUP_WINDOW),
        ).fetchone()
        if row:
            # Late arrivals can move the first timestamp back. The max() guard
            # keeps chained overlaps from extending the incident past 30 seconds.
            self.db.execute("UPDATE alerts SET ts=min(ts,?) WHERE id=?", (ts, row[0]))
            return row[0]
        # Anchor the send deadline once, even if more cameras report motion.
        due = now + GROUP_WINDOW if scope else now
        return self.db.execute(
            "INSERT INTO alerts(scope,ts,due) VALUES (?,?,?)", (scope, ts, due)
        ).lastrowid

    def due(self, now: int, *, claim=True) -> Alert | None:
        with self.db:
            self.db.execute(
                "UPDATE alerts SET status='stale' WHERE status='queued' AND ts < ?",
                (now - MAX_AGE,),
            )
            row = self.db.execute(
                "SELECT id,ts FROM alerts WHERE status='queued' AND due<=? ORDER BY ts LIMIT 1",
                (now,),
            ).fetchone()
            if not row:
                return None
            ident, ts = row
            # Recovery can block on video retrieval. Leave it queued until
            # the single worker is ready to contact Telegram.
            if claim:
                self.db.execute(
                    "UPDATE alerts SET status='sending' WHERE id=?", (ident,)
                )
            names = self.db.execute(
                "SELECT DISTINCT camera FROM events WHERE alert=? ORDER BY camera",
                (ident,),
            )
            return Alert(ident, tuple(name for (name,) in names), ts)

    def claim(self, alert: Alert, now: int) -> bool:
        with self.db:
            return bool(
                self.db.execute(
                    "UPDATE alerts SET status='sending' WHERE id=? AND status='queued' AND ts>=?",
                    (alert.id, now - MAX_AGE),
                ).rowcount
            )

    def sent(self, alert: Alert, now: int):
        with self.db:
            self.db.execute(
                "UPDATE alerts SET status='sent',due=? WHERE id=?", (now, alert.id)
            )

    def uncertain(self, alert: Alert, now: int):
        with self.db:
            self.db.execute(
                "UPDATE alerts SET status='uncertain',due=? WHERE id=?", (now, alert.id)
            )

    def retry(self, item: Job | Alert, now: int) -> bool:
        """Retry only definite failures. Exhausted work remains visible for diagnosis."""
        # Table identifiers come only from these constants, never event data.
        table, status = (
            ("events", "pending") if isinstance(item, Job) else ("alerts", "queued")
        )
        with self.db:
            (count,) = self.db.execute(
                f"SELECT retries FROM {table} WHERE id=?", (item.id,)
            ).fetchone()
            if count >= len(DELAYS):
                self.db.execute(
                    f"UPDATE {table} SET status='failed' WHERE id=?", (item.id,)
                )
                return False
            self.db.execute(
                f"UPDATE {table} SET status=?,due=?,retries=retries+1 WHERE id=?",
                (status, now + DELAYS[count], item.id),
            )
            return True
