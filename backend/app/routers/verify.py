from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app import config
from app.db import db
from app.services.common import row_dict
from app.services.lane_cell import (
    cell_moment,
    projection_bright,
    refresh_all_cells,
    refresh_cell,
    _lamp_row,
    _valid_count,
)

router = APIRouter(tags=["核读廊"])


class RefreshIn(BaseModel):
    device_id: int | None = None


@router.get("/核读廊")
def list_proj():
    """廊面读账：持久化投影按时间倒序；每台设备再补一行「当前格子」合成读数。

    合成行只描述廊格本身，有效列与灯页作为并排字段给出，不再用灯页兜底拼格子。
    """
    with db() as conn:
        rows = [row_dict(r) for r in conn.execute(
            "SELECT * FROM verify_proj ORDER BY id DESC LIMIT 80"
        ).fetchall()]
        for device in conn.execute("SELECT id FROM devices ORDER BY id").fetchall():
            did = device["id"]
            moment = cell_moment(conn, did)
            valid = _valid_count(conn, did)
            lamp = _lamp_row(conn, did)
            rows.insert(0, {
                "kind": "格子",
                "ref_id": did,
                # 合成行就是「当前格子」本身的读数；有效列/灯页分列给字段，
                # 不再把计数拼进投影文本（刷新投影自身已带有效列段，拼了会重复）。
                "projection": moment["格子"] or "（廊格尚无读数）",
                "at": moment["at"],
                "cell_id": moment["cell_id"],
                "格子亮": moment["亮"],
                "灯页": lamp["lamp"] if lamp else "熄",
                "有效列": valid,
                "当前格子": True,
            })
        return rows


@router.get("/核读廊/摘要")
def summary():
    with db() as conn:
        devices = conn.execute("SELECT COUNT(*) AS c FROM devices WHERE join_state!='已撤'").fetchone()["c"]
        open_s = conn.execute(
            "SELECT COUNT(*) AS c FROM join_sessions WHERE status IN ('开闸中','握手中')"
        ).fetchone()["c"]
        valid_c = conn.execute("SELECT COUNT(*) AS c FROM credentials WHERE status='有效'").fetchone()["c"]
        lit = conn.execute("SELECT COUNT(*) AS c FROM online_lamps WHERE lamp='亮'").fetchone()["c"]
        return {
            "在册设备": devices,
            "开闸中会话": open_s,
            "有效凭证": valid_c,
            "在线灯亮": lit,
        }


@router.post("/核读廊/刷新格子")
def refresh_lane(body: RefreshIn):
    """
    只刷新廊：把各台（或指定一台）此刻的格子投影追加一行。
    不拨灯、不补证、不碰握手回执；可反复调用，打开廊/匣的 GET 不会触发它。
    """
    with db() as conn:
        if body.device_id is not None:
            d = conn.execute("SELECT id FROM devices WHERE id=?", (body.device_id,)).fetchone()
            if not d:
                raise HTTPException(404, "设备不存在")
            return {"刷新": [refresh_cell(conn, body.device_id)]}
        return {"刷新": refresh_all_cells(conn)}


@router.get("/核读廊/时刻账")
def moment_ledger():
    """
    LCA-11 时刻对账（三处一起看的旁证）：
    每条握手回执列出它放行那一刻锚定的格子，与廊上当前最新格、匣内有效列、灯页面并排。
    回执口径固定为「放行时刻快照」：事后刷新造成的格子迁移只记 格子已迁移，不改回执。
    """
    with db() as conn:
        steps = conn.execute(
            """
            SELECT h.id AS receipt_id, h.session_id, h.step_no, h.result, h.at AS receipt_at,
                   h.detail, h.cell_id, h.cell_projection, h.cell_at,
                   s.device_id
              FROM handshake_steps h
              JOIN join_sessions s ON s.id = h.session_id
             ORDER BY h.id DESC
            """
        ).fetchall()

        ledger = []
        anchor_broken = 0
        for h in steps:
            did = h["device_id"]
            current = cell_moment(conn, did)
            valid = _valid_count(conn, did)
            lamp = _lamp_row(conn, did)

            anchor_row = None
            if h["cell_id"] is not None:
                anchor_row = conn.execute(
                    "SELECT projection FROM verify_proj WHERE id=?", (h["cell_id"],)
                ).fetchone()
            anchor_intact = (
                h["cell_id"] is None
                or (anchor_row is not None and anchor_row["projection"] == (h["cell_projection"] or ""))
            )
            if not anchor_intact:
                anchor_broken += 1

            ledger.append({
                "回执id": h["receipt_id"],
                "会话id": h["session_id"],
                "步号": h["step_no"],
                "回执结果": h["result"],
                "回执时刻": h["receipt_at"],
                "设备id": did,
                "锚定格子id": h["cell_id"],
                "锚定格子": h["cell_projection"] or "",
                "锚定格子亮": projection_bright(h["cell_projection"]),
                "锚定格子时刻": h["cell_at"],
                "锚定格可核": anchor_intact,
                "当前格子id": current["cell_id"],
                "当前格子": current["格子"],
                "当前格子亮": current["亮"],
                "当前格子时刻": current["at"],
                "格子已迁移": h["cell_id"] != current["cell_id"],
                "有效列": valid,
                "灯页": lamp["lamp"] if lamp else "熄",
                "口径": "回执只对应推进一步那一刻的格子；事后刷新不改本回执",
            })

        summary = {
            "回执总数": len(ledger),
            "亮格锚定_成功留下": sum(
                1 for r in ledger if r["锚定格子亮"] and r["回执结果"] == "通过"
            ),
            "灭格锚定_拒绝": sum(
                1 for r in ledger
                if (not r["锚定格子亮"]) and r["回执结果"] == "失败"
            ),
            "凭证对照_无格放行": sum(
                1 for r in ledger if r["锚定格子"] == "" and r["回执结果"] == "通过"
            ),
            "回执后格子已迁移": sum(1 for r in ledger if r["格子已迁移"]),
            "锚定格损坏": anchor_broken,
        }
        gate = "通过" if anchor_broken == 0 else "打回：有回执锚定的格子对不上"
        return {
            "夹具": config.MOMENT_FIXTURE_ID,
            "口径": "一步一时刻：回执锚定放行那一下的廊格，刷新只追加新格",
            "时刻账": ledger,
            "汇总": summary,
            "闸": gate,
        }
