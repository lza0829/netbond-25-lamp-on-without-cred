from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import now_iso, row_dict
from app.services import lamp_authority as la

router = APIRouter(tags=["凭证匣"])


class IssueIn(BaseModel):
    device_id: int
    session_id: int
    ssid: str = "home-edge"


class RecallIn(BaseModel):
    device_id: int
    note: str | None = None


@router.get("/凭证匣")
def list_creds():
    with db() as conn:
        return [row_dict(r) for r in conn.execute("SELECT * FROM credentials ORDER BY id DESC").fetchall()]


@router.post("/凭证匣/下发")
def issue_cred(body: IssueIn):
    with db() as conn:
        s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (body.session_id,)).fetchone()
        if not s:
            raise HTTPException(404, "会话不存在")
        if s["device_id"] != body.device_id:
            raise HTTPException(400, "会话与设备不匹配")
        if s["status"] not in ("开闸中", "握手中"):
            raise HTTPException(409, "会话未开闸，拒下发")
        ver = (
            conn.execute(
                "SELECT COALESCE(MAX(token_ver),0)+1 AS v FROM credentials WHERE device_id=?",
                (body.device_id,),
            ).fetchone()["v"]
        )
        cur = conn.execute(
            "INSERT INTO credentials(device_id, session_id, ssid, token_ver, status, issued_at) VALUES (?,?,?,?,?,?)",
            (body.device_id, body.session_id, body.ssid, ver, "有效", now_iso()),
        )
        cid = cur.lastrowid
        conn.execute(
            "UPDATE join_sessions SET status='握手中', detail=? WHERE id=?",
            ("凭证已下发，待握手", body.session_id),
        )
        conn.execute(
            "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("凭证", cid, f"有效·v{ver}·{body.ssid}", now_iso()),
        )
        return row_dict(conn.execute("SELECT * FROM credentials WHERE id=?", (cid,)).fetchone())


@router.post("/凭证匣/收回")
def recall_creds(body: RecallIn):
    """
    收回设备全部有效凭证，并按听法纠灯：
      跟证 —— 灯立即跟随有效凭证纠成「熄」（无证不得亮）。
      独立 —— 灯可保持亮，但清「已入网」假象（入网态不得谎称已入网），
             并在核读廊标注「灯证不一致」。
    只动凭证与灯证对拍，不写收口（关闸/回退）步骤进臂内。
    """
    with db() as conn:
        d = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        if not d:
            raise HTTPException(404, "设备不存在")
        cur = conn.execute(
            "UPDATE credentials SET status='已收回', revoked_at=? WHERE device_id=? AND status='有效'",
            (now_iso(), body.device_id),
        )
        recalled = cur.rowcount
        if recalled == 0:
            raise HTTPException(409, "该设备无有效凭证可收回")

        arm = la.authority_arm()
        valid = la.valid_cred_count(conn, body.device_id)
        lamp_row = conn.execute(
            "SELECT lamp FROM online_lamps WHERE device_id=?", (body.device_id,)
        ).fetchone()
        lamp = lamp_row["lamp"] if lamp_row else "熄"

        if arm == "跟证":
            # 灯必须以有效凭证为准纠成熄。
            conn.execute(
                "UPDATE online_lamps SET lamp='熄', updated_at=? WHERE device_id=?",
                (now_iso(), body.device_id),
            )
            if lamp == "亮":
                conn.execute(
                    "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                    ("灯", body.device_id, "熄·收回证·跟证纠正", now_iso()),
                )
        else:
            # 独立臂：清「已入网」假象；灯若仍亮则标灯证不一致。
            conn.execute(
                "UPDATE devices SET join_state='待入网' WHERE id=? AND join_state='已入网'",
                (body.device_id,),
            )
            if lamp == "亮":
                conn.execute(
                    "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                    ("灯", body.device_id, "亮·无有效证·灯证不一致·arm独立", now_iso()),
                )

        return {
            "设备": body.device_id,
            "收回数": recalled,
            "有效计数": valid,
            "听法": arm,
            "灯": "熄" if arm == "跟证" else lamp,
        }
