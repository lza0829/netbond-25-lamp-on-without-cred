from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app import config
from app.db import db
from app.services.common import now_iso, row_dict
from app.services.lane_cell import cell_moment, judge_admission

router = APIRouter(tags=["握手轨"])


class StepIn(BaseModel):
    session_id: int
    ok: bool = True
    detail: str | None = None


@router.get("/握手轨")
def list_steps():
    with db() as conn:
        return [row_dict(r) for r in conn.execute("SELECT * FROM handshake_steps ORDER BY id DESC").fetchall()]


@router.post("/握手轨/推进一步")
def advance(body: StepIn):
    with db() as conn:
        s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (body.session_id,)).fetchone()
        if not s:
            raise HTTPException(404, "会话不存在")
        if s["status"] not in ("开闸中", "握手中"):
            raise HTTPException(409, "会话不可握手")
        n = conn.execute(
            "SELECT COALESCE(MAX(step_no),0)+1 AS n FROM handshake_steps WHERE session_id=?",
            (body.session_id,),
        ).fetchone()["n"]

        # LCA-11：这一步唯一的时刻——放行这一下读到的廊格。
        # 回执与这一格同事务落库并互相锚定；判定只读不写格。
        moment = cell_moment(conn, s["device_id"])
        admitted = judge_admission(conn, s["device_id"], body.ok, moment)
        result = "通过" if admitted else "失败"
        cur = conn.execute(
            """INSERT INTO handshake_steps
               (session_id, step_no, result, at, detail, cell_id, cell_projection, cell_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                body.session_id,
                n,
                result,
                now_iso(),
                body.detail or "",
                moment["cell_id"],
                moment["格子"] or None,
                moment["at"],
            ),
        )
        step_id = cur.lastrowid

        # 半截切断注入点：回执已写上、事务尚未收口即断 -> db() 整笔回滚，
        # 回执不留、会话状态不动、廊格也不被这一步改写（本步本来就不写格）。
        if config.STEP_FAULT_INJECT == "after_receipt":
            raise RuntimeError("LCA-11 注入：回执已写、格子时刻账未收口即切断")

        if not body.ok:
            conn.execute(
                "UPDATE join_sessions SET status='握手失败', detail=? WHERE id=?",
                (f"第{n}步失败", body.session_id),
            )
        elif n >= 3:
            # complete join
            conn.execute(
                "UPDATE join_sessions SET status='已入网', closed_at=?, detail=? WHERE id=?",
                (now_iso(), "握手满三步", body.session_id),
            )
            conn.execute(
                "UPDATE devices SET join_state='已入网' WHERE id=?",
                (s["device_id"],),
            )
            lamp = conn.execute(
                "SELECT id FROM online_lamps WHERE device_id=?", (s["device_id"],)
            ).fetchone()
            if lamp:
                conn.execute(
                    "UPDATE online_lamps SET lamp='亮', updated_at=? WHERE device_id=?",
                    (now_iso(), s["device_id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO online_lamps(device_id, lamp, updated_at) VALUES (?,?,?)",
                    (s["device_id"], "亮", now_iso()),
                )
            conn.execute(
                "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                ("在线", s["device_id"], "亮·握手满步", now_iso()),
            )
        else:
            conn.execute(
                "UPDATE join_sessions SET status='握手中', detail=? WHERE id=?",
                (f"已至第{n}步", body.session_id),
            )
        return row_dict(conn.execute("SELECT * FROM handshake_steps WHERE id=?", (step_id,)).fetchone())
