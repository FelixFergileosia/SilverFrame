import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

TERMINAL = {"succeeded", "partial", "failed", "cancelled"}
ACTIVE = {"queued", "running", "stalled"}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


@dataclass
class Job:
    id: str
    tool: str
    work_dir: str | None
    state: str
    params: dict
    result: dict | None
    progress_n: int
    progress_total: int
    attempts: int
    last_progress_at: str | None
    error: str | None
    created_at: str
    updated_at: str


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._migrate()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _migrate(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                tool TEXT NOT NULL,
                work_dir TEXT,
                state TEXT NOT NULL,
                params_json TEXT NOT NULL,
                result_json TEXT,
                progress_n INTEGER NOT NULL DEFAULT 0,
                progress_total INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_progress_at TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tts_attempts (
                id INTEGER PRIMARY KEY,
                at TEXT NOT NULL,
                job_id TEXT NOT NULL,
                clip TEXT NOT NULL,
                words INTEGER NOT NULL,
                voice TEXT NOT NULL,
                secs REAL NOT NULL,
                exit_code TEXT NOT NULL,
                outcome TEXT NOT NULL,
                error_class TEXT NOT NULL,
                error_line TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS tts_attempts_at ON tts_attempts(at);
            CREATE INDEX IF NOT EXISTS tts_attempts_voice ON tts_attempts(voice);
            CREATE INDEX IF NOT EXISTS tts_attempts_job ON tts_attempts(job_id);
            CREATE TABLE IF NOT EXISTS cache_entries (
                kind TEXT NOT NULL,
                hash TEXT NOT NULL,
                path TEXT NOT NULL,
                bytes INTEGER NOT NULL,
                last_used_at TEXT NOT NULL,
                PRIMARY KEY (kind, hash)
            );
            CREATE TABLE IF NOT EXISTS render_manifests (
                work_dir TEXT NOT NULL,
                fps INTEGER NOT NULL,
                chunks_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (work_dir, fps)
            );
        """)
        self._conn.commit()

    def _job(self, row: sqlite3.Row) -> Job:
        return Job(
            id=row["id"],
            tool=row["tool"],
            work_dir=row["work_dir"],
            state=row["state"],
            params=json.loads(row["params_json"]),
            result=json.loads(row["result_json"]) if row["result_json"] else None,
            progress_n=row["progress_n"],
            progress_total=row["progress_total"],
            attempts=row["attempts"],
            last_progress_at=row["last_progress_at"],
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job(row) if row else None

    def create(self, job_id: str, tool: str, work_dir: str | None, params: dict) -> Job:
        now = utcnow()
        with self._lock:
            try:
                self._conn.execute(
                    """INSERT INTO jobs
                       (id, tool, work_dir, state, params_json, progress_n, progress_total,
                        attempts, last_progress_at, created_at, updated_at)
                       VALUES (?, ?, ?, 'queued', ?, 0, 0, 0, ?, ?, ?)""",
                    (job_id, tool, work_dir, json.dumps(params, ensure_ascii=False), now, now, now),
                )
                self._conn.commit()
            except sqlite3.IntegrityError:
                pass
        job = self.get(job_id)
        if job is None:
            raise RuntimeError(f"job {job_id} missing after insert")
        return job

    def requeue(self, job_id: str) -> None:
        now = utcnow()
        with self._lock:
            self._conn.execute(
                """UPDATE jobs SET state = 'queued', error = NULL, updated_at = ?, last_progress_at = ?
                   WHERE id = ? AND state IN ('partial', 'failed', 'cancelled')""",
                (now, now, job_id),
            )
            self._conn.commit()

    def requeue_interrupted(self) -> int:
        now = utcnow()
        with self._lock:
            cur = self._conn.execute(
                """UPDATE jobs SET state = 'queued', updated_at = ?
                   WHERE state IN ('running', 'stalled')""",
                (now,),
            )
            self._conn.commit()
            return cur.rowcount

    def claim_next(self, tools: tuple[str, ...] | None = None) -> Job | None:
        """Oldest queued job, limited to `tools` when a lane asks."""
        now = utcnow()
        sql = "SELECT id FROM jobs WHERE state = 'queued'"
        args: list = []
        if tools:
            sql += f" AND tool IN ({','.join('?' for _ in tools)})"
            args.extend(tools)
        sql += " ORDER BY created_at LIMIT 1"
        with self._lock:
            row = self._conn.execute(sql, args).fetchone()
            if row is None:
                return None
            cur = self._conn.execute(
                """UPDATE jobs SET state = 'running', updated_at = ?, last_progress_at = ?
                   WHERE id = ? AND state = 'queued'""",
                (now, now, row["id"]),
            )
            self._conn.commit()
            if cur.rowcount != 1:
                return None
            loaded = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (row["id"],)).fetchone()
        return self._job(loaded)

    def touch(self, job_id: str, progress_n: int | None = None, error: str | None = None) -> None:
        now = utcnow()
        with self._lock:
            if progress_n is None:
                self._conn.execute(
                    "UPDATE jobs SET last_progress_at = ?, updated_at = ? WHERE id = ? AND state != 'cancelled'",
                    (now, now, job_id),
                )
            else:
                self._conn.execute(
                    """UPDATE jobs SET progress_n = ?, last_progress_at = ?, updated_at = ?, error = ?
                       WHERE id = ? AND state != 'cancelled'""",
                    (progress_n, now, now, error, job_id),
                )
            self._conn.commit()

    def resume(self, job_id: str) -> None:
        now = utcnow()
        with self._lock:
            self._conn.execute(
                """UPDATE jobs SET state = 'running', updated_at = ?, last_progress_at = ?
                   WHERE id = ? AND state IN ('running', 'stalled')""",
                (now, now, job_id),
            )
            self._conn.commit()

    def mark_running(self, job_id: str, total: int) -> None:
        now = utcnow()
        with self._lock:
            self._conn.execute(
                """UPDATE jobs SET state = 'running', progress_total = ?, progress_n = 0,
                          last_progress_at = ?, updated_at = ?, error = NULL
                   WHERE id = ? AND state != 'cancelled'""",
                (total, now, now, job_id),
            )
            self._conn.commit()

    def mark_stalled(self, job_id: str) -> None:
        now = utcnow()
        with self._lock:
            self._conn.execute(
                """UPDATE jobs SET state = 'stalled', error = 'timeout', updated_at = ?
                   WHERE id = ? AND state = 'running'""",
                (now, job_id),
            )
            self._conn.commit()

    def finish(self, job_id: str, state: str, result: dict | None = None, error: str | None = None) -> Job | None:
        now = utcnow()
        with self._lock:
            current = self._conn.execute("SELECT state FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if current is None:
                return None
            if current["state"] == "cancelled" and state != "cancelled":
                loaded = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
                return self._job(loaded)
            self._conn.execute(
                """UPDATE jobs SET state = ?, result_json = ?, error = ?, updated_at = ?, last_progress_at = ?
                   WHERE id = ?""",
                (state, json.dumps(result, ensure_ascii=False) if result is not None else None, error, now, now, job_id),
            )
            self._conn.commit()
            loaded = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job(loaded)

    def add_attempt(self, job_id: str, clip: str, words: int, voice: str, secs: float,
                    exit_code: str, outcome: str, error_class: str, error_line: str) -> None:
        now = utcnow()
        with self._lock:
            self._conn.execute(
                """INSERT INTO tts_attempts
                   (at, job_id, clip, words, voice, secs, exit_code, outcome, error_class, error_line)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (now, job_id, clip, words, voice, secs, exit_code, outcome, error_class, error_line),
            )
            self._conn.execute(
                "UPDATE jobs SET attempts = attempts + 1, updated_at = ? WHERE id = ?",
                (now, job_id),
            )
            self._conn.commit()

    def import_attempts_tsv(self, path: Path, voice: str = "") -> int:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        rows = []
        for line in lines[1:]:
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) < 9:
                continue
            clock, _round, clip, words, secs, exit_code, outcome, error_class, error_line = parts[:9]
            rows.append((clock, "imported", clip, int(words), voice, float(secs), exit_code, outcome, error_class, error_line[:200]))
        with self._lock:
            self._conn.executemany(
                """INSERT INTO tts_attempts
                   (at, job_id, clip, words, voice, secs, exit_code, outcome, error_class, error_line)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
            self._conn.commit()
        return len(rows)

    def list_jobs(self, work_dir: str | None = None, state: str | None = None, limit: int = 50) -> list[Job]:
        sql = "SELECT * FROM jobs WHERE 1 = 1"
        args: list = []
        if work_dir:
            sql += " AND work_dir = ?"
            args.append(work_dir)
        if state:
            sql += " AND state = ?"
            args.append(state)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [self._job(row) for row in rows]

    def queue_depth(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT tool, COUNT(*) AS n FROM jobs WHERE state IN ('queued', 'running', 'stalled') GROUP BY tool"
            ).fetchall()
        return {row["tool"]: row["n"] for row in rows}

    def running_jobs(self) -> list[Job]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM jobs WHERE state = 'running'").fetchall()
        return [self._job(row) for row in rows]

    def failure_report(self, since: str | None = None, voice: str | None = None) -> dict:
        sql = "SELECT at, voice, secs, outcome, error_class FROM tts_attempts WHERE 1 = 1"
        args: list = []
        if since:
            sql += " AND at >= ?"
            args.append(since)
        if voice:
            sql += " AND voice = ?"
            args.append(voice)
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        by_class: dict[str, dict] = {}
        by_hour: dict[str, int] = {}
        ok = fail = 0
        ok_secs = fail_secs = 0.0
        for row in rows:
            hour = row["at"][11:13] if len(row["at"]) >= 13 else "?"
            by_hour[hour] = by_hour.get(hour, 0) + 1
            bucket = by_class.setdefault(row["error_class"], {"count": 0, "secs": 0.0})
            bucket["count"] += 1
            bucket["secs"] = round(bucket["secs"] + row["secs"], 3)
            if row["outcome"] == "ok":
                ok += 1
                ok_secs += row["secs"]
            else:
                fail += 1
                fail_secs += row["secs"]
        return {
            "attempts": ok + fail,
            "ok": ok,
            "fail": fail,
            "ok_secs": round(ok_secs, 3),
            "fail_secs": round(fail_secs, 3),
            "by_class": by_class,
            "by_hour": by_hour,
        }

    def cache_upsert(self, kind: str, digest: str, path: str, size: int) -> None:
        now = utcnow()
        with self._lock:
            self._conn.execute(
                """INSERT INTO cache_entries (kind, hash, path, bytes, last_used_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(kind, hash) DO UPDATE SET
                     path = excluded.path, bytes = excluded.bytes, last_used_at = excluded.last_used_at""",
                (kind, digest, path, size, now),
            )
            self._conn.commit()

    def cache_touch(self, kind: str, digest: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE cache_entries SET last_used_at = ? WHERE kind = ? AND hash = ?",
                (utcnow(), kind, digest),
            )
            self._conn.commit()

    def cache_stats(self) -> dict:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS entries, COALESCE(SUM(bytes), 0) AS bytes FROM cache_entries"
            ).fetchone()
        return {"entries": row["entries"], "bytes": row["bytes"]}

    def cache_oldest(self) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(
                "SELECT kind, hash, path, bytes FROM cache_entries ORDER BY last_used_at LIMIT 1"
            ).fetchone()

    def cache_delete(self, kind: str, digest: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM cache_entries WHERE kind = ? AND hash = ?", (kind, digest))
            self._conn.commit()

    def save_manifest(self, work_dir: str, fps: int, chunks: list[dict]) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO render_manifests (work_dir, fps, chunks_json, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(work_dir, fps) DO UPDATE SET
                     chunks_json = excluded.chunks_json, updated_at = excluded.updated_at""",
                (work_dir, fps, json.dumps(chunks), utcnow()),
            )
            self._conn.commit()

    def load_manifest(self, work_dir: str, fps: int) -> list[dict] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT chunks_json FROM render_manifests WHERE work_dir = ? AND fps = ?",
                (work_dir, fps),
            ).fetchone()
        return json.loads(row["chunks_json"]) if row else None


def parse_since(value: str | None) -> str | None:
    if not value:
        return None
    if value.endswith("h") and value[:-1].replace(".", "", 1).isdigit():
        return (datetime.now(timezone.utc) - timedelta(hours=float(value[:-1]))).isoformat()
    if value.endswith("d") and value[:-1].replace(".", "", 1).isdigit():
        return (datetime.now(timezone.utc) - timedelta(days=float(value[:-1]))).isoformat()
    return value
