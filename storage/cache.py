from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class RawPageRecord:
    fetch_key: str
    original_url: str
    source: str
    bank_hint: Optional[str]
    query_tag: Optional[str]
    wayback_timestamp: Optional[str]
    wayback_digest: Optional[str]
    status_code: Optional[int]
    raw_html: Optional[str]
    fetched_at: str
    error: Optional[str] = None


@dataclass
class CdxRecord:
    original_url: str
    timestamp: str
    digest: str
    mimetype: str
    statuscode: str
    domain: str
    query_tag: str


class RawCache:
    """SQLite-backed raw HTML & Wayback CDX cache for resumable scraping."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA synchronous=NORMAL;")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS raw_pages (
                fetch_key TEXT PRIMARY KEY,
                original_url TEXT NOT NULL,
                source TEXT NOT NULL,
                bank_hint TEXT,
                query_tag TEXT,
                wayback_timestamp TEXT,
                wayback_digest TEXT,
                status_code INTEGER,
                raw_html TEXT,
                fetched_at TEXT NOT NULL,
                error TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_raw_pages_source ON raw_pages(source);
            CREATE INDEX IF NOT EXISTS idx_raw_pages_digest ON raw_pages(wayback_digest);
            CREATE INDEX IF NOT EXISTS idx_raw_pages_url ON raw_pages(original_url);

            CREATE TABLE IF NOT EXISTS cdx_index (
                cdx_key TEXT PRIMARY KEY,
                original_url TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                digest TEXT NOT NULL,
                mimetype TEXT,
                statuscode TEXT,
                domain TEXT,
                query_tag TEXT,
                discovered_at TEXT NOT NULL,
                fetched INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_cdx_fetched ON cdx_index(fetched, domain);
            CREATE INDEX IF NOT EXISTS idx_cdx_digest ON cdx_index(digest);

            CREATE TABLE IF NOT EXISTS scrape_checkpoints (
                run_scope TEXT NOT NULL,
                task_key TEXT NOT NULL,
                status TEXT NOT NULL,
                items_found INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (run_scope, task_key)
            );
            """
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "RawCache":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def has_fetch_key(self, fetch_key: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM raw_pages WHERE fetch_key = ? AND error IS NULL AND raw_html IS NOT NULL",
            (fetch_key,),
        ).fetchone()
        return row is not None

    def has_digest(self, digest: str) -> bool:
        if not digest:
            return False
        row = self.conn.execute(
            "SELECT 1 FROM raw_pages WHERE wayback_digest = ? AND error IS NULL AND raw_html IS NOT NULL",
            (digest,),
        ).fetchone()
        return row is not None

    def save_page(self, record: RawPageRecord) -> None:
        self.conn.execute(
            """
            INSERT INTO raw_pages (
                fetch_key, original_url, source, bank_hint, query_tag,
                wayback_timestamp, wayback_digest, status_code, raw_html,
                fetched_at, error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(fetch_key) DO UPDATE SET
                status_code = excluded.status_code,
                raw_html = COALESCE(excluded.raw_html, raw_pages.raw_html),
                fetched_at = excluded.fetched_at,
                error = excluded.error
            """,
            (
                record.fetch_key,
                record.original_url,
                record.source,
                record.bank_hint,
                record.query_tag,
                record.wayback_timestamp,
                record.wayback_digest,
                record.status_code,
                record.raw_html,
                record.fetched_at,
                record.error,
            ),
        )
        self.conn.commit()

    def add_cdx_records(self, records: Iterable[CdxRecord]) -> int:
        now = utc_now_iso()
        inserted = 0
        for rec in records:
            cdx_key = f"{rec.timestamp}:{rec.original_url}"
            cur = self.conn.execute(
                """
                INSERT OR IGNORE INTO cdx_index (
                    cdx_key, original_url, timestamp, digest, mimetype,
                    statuscode, domain, query_tag, discovered_at, fetched
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    cdx_key,
                    rec.original_url,
                    rec.timestamp,
                    rec.digest,
                    rec.mimetype,
                    rec.statuscode,
                    rec.domain,
                    rec.query_tag,
                    now,
                ),
            )
            inserted += cur.rowcount
        self.conn.commit()
        return inserted

    # A job-detail path is what actually yields a posting. Archive queues are
    # dominated by the same career *homepage* captured hundreds of times, so a
    # plain timestamp sweep spends most of its budget re-downloading one page.
    _JOB_PATH_SQL = """(
        original_url LIKE '%job%' OR original_url LIKE '%tuyen-dung%'
        OR original_url LIKE '%tuyendung/%' OR original_url LIKE '%viec-lam%'
        OR original_url LIKE '%career%' OR original_url LIKE '%vacanc%'
        OR original_url LIKE '%position%' OR original_url LIKE '%recruit%'
        OR original_url LIKE '%detail%'
    )"""
    _ASSET_SQL = """(
        original_url NOT LIKE '%.png' AND original_url NOT LIKE '%.jpg'
        AND original_url NOT LIKE '%.jpeg' AND original_url NOT LIKE '%.gif'
        AND original_url NOT LIKE '%.css' AND original_url NOT LIKE '%.js'
        AND original_url NOT LIKE '%.ico' AND original_url NOT LIKE '%.svg'
        AND original_url NOT LIKE '%.woff' AND original_url NOT LIKE '%.woff2'
        AND original_url NOT LIKE '%.pdf' AND original_url NOT LIKE '%.zip'
        AND original_url NOT LIKE '%.json' AND original_url NOT LIKE '%.xml'
    )"""

    def iter_pending_cdx(
        self,
        limit: Optional[int] = None,
        domain: Optional[str] = None,
        job_paths_only: bool = False,
        distinct_urls: bool = False,
    ) -> Iterator[sqlite3.Row]:
        """Yield unfetched CDX rows.

        `job_paths_only` keeps only URLs whose path looks like a posting (and drops
        static assets). `distinct_urls` collapses an URL captured many times down to
        its earliest capture, which is the one most likely to still show the posting
        body rather than a later "position closed" page.
        """
        if distinct_urls:
            sql = (
                "SELECT * FROM cdx_index WHERE fetched = 0 AND cdx_key IN ("
                " SELECT cdx_key FROM cdx_index WHERE fetched = 0"
            )
            params: list[object] = []
            if domain:
                sql += " AND domain = ?"
                params.append(domain)
            if job_paths_only:
                sql += f" AND {self._JOB_PATH_SQL} AND {self._ASSET_SQL}"
            sql += " GROUP BY original_url HAVING timestamp = MIN(timestamp))"
            sql += " ORDER BY timestamp ASC"
            if limit is not None:
                sql += " LIMIT ?"
                params.append(limit)
            for row in self.conn.execute(sql, params).fetchall():
                yield row
            return

        sql = "SELECT * FROM cdx_index WHERE fetched = 0"
        params = []
        if domain:
            sql += " AND domain = ?"
            params.append(domain)
        if job_paths_only:
            sql += f" AND {self._JOB_PATH_SQL} AND {self._ASSET_SQL}"
        sql += " ORDER BY timestamp DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        for row in rows:
            yield row

    def mark_cdx_fetched(self, cdx_key: str) -> None:
        self.conn.execute("UPDATE cdx_index SET fetched = 1 WHERE cdx_key = ?", (cdx_key,))
        self.conn.commit()

    def iter_raw_pages(self, only_ok: bool = True) -> Iterator[RawPageRecord]:
        sql = "SELECT * FROM raw_pages"
        if only_ok:
            sql += " WHERE error IS NULL AND raw_html IS NOT NULL AND length(raw_html) > 100"
        cur = self.conn.execute(sql)
        for row in cur:
            yield RawPageRecord(
                fetch_key=row["fetch_key"],
                original_url=row["original_url"],
                source=row["source"],
                bank_hint=row["bank_hint"],
                query_tag=row["query_tag"],
                wayback_timestamp=row["wayback_timestamp"],
                wayback_digest=row["wayback_digest"],
                status_code=row["status_code"],
                raw_html=row["raw_html"],
                fetched_at=row["fetched_at"],
                error=row["error"],
            )

    def get_stats(self) -> dict[str, object]:
        total_pages = self.conn.execute("SELECT COUNT(*) FROM raw_pages").fetchone()[0]
        ok_pages = self.conn.execute(
            "SELECT COUNT(*) FROM raw_pages WHERE error IS NULL AND raw_html IS NOT NULL"
        ).fetchone()[0]
        err_pages = self.conn.execute("SELECT COUNT(*) FROM raw_pages WHERE error IS NOT NULL").fetchone()[0]
        by_source = self.conn.execute(
            """
            SELECT source,
                   COUNT(*) AS total,
                   SUM(CASE WHEN error IS NULL AND raw_html IS NOT NULL THEN 1 ELSE 0 END) AS ok
            FROM raw_pages
            GROUP BY source
            """
        ).fetchall()
        cdx_total = self.conn.execute("SELECT COUNT(*) FROM cdx_index").fetchone()[0]
        cdx_pending = self.conn.execute("SELECT COUNT(*) FROM cdx_index WHERE fetched = 0").fetchone()[0]
        return {
            "total_pages": total_pages,
            "ok_pages": ok_pages,
            "error_pages": err_pages,
            "by_source": [dict(r) for r in by_source],
            "cdx_total": cdx_total,
            "cdx_pending": cdx_pending,
        }

    def get_counts_by_bank_hint(self) -> dict[str, int]:
        rows = self.conn.execute(
            """
            SELECT bank_hint, COUNT(*) AS cnt
            FROM raw_pages
            WHERE error IS NULL AND raw_html IS NOT NULL AND bank_hint IS NOT NULL
            GROUP BY bank_hint
            """
        ).fetchall()
        return {str(r["bank_hint"]): int(r["cnt"]) for r in rows}

    def is_task_done(self, run_scope: str, task_key: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM scrape_checkpoints WHERE run_scope = ? AND task_key = ? AND status = 'done'",
            (run_scope, task_key),
        ).fetchone()
        return row is not None

    def mark_task_done(self, run_scope: str, task_key: str, items_found: int = 0) -> None:
        self.conn.execute(
            """
            INSERT INTO scrape_checkpoints (run_scope, task_key, status, items_found, updated_at)
            VALUES (?, ?, 'done', ?, ?)
            ON CONFLICT(run_scope, task_key) DO UPDATE SET
                status = 'done',
                items_found = excluded.items_found,
                updated_at = excluded.updated_at
            """,
            (run_scope, task_key, items_found, utc_now_iso()),
        )
        self.conn.commit()

    def get_checkpoint_summary(self, run_scope: str = "live") -> dict[str, int]:
        row = self.conn.execute(
            """
            SELECT COUNT(*) AS done_tasks, COALESCE(SUM(items_found), 0) AS total_items
            FROM scrape_checkpoints
            WHERE run_scope = ? AND status = 'done'
            """,
            (run_scope,),
        ).fetchone()
        return {
            "done_tasks": int(row["done_tasks"]) if row else 0,
            "total_items": int(row["total_items"]) if row else 0,
        }

    def reset_checkpoints(
        self, run_scope: Optional[str] = None, reset_cdx_pending: bool = False
    ) -> int:
        if run_scope:
            cur = self.conn.execute(
                "DELETE FROM scrape_checkpoints WHERE run_scope = ?", (run_scope,)
            )
        else:
            cur = self.conn.execute("DELETE FROM scrape_checkpoints")
        deleted = cur.rowcount
        if reset_cdx_pending:
            self.conn.execute("UPDATE cdx_index SET fetched = 0")
        self.conn.commit()
        return deleted

    def clear_all_data(self) -> None:
        self.conn.execute("DELETE FROM raw_pages")
        self.conn.execute("DELETE FROM cdx_index")
        self.conn.execute("DELETE FROM scrape_checkpoints")
        self.conn.commit()
        self.conn.execute("VACUUM")
