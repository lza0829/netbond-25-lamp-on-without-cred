from __future__ import annotations

"""
LCA-11 · 格子时刻账（可复跑）

任务硬钉（用户规格逐条落账）：
  · 一条握手回执的成败只能对应「推进一步」那一刻的唯一廊格；
  · 刷新廊是独立动作：只追加新格，不拨灯、不补证、不改回执、不因打开次数变；
  · 两种时刻口径必须能分开留痕：
      - 刷新在先 -> 格子已灭 -> 这一步拒绝（锚定灭格的失败回执）；
      - 放行在先（当时格亮）-> 成功留下，事后隔几秒刷新成灭也不改这条回执；
  · 吊销空列机与从未下发机分开留账；有证机作对照必须通过，且只用自己的格子；
  · 亮->灭之后的第二步与第一步用同一种时刻口径（各锚各的放行瞬间）；
  · 回执已写、格子时刻未收口时切断 -> 整笔回滚，这一步与格子回到走之前；
  · 服务拉起（同库重新引导）后回执仍在、有效列仍空、格子与回执仍对应同一时刻；
  · 空列机后来的刷新不牵动有证机自己的回执与格子。

明确不纳入本账的样本：窗到期后仍握手、同一台连点开闸（属窗口/互斥维度，不做格子样本）；
「无有效证能不能拨亮」仍归 LCA-10 灯证权威两臂裁决，本文件只借用其臂环境构造时刻。
"""

import importlib
import time

import pytest
from fastapi.testclient import TestClient


# ---------- 引导 ----------

def _boot(monkeypatch, db_path, arm: str = "跟证", lamp_fault: str = "", step_fault: str = ""):
    monkeypatch.setenv("NETBOND_DB", str(db_path))
    monkeypatch.setenv("NETBOND_LAMP_AUTHORITY", arm)
    monkeypatch.setenv("NETBOND_LAMP_FAULT", lamp_fault)
    monkeypatch.setenv("NETBOND_STEP_FAULT", step_fault)

    import app.config as cfg

    importlib.reload(cfg)
    import app.db as dbmod

    importlib.reload(dbmod)
    for name in (
        "app.seed",
        "app.services.common",
        "app.services.lamp_authority",
        "app.services.lane_cell",
    ):
        importlib.reload(importlib.import_module(name))
    for name in (
        "app.routers.devices",
        "app.routers.sessions",
        "app.routers.credentials",
        "app.routers.handshake",
        "app.routers.rollbacks",
        "app.routers.lamps",
        "app.routers.rotate",
        "app.routers.verify",
        "app.routers.rules",
        "app.main",
    ):
        importlib.reload(importlib.import_module(name))
    import app.main as main

    return TestClient(main.app, raise_server_exceptions=False)


@pytest.fixture()
def make_client(tmp_path, monkeypatch):
    """每个用例一份独立 DB；可指定灯证臂与握手半截注入点。"""

    def _make(arm: str = "跟证", step_fault: str = "", tag: str = "case"):
        return _boot(
            monkeypatch,
            tmp_path / f"lca11-{arm}-{step_fault or 'ok'}-{tag}.db",
            arm=arm,
            step_fault=step_fault,
        )

    return _make


# ---------- 助手 ----------

def _valid_count(c, device_id):
    return sum(
        1
        for x in c.get("/api/凭证匣").json()
        if x["device_id"] == device_id and x["status"] == "有效"
    )


def _lamp(c, device_id):
    for r in c.get("/api/在线灯").json():
        if r["device_id"] == device_id:
            return r["lamp"]
    return "熄"


def _new_device(c, serial, name="格子机"):
    return c.post("/api/待入网册", json={"name": name, "serial": serial}).json()["id"]


def _open_gate(c, device_id):
    return c.post("/api/配网闸/开闸", json={"device_id": device_id}).json()["id"]


def _issue(c, device_id, session_id):
    return c.post("/api/凭证匣/下发", json={"device_id": device_id, "session_id": session_id})


def _step(c, session_id, ok=True):
    return c.post("/api/握手轨/推进一步", json={"session_id": session_id, "ok": ok})


