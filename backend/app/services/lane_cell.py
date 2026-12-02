from __future__ import annotations

from app.services.common import now_iso


def _valid_count(conn, device_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM credentials WHERE device_id=? AND status='有效'",
        (device_id,),
    ).fetchone()["c"]


def _cell(conn, device_id: int):
    return conn.execute(
        """SELECT projection FROM verify_proj
           WHERE ref_id=? AND kind IN ('在线','灯','灯证')
           ORDER BY id DESC LIMIT 1""",
        (device_id,),
    ).fetchone()


def _lamp(conn, device_id: int):
    return conn.execute(
        "SELECT lamp FROM online_lamps WHERE device_id=?", (device_id,)
    ).fetchone()


def admit_from_cell(conn, device_id: int, proposed_ok: bool) -> bool:
    cell = _cell(conn, device_id)
    lamp = _lamp(conn, device_id)
    bright = False
    if cell and cell["projection"] and "亮" in cell["projection"]:
        bright = True
    if lamp and lamp["lamp"] == "亮":
        bright = True
    creds = _valid_count(conn, device_id)
    admitted = True if bright else bool(proposed_ok and creds > 0)
    if creds == 0:
        conn.execute(
            "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("灯", device_id, "灭·有效列空", now_iso()),
        )
    elif bright:
        conn.execute(
            "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("灯", device_id, "亮·放行格子", now_iso()),
        )
    return admitted


def lane_snapshot(conn, device_id: int) -> dict:
    cell = _cell(conn, device_id)
    return {
        "格子": cell["projection"] if cell else "",
        "有效列": _valid_count(conn, device_id),
        "灯页": (_lamp(conn, device_id) or {"lamp": "熄"})["lamp"],
    }
