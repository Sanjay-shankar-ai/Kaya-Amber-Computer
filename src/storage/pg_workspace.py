"""PostgreSQL (Supabase) workspace dataset store & normalized tables for Project Alpha."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import mimetypes
import threading
import time
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import utc_now_iso
from src.storage.pg_adapter import PostgresPoolAdapter, is_postgres_dsn

POSTGRES_DATASET_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS project_meta (
    project_id   TEXT PRIMARY KEY,
    project_name TEXT NOT NULL,
    data_json    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_floors (
    floor_id               TEXT PRIMARY KEY,
    floor_number           INTEGER NOT NULL,
    is_roof                INTEGER NOT NULL DEFAULT 0,
    short_label            TEXT NOT NULL,
    name                   TEXT NOT NULL,
    status                 TEXT NOT NULL,
    plain_status           TEXT NOT NULL,
    pct_complete           DOUBLE PRECISION NOT NULL,
    work_done_json         TEXT NOT NULL DEFAULT '[]',
    work_remaining_json    TEXT NOT NULL DEFAULT '[]',
    product_codes_json     TEXT NOT NULL DEFAULT '[]',
    linked_delay_ids_json  TEXT NOT NULL DEFAULT '[]',
    data_json              TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materials_bom (
    material_id           TEXT PRIMARY KEY,
    item                  TEXT NOT NULL,
    package_id            TEXT NOT NULL,
    status                TEXT NOT NULL,
    qty_needed            INTEGER NOT NULL DEFAULT 0,
    qty_installed         INTEGER NOT NULL DEFAULT 0,
    qty_on_site           INTEGER NOT NULL DEFAULT 0,
    qty_in_transit        INTEGER NOT NULL DEFAULT 0,
    qty_ordered           INTEGER NOT NULL DEFAULT 0,
    qty_to_buy            INTEGER NOT NULL DEFAULT 0,
    unit                  TEXT NOT NULL DEFAULT 'unit',
    unit_cost_inr         BIGINT NOT NULL DEFAULT 0,
    total_cost_inr        BIGINT NOT NULL DEFAULT 0,
    vendor_id             TEXT,
    vendor_name           TEXT,
    po_number             TEXT,
    required_on_site_date TEXT,
    float_days            INTEGER NOT NULL DEFAULT 0,
    data_json             TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vendors (
    vendor_id         TEXT PRIMARY KEY,
    vendor_name       TEXT NOT NULL,
    email             TEXT,
    on_time_rate      DOUBLE PRECISION,
    avg_reply_days    DOUBLE PRECISION,
    reliability_score DOUBLE PRECISION,
    data_json         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    po_number   TEXT PRIMARY KEY,
    vendor_id   TEXT,
    material_id TEXT,
    value_inr   BIGINT NOT NULL DEFAULT 0,
    status      TEXT NOT NULL,
    data_json   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedule_activities (
    activity_id          TEXT PRIMARY KEY,
    package_id           TEXT,
    name                 TEXT NOT NULL,
    planned_pct_complete DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    actual_pct_complete  DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    budget_weight_inr    BIGINT NOT NULL DEFAULT 0,
    total_float_days     INTEGER NOT NULL DEFAULT 0,
    data_json            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS delay_events (
    delay_id            TEXT PRIMARY KEY,
    material_id         TEXT,
    vendor_id           TEXT,
    days_late           INTEGER NOT NULL DEFAULT 0,
    root_cause_category TEXT,
    cause_certainty     TEXT,
    confidence          DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    data_json           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS submittal_log (
    submittal_id TEXT PRIMARY KEY,
    material_id  TEXT,
    vendor_id    TEXT,
    status       TEXT NOT NULL,
    csv_row      INTEGER NOT NULL DEFAULT 0,
    data_json    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bid_documents (
    bid_id       TEXT PRIMARY KEY,
    package_id   TEXT NOT NULL,
    vendor_id    TEXT,
    vendor_name  TEXT NOT NULL,
    base_bid_inr BIGINT NOT NULL DEFAULT 0,
    document     TEXT NOT NULL,
    data_json    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_emails (
    email_id     TEXT PRIMARY KEY,
    folder       TEXT NOT NULL,
    vendor_id    TEXT,
    subject      TEXT NOT NULL,
    email_date   TEXT,
    rel_path     TEXT NOT NULL UNIQUE,
    data_json    TEXT NOT NULL,
    thread_id    TEXT,
    job_id       TEXT,
    message_type TEXT,
    read_status  TEXT DEFAULT 'UNREAD',
    parsed_json  TEXT
);

ALTER TABLE project_emails ADD COLUMN IF NOT EXISTS thread_id TEXT;
ALTER TABLE project_emails ADD COLUMN IF NOT EXISTS job_id TEXT;
ALTER TABLE project_emails ADD COLUMN IF NOT EXISTS message_type TEXT;
ALTER TABLE project_emails ADD COLUMN IF NOT EXISTS read_status TEXT DEFAULT 'UNREAD';
ALTER TABLE project_emails ADD COLUMN IF NOT EXISTS parsed_json TEXT;

CREATE TABLE IF NOT EXISTS workspace_documents (
    rel_path       TEXT PRIMARY KEY,
    category       TEXT NOT NULL,
    mime_type      TEXT NOT NULL,
    size_bytes     BIGINT NOT NULL DEFAULT 0,
    sha256         TEXT NOT NULL,
    text_content   TEXT,
    binary_content BYTEA,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_workspace_docs_category
    ON workspace_documents(category, rel_path);
"""