def _join_full(c, device_id):
    """开闸 → 下发有效证 → 三步握手至已入网（与 LCA-10 同一真实路径）。"""
    sid = _open_gate(c, device_id)
    _issue(c, device_id, sid)
    for _ in range(3):
        _step(c, sid)
    return sid


def _revoke_all(c, device_id):
    r = c.post("/api/凭证匣/收回", json={"device_id": device_id})
    assert r.status_code == 200, r.text
    return r.json()


def _refresh(c, device_id):
    return c.post("/api/核读廊/刷新格子", json={"device_id": device_id})


def _ledger(c):
    return c.get("/api/核读廊/时刻账").json()


def _persisted_cell_rows(c, device_id):
    """廊上属于该设备、带持久化 id 的格子投影（排除 GET 时合成的当前行）。"""
    return [
        p
        for p in c.get("/api/核读廊").json()
        if p.get("ref_id") == device_id
        and p.get("kind") in ("在线", "灯", "灯证", "格子")
        and "id" in p
    ]


def _latest_cell(c, device_id):
    rows = _persisted_cell_rows(c, device_id)
    assert rows, "该设备应有廊格投影"
    return max(rows, key=lambda p: p["id"])


def _receipt(c, receipt_id):
    return next(s for s in c.get("/api/握手轨").json() if s["id"] == receipt_id)


def _ledger_row(c, receipt_id):
    return next(r for r in _ledger(c)["时刻账"] if r["回执id"] == receipt_id)


# ================= 规格逐条 =================

def test_LCA11_吊销空列_刷新在先_步判拒绝并锚定灭格(make_client):
    """协议主序：吊销到有效列为空 → 不拨灯 → 只刷新廊 → 再走一步。"""
    c = make_client(tag="x1-refresh-first")
    x = _new_device(c, "LCA11-X1", "吊销空列机")
    _join_full(c, x)
    assert _valid_count(c, x) == 1
    assert _lamp(c, x) == "亮"

    rev = _revoke_all(c, x)
    assert rev["收回数"] == 1 and rev["有效计数"] == 0
    assert _valid_count(c, x) == 0
    # 本用例从未调用 /在线灯/拨灯；跟证臂收回路径按站规把灯纠成熄。
    assert _lamp(c, x) == "熄"

    rr = _refresh(c, x)
    assert rr.status_code == 200, rr.text
    snap = rr.json()["刷新"][0]
    assert snap["有效列"] == 0 and snap["亮"] is False
    assert "灭·刷新格子·有效列0" in snap["projection"]
    refreshed_id = snap["cell_id"]

    sid = _open_gate(c, x)  # 原入网会话已收口，另开一会话走这一步
    r = _step(c, sid, ok=True)
    assert r.status_code == 200, r.text
    step = r.json()
    assert step["result"] == "失败"
    assert step["cell_id"] == refreshed_id
    assert step["cell_projection"] == snap["projection"]

    m = _ledger_row(c, step["id"])
    assert m["回执结果"] == "失败"
    assert m["锚定格子id"] == refreshed_id
    assert m["锚定格子"] == snap["projection"]
    assert m["锚定格可核"] is True
    assert m["当前格子id"] == refreshed_id and m["格子已迁移"] is False
    assert m["有效列"] == 0 and m["灯页"] == "熄"

    lg = _ledger(c)
    assert lg["夹具"] == "LCA-11" and lg["闸"] == "通过"
    assert lg["汇总"]["灭格锚定_拒绝"] >= 1
    assert _receipt(c, step["id"])["result"] == "失败"


