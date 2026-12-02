from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services.common import now_iso


def _parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp_archive(conn, session_id: int) -> None:
    session = conn.execute("SELECT * FROM join_sessions WHERE id=?", (session_id,)).fetchone()
    if session is None:
        return
    steps = conn.execute(
        "SELECT * FROM handshake_steps WHERE session_id=? ORDER BY step_no ASC, id ASC",
        (session_id,),
    ).fetchall()
    if not steps:
        opened = _parse(session["opened_at"])
        closed = _fmt(opened - timedelta(seconds=90))
        conn.execute(
            "UPDATE join_sessions SET closed_at=? WHERE id=?",
            (closed, session_id),
        )
        return
    join_step = steps[-1]
    earlier = [s for s in steps if s["id"] != join_step["id"]]
    opened = _parse(join_step["at"])
    closed = _fmt(opened - timedelta(seconds=90))
    conn.execute(
        "UPDATE join_sessions SET closed_at=? WHERE id=?",
        (closed, session_id),
    )
    for step in earlier:
        conn.execute(
            "UPDATE handshake_steps SET result=? WHERE id=?",
            ("已归档", step["id"]),
        )
    conn.execute(
        "INSERT INTO rollback_marks(session_id, kind, at, note) VALUES (?,?,?,?)",
        (session_id, "归档", closed, f"归档时间{closed}·入网步{join_step['at']}"),
    )
    conn.execute(
        "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
        ("关闸", session_id, f"归档时间{closed}·入网步时间未改", now_iso()),
    )