_LOCK = threading.RLock()
_REGISTERED_WORKSPACES: dict[Path, PostgresPoolAdapter] = {}
_INITIALIZED_DSNS: set[str] = set()
_DEFAULT_ADAPTER: Optional[PostgresPoolAdapter] = None
_CACHE_TTL_SEC = 120.0
_CACHE: dict[tuple[str, str], tuple[float, Any]] = {}


def _cache_get(dsn: str, key: str) -> tuple[bool, Any]:
    now = time.monotonic()
    with _LOCK:
        entry = _CACHE.get((dsn, key))
        if entry and (now - entry[0]) < _CACHE_TTL_SEC:
            return True, entry[1]
    return False, None


def _cache_set(dsn: str, key: str, val: Any) -> Any:
    with _LOCK:
        _CACHE[(dsn, key)] = (time.monotonic(), val)
    return val


def invalidate_workspace_cache(dsn: Optional[str] = None) -> None:
    with _LOCK:
        if dsn is None:
            _CACHE.clear()
        else:
            for k in [k for k in _CACHE if k[0] == dsn]:
                _CACHE.pop(k, None)


def ensure_dataset_schema(adapter: PostgresPoolAdapter) -> None:
    """Create all normalized Project Alpha & workspace document tables idempotently."""
    cache_key = f"{adapter.dsn}::{getattr(adapter, 'schema_name', None) or 'public'}"
    with _LOCK:
        if cache_key in _INITIALIZED_DSNS:
            return
        with adapter.pool.connection() as conn:
            with conn.transaction():
                conn.execute(POSTGRES_DATASET_SCHEMA_SQL)
        _INITIALIZED_DSNS.add(cache_key)


def register_pg_workspace(data_dir: Path | str, adapter: Optional[PostgresPoolAdapter]) -> None:
    """Associate an active PostgresPoolAdapter with a workspace data directory."""
    if adapter is None:
        return
    ensure_dataset_schema(adapter)
    key = Path(data_dir).resolve()
    with _LOCK:
        _REGISTERED_WORKSPACES[key] = adapter


def get_workspace_pg_adapter(data_dir: Path | str) -> Optional[PostgresPoolAdapter]:
    """Return active Postgres adapter ONLY when data_dir maps to configured Supabase workspace."""
    key = Path(data_dir).resolve()
    with _LOCK:
        if key in _REGISTERED_WORKSPACES:
            return _REGISTERED_WORKSPACES[key]

    from src.config import get_settings

    cfg = get_settings()
    if not is_postgres_dsn(cfg.database_url):
        return None
    if cfg.data_dir.resolve() != key:
        return None

    global _DEFAULT_ADAPTER
    with _LOCK:
        if key in _REGISTERED_WORKSPACES:
            return _REGISTERED_WORKSPACES[key]
        if _DEFAULT_ADAPTER is None or _DEFAULT_ADAPTER.dsn != cfg.database_url:
            _DEFAULT_ADAPTER = PostgresPoolAdapter(str(cfg.database_url))
        ensure_dataset_schema(_DEFAULT_ADAPTER)
        _REGISTERED_WORKSPACES[key] = _DEFAULT_ADAPTER
        return _DEFAULT_ADAPTER


def _norm_rel(rel_path: str | Path) -> str:
    return str(rel_path).replace("\\", "/").lstrip("/")


def _cache_scope(pg: PostgresPoolAdapter) -> str:
    return f"{pg.dsn}::{getattr(pg, 'schema_name', None) or 'public'}"