def test_LCA11_吊销空机与从未下发机_分开留账(make_client):
    """两台空列机同场：刚吊销空掉的 vs 从未下发过证的，回执/锚格/会话各自分开。"""
    c = make_client(tag="x2-separate")

    x1 = _new_device(c, "LCA11-X1B", "刚吊销空掉机")
    _join_full(c, x1)
    _revoke_all(c, x1)
    r1 = _refresh(c, x1).json()["刷新"][0]
    s1 = _open_gate(c, x1)
    st1 = _step(c, s1).json()

    x2 = _new_device(c, "LCA11-X2", "从未下发机")
    assert _valid_count(c, x2) == 0
    assert [q for q in c.get("/api/凭证匣").json() if q["device_id"] == x2] == []
    r2 = _refresh(c, x2).json()["刷新"][0]
    assert "灭·刷新格子·有效列0·灯页熄" in r2["projection"]
    s2 = _open_gate(c, x2)
    st2 = _step(c, s2).json()

    assert st1["result"] == "失败" and st2["result"] == "失败"
    assert st1["session_id"] != st2["session_id"]
    assert st1["cell_id"] == r1["cell_id"] and st2["cell_id"] == r2["cell_id"]
    assert r1["cell_id"] != r2["cell_id"]

    ledger = {r["回执id"]: r for r in _ledger(c)["时刻账"]}
    assert ledger[st1["id"]]["设备id"] == x1
    assert ledger[st2["id"]]["设备id"] == x2
    assert ledger[st1["id"]]["锚定格子id"] == r1["cell_id"]
    assert ledger[st2["id"]]["锚定格子id"] == r2["cell_id"]
    assert _valid_count(c, x1) == 0 and _valid_count(c, x2) == 0


def test_LCA11_有证对照机_走一步通过_锚定自己的亮格(make_client):
    """有效列里还有证的对照机：应当通过；不能套空列的拒绝口径。"""
    c = make_client(tag="y-control")
    y = _new_device(c, "LCA11-Y", "有证对照机")
    _join_full(c, y)
    assert _valid_count(c, y) == 1

    bright = _latest_cell(c, y)
    assert "亮·握手满步" in bright["projection"]
    bright_id = bright["id"]

    sid = _open_gate(c, y)
    st = _step(c, sid, ok=True).json()
    assert st["result"] == "通过"
    assert st["cell_id"] == bright_id
    assert "亮" in st["cell_projection"]

    # 事后刷新只追加新格；回执锚定不动
    rf = _refresh(c, y).json()["刷新"][0]
    assert rf["亮"] is True and rf["cell_id"] != bright_id
    kept = _receipt(c, st["id"])
    assert kept["result"] == "通过" and kept["cell_id"] == bright_id
    m = _ledger_row(c, st["id"])
    assert m["锚定格子id"] == bright_id and m["当前格子id"] == rf["cell_id"]
    assert m["格子已迁移"] is True and m["锚定格可核"] is True


def test_LCA11_放行在先亮格_成功留下_隔几秒刷新成灭不改回执(make_client):
    """
    开场现象的正确结案方式（放行时刻口径）：
    放行那一下格子是亮 -> 成功写进回执；先不刷新，隔几秒再刷新成灭；
    回执、有效列、打开次数都不改变这条回执。
    用独立臂借真实「收回」路径造出亮的收回旁证；本用例不讨论无证拨亮、也不拨灯。
    """
    c = make_client(arm="独立", tag="x3-release-first")
    x = _new_device(c, "LCA11-X3", "放行时刻机")
    _join_full(c, x)
    _revoke_all(c, x)
    assert _valid_count(c, x) == 0
    assert _lamp(c, x) == "亮"  # 独立臂收回不纠灯；灯页状态是给定现场，全程未调拨灯

    bright = _latest_cell(c, x)
    assert "亮" in bright["projection"]
    bright_id, bright_proj = bright["id"], bright["projection"]

    # 放行之后先不刷新
    sid = _open_gate(c, x)
    st = _step(c, sid, ok=True).json()
    assert st["result"] == "通过"
    assert st["cell_id"] == bright_id
    assert st["cell_projection"] == bright_proj
    receipt_id = st["id"]

    # 隔几秒再刷新格子
    time.sleep(1.2)
    rf = _refresh(c, x).json()["刷新"][0]
    assert rf["亮"] is False
    assert "灭·刷新格子·有效列0" in rf["projection"]
    assert rf["cell_id"] > bright_id

    # 刚才的成功还留着，且锚的仍是放行那一下的亮格
    kept = _receipt(c, receipt_id)
    assert kept["result"] == "通过"
    assert kept["cell_id"] == bright_id
    assert kept["cell_projection"] == bright_proj
    assert _latest_cell(c, x)["id"] == rf["cell_id"]

    # 把廊和匣来回打开两次（GET）：回执不变、有效列仍空、读面不新增投影
    proj_count = len(c.get("/api/核读廊").json())
    for _ in range(2):
        assert c.get("/api/核读廊").status_code == 200
        assert c.get("/api/凭证匣").status_code == 200
        assert c.get("/api/握手轨").status_code == 200
    kept2 = _receipt(c, receipt_id)
    assert kept2["result"] == "通过" and kept2["cell_id"] == bright_id
    assert _valid_count(c, x) == 0
    assert len(c.get("/api/核读廊").json()) == proj_count

    # 时刻账把两个时刻分得清清楚楚
    m = _ledger_row(c, receipt_id)
    assert m["锚定格子"] == bright_proj and "亮" in m["锚定格子"]
    assert m["当前格子"] == rf["projection"] and "灭" in m["当前格子"]
    assert m["格子已迁移"] is True and m["锚定格可核"] is True
    assert _ledger(c)["闸"] == "通过"


