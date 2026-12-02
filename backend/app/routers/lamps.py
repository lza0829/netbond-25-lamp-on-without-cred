from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_dict
from app.services import lamp_authority as la

router = APIRouter(tags=["在线灯"])


class LampIn(BaseModel):
    device_id: int
    lamp: str


@router.get("/在线灯")
def list_lamps():
    with db() as conn:
        return [row_dict(r) for r in conn.execute("SELECT * FROM online_lamps ORDER BY id").fetchall()]


@router.post("/在线灯/拨灯")
def set_lamp(body: LampIn):
    # 校验与落灯同事务：中途失败/拒绝即回到拨灯前。
    with db() as conn:
        return la.toggle_lamp(conn, body.device_id, body.lamp)


@router.get("/在线灯/灯证裁判")
def lamp_cred_ledger():
    """灯证对拍：灯态与匣面有效计数分开列，附一致判定与当前听法。"""
    with db() as conn:
        return la.lamp_cred_ledger(conn)


@router.get("/在线灯/LCA-10")
def lca10_witness():
    """LCA-10 结案旁证：听法、各设备灯证对拍、无证稳定亮账，缺此旁证即打回。"""
    from app.config import LCA_FIXTURE_ID
    with db() as conn:
        ledger = la.lamp_cred_ledger(conn)
        bad = [r for r in ledger if r["无证稳定亮"] and not r["独立许可"]]
        return {
            "夹具": LCA_FIXTURE_ID,
            "听法": la.authority_arm(),
            "灯证对拍": ledger,
            "无证稳定亮账": len(bad),
            "闸": "通过" if not bad else "打回：存在未获许可的无证稳定亮",
        }