def _warm_project_emails(pg: PostgresPoolAdapter, scope: str) -> None:
    """Batch-load all project_emails rows into short-lived cache in a single SQL round-trip."""
    hit, _ = _cache_get(scope, "emails:warmed")
    if hit:
        return
    conn = pg.connect()
    try:
        rows = conn.execute(
            "SELECT rel_path, data_json FROM project_emails ORDER BY rel_path ASC"
        ).fetchall()
    finally:
        conn.close()
    inbox_paths: list[str] = []
    outbox_paths: list[str] = []
    for r in rows:
        rel = _norm_rel(str(r.get("rel_path") or ""))
        if not rel:
            continue
        _cache_set(scope, f"exists:{rel}", True)
        if r.get("data_json") is not None:
            _cache_set(scope, f"json:{rel}", str(r["data_json"]))
        if rel.startswith("emails/inbox/"):
            inbox_paths.append(rel)
        elif rel.startswith("emails/outbox/"):
            outbox_paths.append(rel)
    _cache_set(scope, "list:emails/inbox/:.json", sorted(inbox_paths))
    _cache_set(scope, "list:emails/outbox/:.json", sorted(outbox_paths))
    _cache_set(scope, "emails:warmed", True)


def _warm_workspace_doc_index(pg: PostgresPoolAdapter, scope: str) -> set[str]:
    """Batch-load workspace_documents paths once per cache window instead of N exists/LIKE queries."""
    hit, val = _cache_get(scope, "docs:index")
    if hit and isinstance(val, (set, list, tuple)):
        return set(val)
    conn = pg.connect()
    try:
        rows = conn.execute("SELECT rel_path FROM workspace_documents ORDER BY rel_path ASC").fetchall()
    finally:
        conn.close()
    paths = {_norm_rel(str(r["rel_path"])) for r in rows if r.get("rel_path")}
    _cache_set(scope, "docs:index", sorted(paths))
    return paths


def ws_exists(data_dir: Path | str, rel_path: str | Path) -> bool:
    rel = _norm_rel(rel_path)
    pg = get_workspace_pg_adapter(data_dir)
    if pg is not None:
        scope = _cache_scope(pg)
        hit, val = _cache_get(scope, f"exists:{rel}")
        if hit:
            return bool(val)
        if rel.startswith("emails/"):
            _warm_project_emails(pg, scope)
            hit_e, val_e = _cache_get(scope, f"exists:{rel}")
            if hit_e and val_e:
                return True
        doc_paths = _warm_workspace_doc_index(pg, scope)
        if rel in doc_paths:
            return bool(_cache_set(scope, f"exists:{rel}", True))
        if (Path(data_dir) / rel).exists():
            return bool(_cache_set(scope, f"exists:{rel}", True))
        _cache_set(scope, f"exists:{rel}", False)
        return False
    return (Path(data_dir) / rel).exists()


def ws_list_rel(data_dir: Path | str, prefix_dir: str, suffix: str = "") -> list[str]:
    prefix = _norm_rel(prefix_dir).rstrip("/") + "/"
    pg = get_workspace_pg_adapter(data_dir)
    db_out: list[str] = []
    if pg is not None:
        scope = _cache_scope(pg)
        ckey = f"list:{prefix}:{suffix}"
        hit, val = _cache_get(scope, ckey)
        if hit:
            db_out = list(val)
        else:
            if prefix.startswith("emails/") and suffix == ".json":
                _warm_project_emails(pg, scope)
                hit2, val2 = _cache_get(scope, ckey)
                if hit2 and val2:
                    db_out = list(val2)
            if not db_out:
                doc_paths = _warm_workspace_doc_index(pg, scope)
                db_out = sorted(
                    p
                    for p in doc_paths
                    if p.startswith(prefix)
                    and "/" not in p[len(prefix) :]
                    and (not suffix or p.endswith(suffix))
                )
                _cache_set(scope, ckey, db_out)
        if db_out and not getattr(pg, "schema_name", None):
            return db_out

    root = Path(data_dir)
    sub = root / prefix.rstrip("/")
    disk_out: list[str] = []
    if sub.exists():
        pattern = f"*{suffix}" if suffix else "*"
        disk_out = sorted(
            str(f.relative_to(root)).replace("\\", "/")
            for f in sub.glob(pattern)
            if f.is_file()
        )
    return sorted(set(db_out) | set(disk_out))


def ws_get_report_fingerprints(data_dir: Path | str, core_rels: tuple[str, ...]) -> Optional[list[tuple[str, str]]]:
    """Return batched (rel_path, sha256) rows in a single Supabase round-trip for fast report hashing."""
    pg = get_workspace_pg_adapter(data_dir)
    if pg is None:
        return None
    scope = _cache_scope(pg)
    ckey = "fingerprints:report"
    hit, val = _cache_get(scope, ckey)
    if hit:
        return list(val)
    placeholders = ", ".join("?" for _ in core_rels)
    conn = pg.connect()
    try:
        rows = conn.execute(
            f"SELECT rel_path, sha256 FROM workspace_documents "
            f"WHERE rel_path IN ({placeholders}) OR rel_path LIKE ? "
            f"ORDER BY rel_path ASC",
            (*core_rels, "emails/inbox/%"),
        ).fetchall()
        res = [(str(r["rel_path"]), str(r["sha256"])) for r in rows]
        return list(_cache_set(scope, ckey, res))
    finally:
        conn.close()


