"""Local SQLite + artifact store for Resumer (`$RESUMER_HOME` or `~/.resumer`)."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from resumer.cloud import resolve_resumer_home
from resumer_core.schemas.profile import (
    EMPTY_PROFILE_REVISION,
    ProfileDocument,
    profile_revision,
)

SCHEMA_VERSION = 1
_UNSET = object()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_profile_doc(doc: ProfileDocument) -> ProfileDocument:
    """Return a copy of ProfileDocument with sections canonically sorted by (sort_order, id)."""
    return ProfileDocument(
        schema_version=doc.schema_version,
        contact=doc.contact,
        summary=doc.summary,
        skills=list(doc.skills),
        experiences=sorted(doc.experiences, key=lambda e: (e.sort_order, str(e.id))),
        projects=sorted(doc.projects, key=lambda p: (p.sort_order, str(p.id))),
        education=sorted(doc.education, key=lambda ed: (ed.sort_order, str(ed.id))),
        extracurriculars=sorted(doc.extracurriculars, key=lambda ex: (ex.sort_order, str(ex.id))),
    )


@dataclass(frozen=True)
class StoredProfile:
    document: ProfileDocument
    revision: str
    updated_at: str | None
    synced_revision: str | None


class LocalStore:
    """SQLite (WAL) + filesystem store for profile, generations, artifacts, and kv settings."""

    def __init__(
        self,
        home: Path | str | None = None,
        *,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.home = resolve_resumer_home(home, env)
        self._ensure_home_dir()
        self.db_path = self.home / "resumer.db"
        self._conn = self._open_db()
        self._migrate()

    def _ensure_home_dir(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.home, 0o700)
        except OSError:
            pass

    def _open_db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass
        return conn

    def _migrate(self) -> None:
        version = self._conn.execute("PRAGMA user_version;").fetchone()[0]
        if version < 1:
            with self._conn:
                self._conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS profile (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        document TEXT NOT NULL,
                        revision TEXT NOT NULL,
                        updated_at TEXT,
                        synced_revision TEXT
                    );

                    CREATE TABLE IF NOT EXISTS generations (
                        id TEXT PRIMARY KEY,
                        cloud_id TEXT,
                        status TEXT NOT NULL CHECK (status IN ('drafting', 'completed', 'failed')),
                        template_id TEXT NOT NULL,
                        job_title TEXT,
                        company TEXT,
                        job_description TEXT NOT NULL,
                        creativity_mode TEXT NOT NULL,
                        snapshot TEXT NOT NULL,
                        session TEXT NOT NULL,
                        resume_json TEXT,
                        pdf_path TEXT,
                        report TEXT,
                        client_model TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        synced_at TEXT
                    );

                    CREATE UNIQUE INDEX IF NOT EXISTS ix_generations_cloud_id
                        ON generations(cloud_id) WHERE cloud_id IS NOT NULL;
                    CREATE INDEX IF NOT EXISTS ix_generations_status_created
                        ON generations(status, created_at DESC);

                    CREATE TABLE IF NOT EXISTS kv (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                    """
                )
                self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> LocalStore:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ── Profile ───────────────────────────────────────────────────────────────

    def get_profile(self) -> StoredProfile:
        row = self._conn.execute(
            "SELECT document, revision, updated_at, synced_revision FROM profile WHERE id = 1"
        ).fetchone()
        if row is None:
            return StoredProfile(
                document=ProfileDocument(),
                revision=EMPTY_PROFILE_REVISION,
                updated_at=None,
                synced_revision=None,
            )
        doc = ProfileDocument.model_validate_json(row["document"])
        return StoredProfile(
            document=doc,
            revision=row["revision"],
            updated_at=row["updated_at"],
            synced_revision=row["synced_revision"],
        )

    def save_profile(
        self,
        doc: ProfileDocument,
        *,
        synced_revision: Any = _UNSET,
        updated_at: str | None = None,
    ) -> StoredProfile:
        normalized = _normalize_profile_doc(doc)
        rev = profile_revision(normalized)
        ts = updated_at or _utc_now_iso()
        serialized = json.dumps(
            normalized.model_dump(mode="json"),
            separators=(",", ":"),
            ensure_ascii=False,
        )
        with self._conn:
            existing = self._conn.execute(
                "SELECT synced_revision FROM profile WHERE id = 1"
            ).fetchone()
            final_synced_rev = (
                existing["synced_revision"] if existing else None
            ) if synced_revision is _UNSET else synced_revision
            self._conn.execute(
                """
                INSERT INTO profile (id, document, revision, updated_at, synced_revision)
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    document = excluded.document,
                    revision = excluded.revision,
                    updated_at = excluded.updated_at,
                    synced_revision = excluded.synced_revision
                """,
                (serialized, rev, ts, final_synced_rev),
            )
        return StoredProfile(
            document=normalized,
            revision=rev,
            updated_at=ts,
            synced_revision=final_synced_rev,
        )

    def set_profile_synced_revision(self, synced_revision: str | None) -> None:
        with self._conn:
            row = self._conn.execute("SELECT id FROM profile WHERE id = 1").fetchone()
            if row is None:
                empty_doc = ProfileDocument()
                serialized = json.dumps(
                    empty_doc.model_dump(mode="json"),
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
                self._conn.execute(
                    "INSERT INTO profile (id, document, revision, updated_at, synced_revision) VALUES (1, ?, ?, NULL, ?)",
                    (serialized, EMPTY_PROFILE_REVISION, synced_revision),
                )
            else:
                self._conn.execute(
                    "UPDATE profile SET synced_revision = ? WHERE id = 1",
                    (synced_revision,),
                )

    # ── Generations ───────────────────────────────────────────────────────────

    def generation_dir(self, generation_id: str) -> Path:
        gen_dir = self.home / "generations" / generation_id
        gen_dir.mkdir(parents=True, exist_ok=True)
        return gen_dir

    def write_generation_artifact(
        self,
        generation_id: str,
        filename: str,
        data: bytes | str,
    ) -> Path:
        gen_dir = self.generation_dir(generation_id)
        target = gen_dir / filename
        if isinstance(data, bytes):
            target.write_bytes(data)
        else:
            target.write_text(data, encoding="utf-8")
        return target

    @staticmethod
    def _row_to_generation(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "cloud_id": row["cloud_id"],
            "status": row["status"],
            "template_id": row["template_id"],
            "job_title": row["job_title"],
            "company": row["company"],
            "job_description": row["job_description"],
            "creativity_mode": row["creativity_mode"],
            "snapshot": json.loads(row["snapshot"]),
            "session": json.loads(row["session"]),
            "resume_json": json.loads(row["resume_json"]) if row["resume_json"] is not None else None,
            "pdf_path": row["pdf_path"],
            "report": json.loads(row["report"]) if row["report"] is not None else None,
            "client_model": row["client_model"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "synced_at": row["synced_at"],
        }

    def create_generation(
        self,
        *,
        generation_id: str | None = None,
        cloud_id: str | None = None,
        status: str = "drafting",
        template_id: str,
        job_title: str | None,
        company: str | None,
        job_description: str,
        creativity_mode: str,
        snapshot: dict[str, Any],
        session: dict[str, Any],
        resume_json: dict[str, Any] | None = None,
        pdf_path: str | None = None,
        report: dict[str, Any] | None = None,
        client_model: str | None = None,
        created_at: str | None = None,
        updated_at: str | None = None,
        synced_at: str | None = None,
    ) -> dict[str, Any]:
        gid = generation_id or str(uuid.uuid4())
        now = _utc_now_iso()
        c_ts = created_at or now
        u_ts = updated_at or c_ts
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO generations (
                    id, cloud_id, status, template_id, job_title, company,
                    job_description, creativity_mode, snapshot, session,
                    resume_json, pdf_path, report, client_model,
                    created_at, updated_at, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    gid,
                    cloud_id,
                    status,
                    template_id,
                    job_title,
                    company,
                    job_description,
                    creativity_mode,
                    json.dumps(snapshot, ensure_ascii=False),
                    json.dumps(session, ensure_ascii=False),
                    json.dumps(resume_json, ensure_ascii=False) if resume_json is not None else None,
                    pdf_path,
                    json.dumps(report, ensure_ascii=False) if report is not None else None,
                    client_model,
                    c_ts,
                    u_ts,
                    synced_at,
                ),
            )
        gen = self.get_generation(gid)
        assert gen is not None
        return gen

    def get_generation(self, generation_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM generations WHERE id = ?",
            (generation_id,),
        ).fetchone()
        return self._row_to_generation(row) if row is not None else None

    def get_generation_by_cloud_id(self, cloud_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM generations WHERE cloud_id = ?",
            (cloud_id,),
        ).fetchone()
        return self._row_to_generation(row) if row is not None else None

    def get_latest_generation(self, *, status: str | None = None) -> dict[str, Any] | None:
        if status is not None:
            row = self._conn.execute(
                "SELECT * FROM generations WHERE status = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (status,),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT * FROM generations ORDER BY created_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        return self._row_to_generation(row) if row is not None else None

    def update_generation(self, generation_id: str, **fields: Any) -> dict[str, Any]:
        if not fields:
            existing = self.get_generation(generation_id)
            if existing is None:
                raise KeyError(generation_id)
            return existing

        json_cols = {"snapshot", "session", "resume_json", "report"}
        allowed = {
            "cloud_id",
            "status",
            "template_id",
            "job_title",
            "company",
            "job_description",
            "creativity_mode",
            "snapshot",
            "session",
            "resume_json",
            "pdf_path",
            "report",
            "client_model",
            "updated_at",
            "synced_at",
        }
        assignments: list[str] = []
        values: list[Any] = []
        if "updated_at" not in fields:
            fields["updated_at"] = _utc_now_iso()

        for key, val in fields.items():
            if key not in allowed:
                raise ValueError(f"Unsupported generation column: {key}")
            assignments.append(f"{key} = ?")
            if key in json_cols:
                values.append(json.dumps(val, ensure_ascii=False) if val is not None else None)
            else:
                values.append(val)

        values.append(generation_id)
        with self._conn:
            cur = self._conn.execute(
                f"UPDATE generations SET {', '.join(assignments)} WHERE id = ?",
                values,
            )
            if cur.rowcount == 0:
                raise KeyError(generation_id)
        updated = self.get_generation(generation_id)
        assert updated is not None
        return updated

    def list_generations(
        self,
        *,
        status: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        if status is not None:
            rows = self._conn.execute(
                "SELECT * FROM generations WHERE status = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM generations ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_generation(r) for r in rows]

    def list_unpushed_generations(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM generations
            WHERE status = 'completed' AND cloud_id IS NULL AND resume_json IS NOT NULL
            ORDER BY created_at ASC
            """
        ).fetchall()
        return [self._row_to_generation(r) for r in rows]

    def count_unpushed_generations(self) -> int:
        row = self._conn.execute(
            """
            SELECT COUNT(*) FROM generations
            WHERE status = 'completed' AND cloud_id IS NULL AND resume_json IS NOT NULL
            """
        ).fetchone()
        return int(row[0])

    # ── Key-value settings ────────────────────────────────────────────────────

    def get_kv(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        return json.loads(row["value"])

    def set_kv(self, key: str, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO kv (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, encoded),
            )

    def get_or_create_install_id(self) -> str:
        existing = self.get_kv("install_id")
        if isinstance(existing, str) and existing:
            return existing
        install_id = str(uuid.uuid4())
        self.set_kv("install_id", install_id)
        return install_id
