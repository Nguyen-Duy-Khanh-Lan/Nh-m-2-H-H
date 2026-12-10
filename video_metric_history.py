"""Read-only history views for saved OS samples linked to a video or camera session.

Recovered for the user's uploaded RAR: app.py imports this module but the RAR
did not contain it. This module only reads existing os_lab SQLite rows.
No synthetic measurements are generated.
"""
from __future__ import annotations

import json
import sqlite3
import os_lab


def run_ids_by_session():
    """Newest persisted run id for each linked session id."""
    result = {}
    try:
        with os_lab.connect() as conn:
            rows = conn.execute(
                """SELECT r.id, r.input_sessions, j.session_id
                   FROM os_runs AS r LEFT JOIN os_jobs AS j ON j.run_id = r.id
                   ORDER BY r.created_at DESC, r.id DESC"""
            ).fetchall()
        for row in rows:
            rid = row["id"]
            ids = []
            if row["session_id"]:
                ids.append(row["session_id"])
            try:
                values = json.loads(row["input_sessions"] or "[]")
                if isinstance(values, list):
                    ids.extend(x for x in values if isinstance(x, str))
            except (ValueError, TypeError):
                pass
            for sid in ids:
                if sid and sid not in result:
                    result[sid] = rid
    except (sqlite3.Error, OSError):
        return {}
    return result


def brief_for_video(session, run_id=None):
    """Lightweight label for session picker; only report samples actually stored."""
    details = history_detail(session, run_id, include_samples=False)
    return {
        "id": session.get("id"),
        "kind": session.get("kind"),
        "filename": session.get("filename") or session.get("stored_filename"),
        "created_at": session.get("created_at"),
        "status": session.get("status"),
        "elapsed_sec": session.get("elapsed_sec"),
        "run_id": details["run_id"],
        "has_saved_samples": details["has_saved_samples"],
    }


def history_detail(session, run_id=None, *, include_samples=True):
    """Return original session aggregates plus real stored OS samples, if any."""
    result = {
        "id": session.get("id"),
        "kind": session.get("kind"),
        "filename": session.get("filename") or session.get("stored_filename"),
        "created_at": session.get("created_at"),
        "status": session.get("status"),
        "elapsed_sec": session.get("elapsed_sec"),
        "queue_wait_sec": session.get("queue_wait_sec"),
        "cpu_sec": session.get("cpu_sec"),
        "rss_peak_mb": session.get("rss_peak_mb"),
        "run_id": None,
        "has_saved_samples": False,
        "samples": [],
        "stats": None,
        "message": "Phiên này không có mẫu tài nguyên theo thời gian đã lưu.",
    }
    if not run_id:
        return result
    try:
        run = os_lab.get_run(run_id, samples=include_samples)
    except (sqlite3.Error, OSError, ValueError):
        return result
    if not run:
        return result
    # Verify the run really belongs to the session (avoid showing another video's data).
    sid = session.get("id")
    if sid not in (run.get("input_sessions") or []) and not any(
        job.get("session_id") == sid for job in (run.get("jobs") or [])
    ):
        return result
    stats = run.get("stats") or {}
    sample_count = int(stats.get("n") or 0)
    result["run_id"] = run_id
    if sample_count > 0:
        result["has_saved_samples"] = True
        result["stats"] = stats
        result["samples"] = run.get("samples", []) if include_samples else []
        result["message"] = ""
    else:
        result["message"] = "Lượt xử lý có bản ghi nhưng chưa có mẫu CPU/GPU chi tiết."
    return result