def ws_read_bytes(data_dir: Path | str, rel_path: str | Path) -> bytes:
    rel = _norm_rel(rel_path)
    pg = get_workspace_pg_adapter(data_dir)
    if pg is not None:
        scope = _cache_scope(pg)
        hit, val = _cache_get(scope, f"bytes:{rel}")
        if hit:
            return bytes(val)
        conn = pg.connect()
        try:
            row = conn.execute(
                "SELECT binary_content, text_content FROM workspace_documents WHERE rel_path = ?",
                (rel,),
            ).fetchone()
            if row:
                _cache_set(scope, f"exists:{rel}", True)
                b = row.get("binary_content")
                if b is not None:
                    return bytes(_cache_set(scope, f"bytes:{rel}", bytes(b)))
                t = row.get("text_content")
                if t is not None:
                    return bytes(_cache_set(scope, f"bytes:{rel}", str(t).encode("utf-8")))
        finally:
            conn.close()
    full = Path(data_dir) / rel
    if not full.exists():
        raise FileNotFoundError(f"Workspace file not found: {rel}")
    return full.read_bytes()


def ws_read_text(data_dir: Path | str, rel_path: str | Path) -> str:
    rel = _norm_rel(rel_path)
    pg = get_workspace_pg_adapter(data_dir)
    if pg is not None:
        scope = _cache_scope(pg)
        hit, val = _cache_get(scope, f"text:{rel}")
        if hit:
            return str(val)
        conn = pg.connect()
        try:
            row = conn.execute(
                "SELECT text_content, binary_content FROM workspace_documents WHERE rel_path = ?",
                (rel,),
            ).fetchone()
            if row:
                _cache_set(scope, f"exists:{rel}", True)
                if row.get("text_content") is not None:
                    return str(_cache_set(scope, f"text:{rel}", str(row["text_content"])))
                if row.get("binary_content") is not None:
                    return str(_cache_set(scope, f"text:{rel}", bytes(row["binary_content"]).decode("utf-8")))
        finally:
            conn.close()
    full = Path(data_dir) / rel
    if not full.exists():
        raise FileNotFoundError(f"Workspace file not found: {rel}")
    return full.read_text(encoding="utf-8")


def ws_read_json(data_dir: Path | str, rel_path: str | Path, default: Any = None) -> Any:
    rel = _norm_rel(rel_path)
    pg = get_workspace_pg_adapter(data_dir)
    if pg is not None:
        scope = _cache_scope(pg)
        hit, val = _cache_get(scope, f"json:{rel}")
        if hit:
            return json.loads(val) if isinstance(val, str) else val
        if rel.startswith("emails/"):
            _warm_project_emails(pg, scope)
            hit_e, val_e = _cache_get(scope, f"json:{rel}")
            if hit_e:
                return json.loads(val_e) if isinstance(val_e, str) else val_e
        conn = pg.connect()
        try:
            loaded: Any = None
            found = False
            if rel == "project.json":
                row = conn.execute("SELECT data_json FROM project_meta LIMIT 1").fetchone()
                if row:
                    loaded, found = json.loads(row["data_json"]), True
            elif rel == "floors.json":
                rows = conn.execute("SELECT data_json FROM project_floors ORDER BY floor_number ASC").fetchall()
                if rows:
                    loaded, found = [json.loads(r["data_json"]) for r in rows], True
            elif rel == "materials_bom.json":
                rows = conn.execute("SELECT data_json FROM materials_bom ORDER BY material_id ASC").fetchall()
                if rows:
                    loaded, found = [json.loads(r["data_json"]) for r in rows], True
            elif rel == "vendors.json":
                rows = conn.execute("SELECT data_json FROM vendors ORDER BY vendor_id ASC").fetchall()
                if rows:
                    loaded, found = [json.loads(r["data_json"]) for r in rows], True
            elif rel == "purchase_orders.json":
                rows = conn.execute("SELECT data_json FROM purchase_orders ORDER BY po_number ASC").fetchall()
                if rows:
                    loaded, found = [json.loads(r["data_json"]) for r in rows], True
            elif rel == "delay_events.json":
                rows = conn.execute("SELECT data_json FROM delay_events ORDER BY delay_id ASC").fetchall()
                if rows:
                    loaded, found = [json.loads(r["data_json"]) for r in rows], True
            elif rel.startswith("emails/"):
                row = conn.execute("SELECT data_json FROM project_emails WHERE rel_path = ?", (rel,)).fetchone()
                if row:
                    loaded, found = json.loads(row["data_json"]), True

            if not found:
                doc_row = conn.execute(
                    "SELECT text_content FROM workspace_documents WHERE rel_path = ?",
                    (rel,),
                ).fetchone()
                if doc_row and doc_row.get("text_content") is not None:
                    loaded, found = json.loads(str(doc_row["text_content"])), True

            if found:
                _cache_set(scope, f"exists:{rel}", True)
                _cache_set(scope, f"json:{rel}", json.dumps(loaded, ensure_ascii=False))
                return loaded
        finally:
            conn.close()

    full = Path(data_dir) / rel
    if not full.exists():
        return default
    return json.loads(full.read_text(encoding="utf-8"))


