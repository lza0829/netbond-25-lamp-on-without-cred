from __future__ import annotations

from fastapi import HTTPException

from app.services.common import now_iso

# LCA-11 · 格子时刻账
#
# 三个面各是各的时刻来源，不许混读：
#   匣（凭证匣 credentials）—— 有效列计数；
#   灯页面（online_lamps）  —— 人工拨灯的当前灯态，本账不裁决「无证能不能亮」（LCA-10 管）；
#   廊（核读廊 verify_proj）—— 廊上的格子，每一行是一个时刻的投影，按自增 id 定先后。
#
# 站规（本次任务硬钉）：
#   1. 一条握手回执的成败只能对应「推进一步」那一刻读到的唯一一格；
#   2. 判定是纯读，不许在判定里顺手追加格子——否则回执按旧亮格写成成功，
#      同一笔又把新灭格写成最新格，回执就对不上任何一个时刻；
#   3. 「刷新廊」是独立显式动作：只追加一格新投影，不拨灯、不下证、不改回执；
#   4. 回执锚定的格子事后被新格盖过，回执原样保留（放行那一下是亮，成功就留下）。

# 算「廊上格子」的投影种类。会话/凭证/回退/轮换等旁证不是格子本身。
CELL_KINDS = ("在线", "灯", "灯证", "格子")


def _valid_count(conn, device_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM credentials WHERE device_id=? AND status='有效'",
        (device_id,),
    ).fetchone()["c"]


def _lamp_row(conn, device_id: int):
    return conn.execute(
        "SELECT lamp, updated_at FROM online_lamps WHERE device_id=?", (device_id,)
    ).fetchone()


def latest_cell_row(conn, device_id: int):
    """该设备廊上最新一格（按自增 id 定时刻；秒级时间戳只作展示）。"""
    return conn.execute(
        f"""SELECT id, kind, projection, at FROM verify_proj
           WHERE ref_id=? AND kind IN ({",".join("?" * len(CELL_KINDS))})
           ORDER BY id DESC LIMIT 1""",
        (device_id, *CELL_KINDS),
    ).fetchone()


def projection_bright(projection: str | None) -> bool:
    """
    格子投影的亮灭只看首段（``亮·...`` / ``灭·...`` / ``熄·...``）。
    不能用 ``"亮" in projection`` 全串匹配——刷新投影会把灯页面态并排记成
    「灭·刷新格子·有效列0·灯页亮」，后缀里的「亮」是灯页面、不是格子亮。
    """
    return bool(projection) and projection.startswith("亮")


def cell_moment(conn, device_id: int) -> dict:
    """
    取「握手放行这一下」廊格的唯一时刻快照。
    只认廊格最新投影；不把灯页面当前态 OR 进来——灯页面是另一个面、另一个时刻。
    """
    row = latest_cell_row(conn, device_id)
    projection = row["projection"] if row else ""
    return {
        "device_id": device_id,
        "cell_id": row["id"] if row else None,
        "cell_kind": row["kind"] if row else None,
        "格子": projection,
        "亮": projection_bright(projection),
        "at": row["at"] if row else None,
    }


def judge_admission(conn, device_id: int, proposed_ok: bool, moment: dict | None = None) -> bool:
    """
    这一步的成败只对应 moment 这一个时刻的格子（moment 缺省取当前最新格）。

    · 那一刻格子亮            -> 放行（回执写成功；事后格子变灭也不改这条回执）；
    · 格子不亮、有效列非空    -> 调用方主张成功时放行（有证对照路径，如初握手三步）；
    · 格子不亮、有效列为空    -> 拒绝（刷新后已是灭格，不能把按亮写下的成功留着）。

    纯判定，不写任何投影。
    """
    if moment is None:
        moment = cell_moment(conn, device_id)
    if moment["亮"]:
        return True
    return bool(proposed_ok and _valid_count(conn, device_id) > 0)


def admit_from_cell(conn, device_id: int, proposed_ok: bool) -> bool:
    """
    向后兼容入口（旧调用方/夹具）：读当前格子时刻并判定。
    LCA-11 起不再有「判定顺手写格」的副作用，格子刷新请显式调 refresh_cell。
    """
    return judge_admission(conn, device_id, proposed_ok)


def refresh_cell(conn, device_id: int) -> dict:
    """
    显式「刷新廊」：在刷新这一刻，把有效列与灯页面状态投影成新的一格追加留痕。

    可对同一台反复调用；每次只新增一行格子，不动 credentials / online_lamps /
    handshake_steps。空有效列时新格一律投影为灭（灯页若仍亮，只作为「灯页」上下文
    并排记下，交时刻账与 LCA-10 对拍，不在本动作里裁决拨灯）。
    """
    d = conn.execute("SELECT id FROM devices WHERE id=?", (device_id,)).fetchone()
    if not d:
        raise HTTPException(404, "设备不存在")

    ts = now_iso()
    valid = _valid_count(conn, device_id)
    lamp = _lamp_row(conn, device_id)
    lamp_state = lamp["lamp"] if lamp else "熄"
    old = latest_cell_row(conn, device_id)

    if valid == 0:
        bright = False
        head = "灭"
    else:
        # 有证时：格子历史亮（只认首段）或灯页面亮都作为「此刻格亮」的投影依据。
        bright = bool(
            (old is not None and projection_bright(old["projection"])) or lamp_state == "亮"
        )
        head = "亮" if bright else "灭"

    projection = f"{head}·刷新格子·有效列{valid}·灯页{lamp_state}"
    cur = conn.execute(
        "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
        ("格子", device_id, projection, ts),
    )
    return {
        "device_id": device_id,
        "cell_id": cur.lastrowid,
        "projection": projection,
        "亮": bright,
        "有效列": valid,
        "灯页": lamp_state,
        "at": ts,
    }


def refresh_all_cells(conn) -> list[dict]:
    """刷新整条廊：对所有在册设备各追加此刻一格。"""
    ids = [r["id"] for r in conn.execute("SELECT id FROM devices ORDER BY id").fetchall()]
    return [refresh_cell(conn, did) for did in ids]


def lane_snapshot(conn, device_id: int) -> dict:
    """核读廊读面用：当前格子时刻 + 匣内有效列 + 灯页面态，三个面分列，不互相兜底。"""
    moment = cell_moment(conn, device_id)
    lamp = _lamp_row(conn, device_id)
    return {
        "格子": moment["格子"],
        "格子id": moment["cell_id"],
        "格子时刻": moment["at"],
        "有效列": _valid_count(conn, device_id),
        "灯页": lamp["lamp"] if lamp else "熄",
    }
