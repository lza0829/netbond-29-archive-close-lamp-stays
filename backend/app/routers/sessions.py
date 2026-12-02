from __future__ import annotations
import os
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import now_iso, row_dict

router = APIRouter(tags=["配网闸"])

# 硬约束：已入网完成态下再关闸时，灯与有效证相对关闸事件只能一种听法。
# 只归档   —— 关闸只归档会话，在线灯与有效证不动；
# 带动收口 —— 关闸归档会话，同时熄灯并收回有效证（设备退回待入网）。
# 两种听法相反可核，配网规 close_mode 二选一，未定论/混用一律拒做账。
CLOSE_MODES = ("只归档", "带动收口")


class OpenIn(BaseModel):
    device_id: int
    window_sec: int | None = None


class CloseFault(Exception):
    """关闸半截故障：整笔关闸必须退回关闸前可核水位。"""


def _close_mode(conn) -> str:
    rules = conn.execute("SELECT close_mode FROM join_rules WHERE id=1").fetchone()
    mode = rules["close_mode"] if rules else None
    if mode not in CLOSE_MODES:
        raise HTTPException(500, f"关闸听法未定论: {mode!r}，只允许{ '/'.join(CLOSE_MODES) }二选一")
    return mode


def _watermark(conn, device_id: int) -> dict:
    d = conn.execute("SELECT join_state FROM devices WHERE id=?", (device_id,)).fetchone()
    lamp = conn.execute("SELECT lamp FROM online_lamps WHERE device_id=?", (device_id,)).fetchone()
    certs = conn.execute(
        "SELECT id FROM credentials WHERE device_id=? AND status='有效' ORDER BY id",
        (device_id,),
    ).fetchall()
    return {
        "入网态": d["join_state"] if d else None,
        "灯": lamp["lamp"] if lamp else "熄",
        "有效证": [c["id"] for c in certs],
    }


def _record_aborted_close(session_id: int, mode: str, reason: str) -> None:
    """补偿事务：关闸主事务已整体回滚后，把半截脏关闸尝试写进回退痕与核读廊关闸行，
    使脏态能从核读廊关闸行与回退痕两侧同刷翻出，而灯/证/归档态保持关闸前水位。"""
    with db() as conn:
        conn.execute(
            "INSERT INTO rollback_marks(session_id, kind, at, note) VALUES (?,?,?,?)",
            (session_id, "关闸半截回滚", now_iso(), f"{reason}·退回关闸前水位"),
        )
        conn.execute(
            "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("关闸", session_id, f"{mode}·半截·{reason}·已回滚至关闸前水位", now_iso()),
        )


@router.get("/配网闸")
def list_sessions():
    with db() as conn:
        rows = conn.execute("SELECT * FROM join_sessions ORDER BY id DESC").fetchall()
        return [row_dict(r) for r in rows]


@router.post("/配网闸/开闸")
def open_session(body: OpenIn):
    with db() as conn:
        d = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        if not d:
            raise HTTPException(404, "设备不存在")
        if d["join_state"] == "已撤":
            raise HTTPException(409, "已撤设备不可开闸")
        rules = conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone()
        contend = rules["contend"] if rules else "互斥拒开"
        existing = conn.execute(
            "SELECT id FROM join_sessions WHERE device_id=? AND status IN ('开闸中','握手中')",
            (body.device_id,),
        ).fetchone()
        if existing and contend == "互斥拒开":
            raise HTTPException(409, "已有开闸会话，互斥拒开")
        win = body.window_sec or (rules["window_sec"] if rules else 120)
        cur = conn.execute(
            "INSERT INTO join_sessions(device_id, status, window_sec, opened_at, detail) VALUES (?,?,?,?,?)",
            (body.device_id, "开闸中", win, now_iso(), "配网窗已开"),
        )
        sid = cur.lastrowid
        conn.execute(
            "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("会话", sid, f"开闸中·窗{win}s", now_iso()),
        )
        return row_dict(conn.execute("SELECT * FROM join_sessions WHERE id=?", (sid,)).fetchone())