def ws_write_file(
    data_dir: Path | str,
    rel_path: str | Path,
    *,
    text_content: Optional[str] = None,
    binary_content: Optional[bytes] = None,
) -> None:
    """Persist runtime workspace file (email outbox/inbox, orders, submittal_log) into Postgres (and disk for tests)."""
    rel = _norm_rel(rel_path)
    raw_bytes = (
        binary_content
        if binary_content is not None
        else (text_content or "").encode("utf-8")
    )
    txt = text_content
    if txt is None and rel.endswith((".json", ".csv", ".md", ".txt")):
        txt = raw_bytes.decode("utf-8", errors="replace")

    pg = get_workspace_pg_adapter(data_dir)
    if pg is not None:
        ensure_dataset_schema(pg)
        mime, _ = mimetypes.guess_type(rel)
        cat = Path(rel).suffix.lstrip(".").lower() or "file"
        sha = hashlib.sha256(raw_bytes).hexdigest()
        now = utc_now_iso()
        with pg.transaction() as conn:
            conn.execute(
                """
                INSERT INTO workspace_documents (
                    rel_path, category, mime_type, size_bytes, sha256,
                    text_content, binary_content, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    category = excluded.category,
                    mime_type = excluded.mime_type,
                    size_bytes = excluded.size_bytes,
                    sha256 = excluded.sha256,
                    text_content = excluded.text_content,
                    binary_content = excluded.binary_content,
                    updated_at = excluded.updated_at
                """,
                (
                    rel,
                    cat,
                    mime or "application/octet-stream",
                    len(raw_bytes),
                    sha,
                    txt,
                    raw_bytes,
                    now,
                ),
            )
            if rel.startswith("emails/") and rel.endswith(".json") and txt:
                folder = "inbox" if "/inbox/" in rel else ("outbox" if "/outbox/" in rel else "emails")
                try:
                    eml = json.loads(txt)
                    if eml.get("email_id"):
                        conn.execute(
                            """
                            INSERT INTO project_emails (
                                email_id, folder, vendor_id, subject, email_date, rel_path, data_json
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(email_id) DO UPDATE SET
                                folder = excluded.folder,
                                vendor_id = excluded.vendor_id,
                                subject = excluded.subject,
                                email_date = excluded.email_date,
                                rel_path = excluded.rel_path,
                                data_json = excluded.data_json
                            """,
                            (
                                str(eml["email_id"]),
                                folder,
                                eml.get("vendor_id"),
                                str(eml.get("subject") or ""),
                                str(eml.get("date") or eml.get("sent_at") or ""),
                                rel,
                                txt,
                            ),
                        )
                except Exception:
                    pass
            elif rel == "submittal_log.csv" and txt:
                _sync_submittal_rows_in_conn(conn, txt)
        invalidate_workspace_cache(_cache_scope(pg))
        invalidate_workspace_cache(pg.dsn)
        if not getattr(pg, "schema_name", None):
            return

    full = Path(data_dir) / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    if binary_content is not None and text_content is None:
        full.write_bytes(binary_content)
    else:
        full.write_text(txt or "", encoding="utf-8")


def _sync_submittal_rows_in_conn(conn: Any, csv_text: str) -> None:
    reader = csv.DictReader(io.StringIO(csv_text))
    for idx, row in enumerate(reader, start=2):
        sid = str(row.get("submittal_id") or "").strip()
        if not sid:
            continue
        conn.execute(
            """
            INSERT INTO submittal_log (submittal_id, material_id, vendor_id, status, csv_row, data_json)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(submittal_id) DO UPDATE SET
                material_id = excluded.material_id,
                vendor_id = excluded.vendor_id,
                status = excluded.status,
                csv_row = excluded.csv_row,
                data_json = excluded.data_json
            """,
            (
                sid,
                row.get("material_id"),
                row.get("vendor_id"),
                str(row.get("status") or ""),
                idx,
                json.dumps(row, ensure_ascii=False),
            ),
        )