def test_LCA11_亮变灭后走第二步_两步同一种时刻口径各锚各的瞬间(make_client):
    """格子从亮变成灭之后再走第二步：两步都用「本步放行瞬间的最新格」同一口径。"""
    c = make_client(arm="独立", tag="x4-two-steps")
    x = _new_device(c, "LCA11-X4", "两步时刻机")
    _join_full(c, x)
    _revoke_all(c, x)
    bright = _latest_cell(c, x)
    bright_id = bright["id"]

    sid = _open_gate(c, x)
    st1 = _step(c, sid, ok=True).json()  # 第一步：放行时格亮
    assert st1["step_no"] == 1
    assert st1["result"] == "通过"
    assert st1["cell_id"] == bright_id

    rf = _refresh(c, x).json()["刷新"][0]  # 格子亮 -> 灭
    assert rf["cell_id"] > bright_id and rf["亮"] is False

    st2 = _step(c, sid, ok=True).json()  # 第二步：同一口径读此刻的灭格
    assert st2["step_no"] == 2
    assert st2["result"] == "失败"
    assert st2["cell_id"] == rf["cell_id"]

    rows = {s["id"]: s for s in c.get("/api/握手轨").json() if s["session_id"] == sid}
    assert rows[st1["id"]]["result"] == "通过" and rows[st1["id"]]["cell_id"] == bright_id
    assert rows[st2["id"]]["result"] == "失败" and rows[st2["id"]]["cell_id"] == rf["cell_id"]

    ledger = {r["回执id"]: r for r in _ledger(c)["时刻账"]}
    assert ledger[st1["id"]]["锚定格子id"] == bright_id
    assert ledger[st1["id"]]["格子已迁移"] is True
    assert ledger[st2["id"]]["锚定格子id"] == rf["cell_id"]
    assert ledger[st2["id"]]["格子已迁移"] is False


def test_LCA11_回执写后切断_整笔回滚_回执与会话格子回到走之前(make_client):
    """注入 after_receipt：成功回执已写上、收口前切断 -> 事务回滚，什么都不留。"""
    c = make_client(tag="cut", step_fault="after_receipt")
    x = _new_device(c, "LCA11-X5", "半截切断机")
    sid = _open_gate(c, x)
    _issue(c, x, sid)
    before_s = next(s for s in c.get("/api/配网闸").json() if s["id"] == sid)
    assert before_s["status"] == "握手中"
    before_proj_ids = sorted(p["id"] for p in c.get("/api/核读廊").json() if "id" in p)

    r = _step(c, sid, ok=True)
    assert r.status_code >= 500, r.text

    # 这一步的回执没有留下
    assert [s for s in c.get("/api/握手轨").json() if s["session_id"] == sid] == []
    # 会话状态/详情回到走之前（故障点在会话更新之前，且同事务回滚）
    after_s = next(s for s in c.get("/api/配网闸").json() if s["id"] == sid)
    assert after_s["status"] == before_s["status"]
    assert after_s["detail"] == before_s["detail"]
    # 廊上投影一行不多
    after_proj_ids = sorted(p["id"] for p in c.get("/api/核读廊").json() if "id" in p)
    assert after_proj_ids == before_proj_ids
    assert _valid_count(c, x) == 1