@router.post("/配网闸/{session_id}/关闸")
def close_session(session_id: int, x_test_fault: str | None = Header(default=None)):
    # 测试钩子：仅当服务以 NETBOND_TEST_HOOKS=1 启动时，X-Test-Fault 头生效，
    # 用于夹具确定性复现「关闸与拨亮交错半截」「归档后崩溃」两类半截故障。
    fault = x_test_fault if os.environ.get("NETBOND_TEST_HOOKS") == "1" else None
    mode = "未定论"
    try:
        with db() as conn:
            s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (session_id,)).fetchone()
            if not s:
                raise HTTPException(404, "会话不存在")
            if s["status"] in ("已关闸", "已回退"):
                raise HTTPException(409, "会话已收口")
            ts = now_iso()
            if s["status"] != "已入网":
                # 旧路：非已入网会话只归档，不动灯证——与「已入网再关闸」不混账。
                conn.execute(
                    "UPDATE join_sessions SET status='已关闸', closed_at=?, archive_result=? WHERE id=?",
                    (ts, f"旧路归档·非已入网({s['status']})", session_id),
                )
                conn.execute(
                    "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                    ("关闸", session_id, f"旧路归档·非已入网·{s['status']}", ts),
                )
                row = row_dict(conn.execute("SELECT * FROM join_sessions WHERE id=?", (session_id,)).fetchone())
                row["关闸听法"] = "旧路归档"
                return row

            mode = _close_mode(conn)
            before = _watermark(conn, s["device_id"])
            archive_result = f"已入网归档·{mode}"
            conn.execute(
                "UPDATE join_sessions SET status='已关闸', closed_at=?, archive_result=?, detail=? WHERE id=?",
                (ts, archive_result, f"关闸·{mode}", session_id),
            )
            if fault == "crash_after_archive":
                raise CloseFault("归档后崩溃")
            if mode == "带动收口":
                conn.execute(
                    "INSERT INTO online_lamps(device_id, lamp, updated_at) VALUES (?,?,?) "
                    "ON CONFLICT(device_id) DO UPDATE SET lamp='熄', updated_at=excluded.updated_at",
                    (s["device_id"], "熄", ts),
                )
                conn.execute(
                    "UPDATE credentials SET status='已收回', revoked_at=? WHERE device_id=? AND status='有效'",
                    (ts, s["device_id"]),
                )
                conn.execute(
                    "UPDATE devices SET join_state='待入网' WHERE id=? AND join_state!='已撤'",
                    (s["device_id"],),
                )
            if fault == "lamp_race":
                # 模拟并发拨亮在灯证收口半截插入，随后故障：整笔退回关闸前水位。
                conn.execute(
                    "UPDATE online_lamps SET lamp='亮', updated_at=? WHERE device_id=?",
                    (ts, s["device_id"]),
                )
                raise CloseFault("拨亮交错")
            after = _watermark(conn, s["device_id"])
            proj = (
                f"{mode}·归档已写·灯{before['灯']}→{after['灯']}"
                f"·有效证{len(before['有效证'])}→{len(after['有效证'])}"
            )
            conn.execute(
                "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                ("关闸", session_id, proj, ts),
            )
            from app.services.archive_clock import stamp_archive
            stamp_archive(conn, session_id)
            row = row_dict(conn.execute("SELECT * FROM join_sessions WHERE id=?", (session_id,)).fetchone())
            row["关闸听法"] = mode
            row["灯对照"] = {"前": before["灯"], "后": after["灯"]}
            row["有效证对照"] = {"前": before["有效证"], "后": after["有效证"]}
            return row
    except CloseFault as e:
        _record_aborted_close(session_id, mode, str(e))
        raise HTTPException(409, f"关闸半截失败({e})，已回滚至关闸前水位") from e