def seed_workspace_data_to_postgres(data_dir: Path | str, adapter: PostgresPoolAdapter) -> dict[str, int]:
    """Migrate ALL local synthetic data/* files & relational datasets into Supabase PostgreSQL 17."""
    ensure_dataset_schema(adapter)
    root = Path(data_dir)
    counts: dict[str, int] = {}

    def _upsert_doc(rel: str, raw_bytes: bytes, text_val: Optional[str]) -> None:
        mime, _ = mimetypes.guess_type(rel)
        cat = (
            "bid"
            if rel.startswith("bids/")
            else "email"
            if rel.startswith("emails/")
            else "spec"
            if rel.startswith("specs/")
            else "submittal"
            if rel.startswith("submittals/")
            else "report"
            if rel.startswith("reports/")
            else "scenario"
            if rel.startswith("scenarios/")
            else (Path(rel).suffix.lstrip(".").lower() or "file")
        )
        sha = hashlib.sha256(raw_bytes).hexdigest()
        now = utc_now_iso()
        with adapter.transaction() as conn:
            conn.execute(
                """
                INSERT INTO workspace_documents (
                    rel_path, category, mime_type, size_bytes, sha256,
                    text_content, binary_content, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    category = excluded.category,
                    mime_type = excluded.mime_type,
                    size_bytes = excluded.size_bytes,
                    sha256 = excluded.sha256,
                    text_content = excluded.text_content,
                    binary_content = excluded.binary_content,
                    updated_at = excluded.updated_at
                """,
                (rel, cat, mime or "application/octet-stream", len(raw_bytes), sha, text_val, raw_bytes, now),
            )

    doc_count = 0
    for fp in sorted(root.rglob("*")):
        if not fp.is_file():
            continue
        rel = str(fp.relative_to(root)).replace("\\", "/")
        if (
            rel.startswith(("llm_cache/", "report_cache/"))
            or fp.name.endswith((".db", ".db-shm", ".db-wal"))
            or fp.name == ".injected_faults.json"
        ):
            continue
        raw = fp.read_bytes()
        text_val: Optional[str] = None
        if fp.suffix.lower() in (".json", ".csv", ".md", ".txt", ".yaml", ".yml"):
            text_val = raw.decode("utf-8", errors="replace")
        _upsert_doc(rel, raw, text_val)
        doc_count += 1
    counts["workspace_documents"] = doc_count

    with adapter.transaction() as conn:
        # 1. project.json
        if (root / "project.json").exists():
            proj = json.loads((root / "project.json").read_text(encoding="utf-8"))
            conn.execute(
                """
                INSERT INTO project_meta (project_id, project_name, data_json)
                VALUES (?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    project_name = excluded.project_name,
                    data_json = excluded.data_json
                """,
                (
                    str(proj.get("project_id") or "PA-24MW-2026"),
                    str(proj.get("project_name") or "Project Alpha"),
                    json.dumps(proj, ensure_ascii=False),
                ),
            )
            counts["project_meta"] = 1

        # 2. floors.json
        if (root / "floors.json").exists():
            floors = json.loads((root / "floors.json").read_text(encoding="utf-8"))
            for fl in floors:
                conn.execute(
                    """
                    INSERT INTO project_floors (
                        floor_id, floor_number, is_roof, short_label, name, status,
                        plain_status, pct_complete, work_done_json, work_remaining_json,
                        product_codes_json, linked_delay_ids_json, data_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(floor_id) DO UPDATE SET
                        floor_number = excluded.floor_number,
                        is_roof = excluded.is_roof,
                        short_label = excluded.short_label,
                        name = excluded.name,
                        status = excluded.status,
                        plain_status = excluded.plain_status,
                        pct_complete = excluded.pct_complete,
                        work_done_json = excluded.work_done_json,
                        work_remaining_json = excluded.work_remaining_json,
                        product_codes_json = excluded.product_codes_json,
                        linked_delay_ids_json = excluded.linked_delay_ids_json,
                        data_json = excluded.data_json
                    """,
                    (
                        str(fl["floor_id"]),
                        int(fl["floor_number"]),
                        1 if fl.get("is_roof") else 0,
                        str(fl["short_label"]),
                        str(fl["name"]),
                        str(fl["status"]),
                        str(fl["plain_status"]),
                        float(fl.get("pct_complete", 0.0)),
                        json.dumps(fl.get("work_done") or [], ensure_ascii=False),
                        json.dumps(fl.get("work_remaining") or [], ensure_ascii=False),
                        json.dumps(fl.get("product_codes") or [], ensure_ascii=False),
                        json.dumps(fl.get("linked_delay_ids") or [], ensure_ascii=False),
                        json.dumps(fl, ensure_ascii=False),
                    ),
                )
            counts["project_floors"] = len(floors)

        # 3. materials_bom.json
        if (root / "materials_bom.json").exists():
            mats = json.loads((root / "materials_bom.json").read_text(encoding="utf-8"))
            for m in mats:
                conn.execute(
                    """
                    INSERT INTO materials_bom (
                        material_id, item, package_id, status, qty_needed, qty_installed,
                        qty_on_site, qty_in_transit, qty_ordered, qty_to_buy, unit,
                        unit_cost_inr, total_cost_inr, vendor_id, vendor_name, po_number,
                        required_on_site_date, float_days, data_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(material_id) DO UPDATE SET
                        item = excluded.item,
                        package_id = excluded.package_id,
                        status = excluded.status,
                        qty_needed = excluded.qty_needed,
                        qty_installed = excluded.qty_installed,
                        qty_on_site = excluded.qty_on_site,
                        qty_in_transit = excluded.qty_in_transit,
                        qty_ordered = excluded.qty_ordered,
                        qty_to_buy = excluded.qty_to_buy,
                        unit = excluded.unit,
                        unit_cost_inr = excluded.unit_cost_inr,
                        total_cost_inr = excluded.total_cost_inr,
                        vendor_id = excluded.vendor_id,
                        vendor_name = excluded.vendor_name,
                        po_number = excluded.po_number,
                        required_on_site_date = excluded.required_on_site_date,
                        float_days = excluded.float_days,
                        data_json = excluded.data_json
                    """,
                    (
                        str(m["material_id"]),
                        str(m["item"]),
                        str(m["package_id"]),
                        str(m["status"]),
                        int(m.get("qty_needed", m.get("quantity", 0))),
                        int(m.get("qty_installed", 0)),
                        int(m.get("qty_on_site", 0)),
                        int(m.get("qty_in_transit", 0)),
                        int(m.get("qty_ordered", 0)),
                        int(m.get("qty_to_buy", 0)),
                        str(m.get("unit", "unit")),
                        int(m.get("unit_cost_inr", 0)),
                        int(m.get("total_cost_inr", 0)),
                        m.get("vendor_id"),
                        m.get("vendor_name"),
                        m.get("po_number"),
                        m.get("required_on_site_date"),
                        int(m.get("float_days", 0)),
                        json.dumps(m, ensure_ascii=False),
                    ),
                )
            counts["materials_bom"] = len(mats)

        # 4. vendors.json
        if (root / "vendors.json").exists():
            vendors = json.loads((root / "vendors.json").read_text(encoding="utf-8"))
            for v in vendors:
                conn.execute(
                    """
                    INSERT INTO vendors (
                        vendor_id, vendor_name, email, on_time_rate, avg_reply_days,
                        reliability_score, data_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(vendor_id) DO UPDATE SET
                        vendor_name = excluded.vendor_name,
                        email = excluded.email,
                        on_time_rate = excluded.on_time_rate,
                        avg_reply_days = excluded.avg_reply_days,
                        reliability_score = excluded.reliability_score,
                        data_json = excluded.data_json
                    """,
                    (
                        str(v["vendor_id"]),
                        str(v["vendor_name"]),
                        v.get("email"),
                        v.get("on_time_delivery_rate"),
                        v.get("avg_reply_days"),
                        v.get("reliability_score"),
                        json.dumps(v, ensure_ascii=False),
                    ),
                )
            counts["vendors"] = len(vendors)

        # 5. purchase_orders.json
        if (root / "purchase_orders.json").exists():
            pos = json.loads((root / "purchase_orders.json").read_text(encoding="utf-8"))
            for po in pos:
                conn.execute(
                    """
                    INSERT INTO purchase_orders (po_number, vendor_id, material_id, value_inr, status, data_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(po_number) DO UPDATE SET
                        vendor_id = excluded.vendor_id,
                        material_id = excluded.material_id,
                        value_inr = excluded.value_inr,
                        status = excluded.status,
                        data_json = excluded.data_json
                    """,
                    (
                        str(po["po_number"]),
                        po.get("vendor_id"),
                        po.get("material_id"),
                        int(po.get("value_inr", 0)),
                        str(po.get("status") or ""),
                        json.dumps(po, ensure_ascii=False),
                    ),
                )
            counts["purchase_orders"] = len(pos)

        # 6. schedule.json
        if (root / "schedule.json").exists():
            sched = json.loads((root / "schedule.json").read_text(encoding="utf-8"))
            acts = sched.get("activities", [])
            for a in acts:
                conn.execute(
                    """
                    INSERT INTO schedule_activities (
                        activity_id, package_id, name, planned_pct_complete,
                        actual_pct_complete, budget_weight_inr, total_float_days, data_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(activity_id) DO UPDATE SET
                        package_id = excluded.package_id,
                        name = excluded.name,
                        planned_pct_complete = excluded.planned_pct_complete,
                        actual_pct_complete = excluded.actual_pct_complete,
                        budget_weight_inr = excluded.budget_weight_inr,
                        total_float_days = excluded.total_float_days,
                        data_json = excluded.data_json
                    """,
                    (
                        str(a["activity_id"]),
                        a.get("package_id"),
                        str(a["name"]),
                        float(a.get("planned_pct_complete", 0.0)),
                        float(a.get("actual_pct_complete", 0.0)),
                        int(a.get("budget_weight_inr", 0)),
                        int(a.get("total_float_days", 0)),
                        json.dumps(a, ensure_ascii=False),
                    ),
                )
            counts["schedule_activities"] = len(acts)

        # 7. delay_events.json
        if (root / "delay_events.json").exists():
            dels = json.loads((root / "delay_events.json").read_text(encoding="utf-8"))
            for d in dels:
                conn.execute(
                    """
                    INSERT INTO delay_events (
                        delay_id, material_id, vendor_id, days_late,
                        root_cause_category, cause_certainty, confidence, data_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(delay_id) DO UPDATE SET
                        material_id = excluded.material_id,
                        vendor_id = excluded.vendor_id,
                        days_late = excluded.days_late,
                        root_cause_category = excluded.root_cause_category,
                        cause_certainty = excluded.cause_certainty,
                        confidence = excluded.confidence,
                        data_json = excluded.data_json
                    """,
                    (
                        str(d["delay_id"]),
                        d.get("material_id"),
                        d.get("vendor_id"),
                        int(d.get("days_late", 0)),
                        d.get("root_cause_category"),
                        d.get("cause_certainty"),
                        float(d.get("confidence", 0.0)),
                        json.dumps(d, ensure_ascii=False),
                    ),
                )
            counts["delay_events"] = len(dels)

        # 8. submittal_log.csv
        if (root / "submittal_log.csv").exists():
            sub_txt = (root / "submittal_log.csv").read_text(encoding="utf-8")
            _sync_submittal_rows_in_conn(conn, sub_txt)
            counts["submittal_log"] = sum(1 for _ in csv.DictReader(io.StringIO(sub_txt)))

        # 9. bids/bids_index.json
        if (root / "bids/bids_index.json").exists():
            bidx = json.loads((root / "bids/bids_index.json").read_text(encoding="utf-8"))
            pkg_entries: list[tuple[str, dict[str, Any]]] = []
            if isinstance(bidx.get("packages"), dict):
                for k, v in bidx["packages"].items():
                    pkg_entries.append((str(v.get("package_id") or k), v))
            elif isinstance(bidx.get("packages"), list):
                for item in bidx["packages"]:
                    pkg_entries.append((str(item.get("package_id") or "PKG-MAIN"), item))
            else:
                pkg_entries.append((str(bidx.get("package_id") or "PKG-MAIN"), bidx))
            bid_cnt = 0
            for pkg_id, pentry in pkg_entries:
                for b in pentry.get("bids", []):
                    conn.execute(
                        """
                        INSERT INTO bid_documents (
                            bid_id, package_id, vendor_id, vendor_name, base_bid_inr, document, data_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(bid_id) DO UPDATE SET
                            package_id = excluded.package_id,
                            vendor_id = excluded.vendor_id,
                            vendor_name = excluded.vendor_name,
                            base_bid_inr = excluded.base_bid_inr,
                            document = excluded.document,
                            data_json = excluded.data_json
                        """,
                        (
                            str(b["bid_id"]),
                            pkg_id,
                            b.get("vendor_id"),
                            str(b.get("vendor_name") or ""),
                            int(b.get("base_bid_inr", 0)),
                            str(b.get("document") or ""),
                            json.dumps(b, ensure_ascii=False),
                        ),
                    )
                    bid_cnt += 1
            counts["bid_documents"] = bid_cnt

        # 10. emails/inbox & emails/outbox
        eml_cnt = 0
        for folder in ("inbox", "outbox"):
            edir = root / "emails" / folder
            if not edir.exists():
                continue
            for fp in sorted(edir.glob("*.json")):
                rel = f"emails/{folder}/{fp.name}"
                eml = json.loads(fp.read_text(encoding="utf-8"))
                eid = str(eml.get("email_id") or fp.stem)
                conn.execute(
                    """
                    INSERT INTO project_emails (
                        email_id, folder, vendor_id, subject, email_date, rel_path, data_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(email_id) DO UPDATE SET
                        folder = excluded.folder,
                        vendor_id = excluded.vendor_id,
                        subject = excluded.subject,
                        email_date = excluded.email_date,
                        rel_path = excluded.rel_path,
                        data_json = excluded.data_json
                    """,
                    (
                        eid,
                        folder,
                        eml.get("vendor_id"),
                        str(eml.get("subject") or ""),
                        str(eml.get("date") or eml.get("sent_at") or ""),
                        rel,
                        json.dumps(eml, ensure_ascii=False),
                    ),
                )
                eml_cnt += 1
        counts["project_emails"] = eml_cnt

    invalidate_workspace_cache(adapter.dsn)
    return counts
