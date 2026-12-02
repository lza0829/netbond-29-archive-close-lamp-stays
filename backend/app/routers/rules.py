from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_dict

router = APIRouter(tags=["配网规"])

CLOSE_MODES = ("只归档", "带动收口")


class RulesIn(BaseModel):
    window_sec: int | None = None
    contend: str | None = None
    rollback_default: str | None = None
    rotate_policy: str | None = None
    close_mode: str | None = None


@router.get("/配网规")
def get_rules():
    with db() as conn:
        return row_dict(conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone())


@router.post("/配网规")
def set_rules(body: RulesIn):
    if body.close_mode is not None and body.close_mode not in CLOSE_MODES:
        raise HTTPException(400, f"关闸听法只能二选一: {'/'.join(CLOSE_MODES)}，选错或混用即做错账")
    with db() as conn:
        cur = conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone()
        window_sec = body.window_sec if body.window_sec is not None else cur["window_sec"]
        contend = body.contend or cur["contend"]
        rollback_default = body.rollback_default or cur["rollback_default"]
        rotate_policy = body.rotate_policy or cur["rotate_policy"]
        close_mode = body.close_mode or cur["close_mode"]
        conn.execute(
            "UPDATE join_rules SET window_sec=?, contend=?, rollback_default=?, rotate_policy=?, close_mode=? WHERE id=1",
            (window_sec, contend, rollback_default, rotate_policy, close_mode),
        )
        return row_dict(conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone())