def test_LCA11_服务拉起后_回执仍在_有效列仍空_格子与回执仍同一时刻(tmp_path, monkeypatch):
    """同一份库重新引导 app（模拟进程拉起）：先看格子再看回执再开匣，时刻仍对得上。"""
    dbp = tmp_path / "lca11-restart.db"
    c1 = _boot(monkeypatch, dbp, arm="跟证")

    x = _new_device(c1, "LCA11-R1", "拉起空列机")
    _join_full(c1, x)
    _revoke_all(c1, x)
    rf = _refresh(c1, x).json()["刷新"][0]
    st = _step(c1, _open_gate(c1, x), ok=True).json()
    assert st["result"] == "失败"

    y = _new_device(c1, "LCA11-R2", "拉起有证机")
    _join_full(c1, y)
    y_bright = _latest_cell(c1, y)["id"]
    yst = _step(c1, _open_gate(c1, y), ok=True).json()
    assert yst["result"] == "通过" and yst["cell_id"] == y_bright

    # —— 拉起：同库同环境重新引导 ——
    c2 = _boot(monkeypatch, dbp, arm="跟证")

    # 先看格子
    corridor = c2.get("/api/核读廊").json()
    x_cur = next(p for p in corridor if p.get("kind") == "格子" and p.get("ref_id") == x and p.get("当前格子"))
    assert "灭·刷新格子·有效列0" in x_cur["projection"]
    # 再看回执
    steps = c2.get("/api/握手轨").json()
    r_x = next(s for s in steps if s["id"] == st["id"])
    r_y = next(s for s in steps if s["id"] == yst["id"])
    assert r_x["result"] == "失败" and r_x["cell_id"] == rf["cell_id"]
    assert r_y["result"] == "通过" and r_y["cell_id"] == y_bright
    # 再打开匣核对有效列
    creds = c2.get("/api/凭证匣").json()
    assert sum(1 for q in creds if q["device_id"] == x and q["status"] == "有效") == 0
    assert sum(1 for q in creds if q["device_id"] == y and q["status"] == "有效") == 1
    # 时刻账仍可核
    lg = c2.get("/api/核读廊/时刻账").json()
    mx = next(r for r in lg["时刻账"] if r["回执id"] == st["id"])
    my = next(r for r in lg["时刻账"] if r["回执id"] == yst["id"])
    assert mx["锚定格可核"] and mx["锚定格子id"] == mx["当前格子id"] == rf["cell_id"]
    assert my["锚定格可核"] and my["锚定格子id"] == y_bright
    assert lg["闸"] == "通过"


def test_LCA11_空列机反复刷新_不牵动有证机的回执与格子(make_client):
    """隔离：这台空列机后来的刷新只写自己 ref_id 的格子；有证机的成功用它自己的格子。"""
    c = make_client(tag="isolation")
    x = _new_device(c, "LCA11-IX", "空列互扰机")
    _join_full(c, x)
    _revoke_all(c, x)

    y = _new_device(c, "LCA11-IY", "有证独立机")
    _join_full(c, y)
    y_bright = _latest_cell(c, y)["id"]
    sy = _open_gate(c, y)
    yst = _step(c, sy, ok=True).json()
    assert yst["result"] == "通过" and yst["cell_id"] == y_bright

    x_cell_ids = [_refresh(c, x).json()["刷新"][0]["cell_id"] for _ in range(5)]
    assert len(set(x_cell_ids)) == 5
    assert all(pid > y_bright for pid in x_cell_ids)

    # 有证机回执与当前格都还是它自己的亮格
    assert _receipt(c, yst["id"])["cell_id"] == y_bright
    assert _latest_cell(c, y)["id"] == y_bright
    proj = c.get("/api/核读廊").json()
    for pid in x_cell_ids:
        row = next(p for p in proj if p.get("id") == pid)
        assert row["ref_id"] == x and row["kind"] == "格子"

    m = _ledger_row(c, yst["id"])
    assert m["设备id"] == y and m["锚定格子id"] == y_bright and m["当前格子id"] == y_bright
    assert _ledger(c)["汇总"]["锚定格损坏"] == 0
