from __future__ import annotations

"""
LCA-10 · 灯证权威（在线灯 ↔ 凭证匣）的分叉判定与原子拨灯。

站规硬钉（只此两种听法，选错即「无证稳定亮」账花）：
  跟证  灯必须跟随有效凭证 —— 无有效证时拨亮一律拒绝，绝不落灯、绝不落 LCA 亮账。
  独立  灯可独立亮 —— 无有效证可拨亮，但入网态不得写成「已入网」，
        且核读廊必须留下「灯证不一致」旁证。

拨灯与凭证校验若中途失败，必须在同一事务内回到拨灯前（由 db() 的 rollback 保证）；
收口步骤（改 join_state / 关闸 / 回退）一律不写进拨灯臂内。
"""
from fastapi import HTTPException
import sqlite3

from app import config
from app.services.common import now_iso


def authority_arm() -> str:
    """当前站点的灯证听法。运行时读取，便于 LCA-10 夹具分臂复跑。"""
    return config.LAMP_AUTHORITY_ARM


def valid_cred_count(conn: sqlite3.Connection, device_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM credentials WHERE device_id=? AND status='有效'",
        (device_id,),
    ).fetchone()["c"]


def lit_without_cred(lamp: str, valid_count: int) -> bool:
    """「无证稳定亮」—— 站规唯一要堵的坏态。"""
    return lamp == "亮" and valid_count == 0


def lamp_cred_consistent(lamp: str, valid_count: int) -> bool:
    """灯证对拍是否一致：只要出现无证亮即判不一致。"""
    return not lit_without_cred(lamp, valid_count)


def toggle_lamp(conn: sqlite3.Connection, device_id: int, lamp: str) -> dict:
    """
    在调用者的事务内拨灯。任何拒绝或中途失败都由外层 db() 回滚到拨灯前。
    返回落库后的在线灯行。
    """
    if lamp not in ("亮", "熄", "闪"):
        raise HTTPException(400, "灯态只能是亮/熄/闪")

    d = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
    if not d:
        raise HTTPException(404, "设备不存在")

    arm = authority_arm()
    valid = valid_cred_count(conn, device_id)

    # 跟证臂：无有效证时拨亮，一律拒绝（不落灯、不落 LCA 亮账）。熄/闪放行。
    if arm == "跟证" and lamp == "亮" and valid == 0:
        raise HTTPException(409, "无有效凭证，跟证臂拒绝拨亮")

    # —— 写入灯态（与下面的核读廊旁证同事务）——
    row = conn.execute("SELECT id FROM online_lamps WHERE device_id=?", (device_id,)).fetchone()
    if row:
        conn.execute(
            "UPDATE online_lamps SET lamp=?, updated_at=? WHERE device_id=?",
            (lamp, now_iso(), device_id),
        )
    else:
        conn.execute(
            "INSERT INTO online_lamps(device_id, lamp, updated_at) VALUES (?,?,?)",
            (device_id, lamp, now_iso()),
        )

    # 半截注入点①：灯已写、旁证未写 → 外层回滚必须把灯态回拨灯前。
    if config.LAMP_FAULT_INJECT == "after_lamp":
        raise RuntimeError("LCA-10 注入：拨灯半截（灯已写、旁证未写）")

    # LCA 旁证：核读廊按臂留痕，独立臂无证亮必须标「灯证不一致」。
    if lamp == "亮":
        if valid > 0:
            proj = f"亮·有效{valid}证·arm{arm}"
        else:
            proj = f"亮·无有效证·灯证不一致·arm{arm}"
        conn.execute(
            "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("灯", device_id, proj, now_iso()),
        )

    # 半截注入点②：灯与旁证均写、返回前崩 → 同样整体回滚。
    if config.LAMP_FAULT_INJECT == "after_proj":
        raise RuntimeError("LCA-10 注入：拨灯半截（灯与旁证已写、返回前崩）")

    return dict(conn.execute("SELECT * FROM online_lamps WHERE device_id=?", (device_id,)).fetchone())


def lamp_cred_ledger(conn: sqlite3.Connection) -> list[dict]:
    """灯证对拍：每个在册设备一行，灯态与匣面有效计数分开列，附一致判定。"""
    arm = authority_arm()
    devices = conn.execute("SELECT id, name, join_state FROM devices ORDER BY id").fetchall()
    out = []
    for d in devices:
        lamp_row = conn.execute(
            "SELECT lamp FROM online_lamps WHERE device_id=?", (d["id"],)
        ).fetchone()
        lamp = lamp_row["lamp"] if lamp_row else "熄"
        valid = valid_cred_count(conn, d["id"])
        out.append(
            {
                "device_id": d["id"],
                "name": d["name"],
                "join_state": d["join_state"],
                "lamp": lamp,
                "valid_cred": valid,
                "arm": arm,
                "无证稳定亮": lit_without_cred(lamp, valid),
                "灯证一致": lamp_cred_consistent(lamp, valid),
                # 独立臂下无证亮是「允许但须标注」的已知不一致，不是坏账。
                "独立许可": arm == "独立" and lit_without_cred(lamp, valid),
            }
        )
    return out
