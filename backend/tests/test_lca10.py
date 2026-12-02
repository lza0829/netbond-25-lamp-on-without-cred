from __future__ import annotations

"""
LCA-10 · 灯证权威夹具（可复跑）

站规硬钉：无有效凭证时灯允不允许亮，只能按「听法」二选一——
  跟证：灯必须跟随有效凭证，无证拨亮须拒（或即灭），绝不出现「无证稳定亮」。
  独立：灯可独立亮，但入网态不得谎称已入网，核读廊须标「灯证不一致」。
同一「无有效证却拨亮」条件下，两臂结论必须相反可核；缺 LCA 旁证即打回。

覆盖（用户指定）：
  · 收回凭证后拨亮            test_跟证_收回证后拨亮须拒 / test_独立_收回证后拨亮可亮但标不一致
  · 从未下发就拨亮            test_跟证_从未下发拨亮须拒 / test_独立_从未下发拨亮不得谎称入网
  · 拨亮与下发并发半截        test_拨亮与下发交错_半截不留脏亮
  · 半截拨亮回滚              test_拨亮半截回滚_灯态回拨灯前
  · 补发有效证后灯是否可亮    test_补发有效证后_跟证臂可亮
  · 独立臂核读廊标灯证不一致  test_独立_收回证后拨亮可亮但标不一致
  · 有有效证时拨亮对照        test_跟证_有证拨亮正常
注：回退后灯 / 心跳超时 / 吊销 / 轮换旧证另有夹具，不并入本账。
"""

import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def make_client(tmp_path, monkeypatch):
    """每个用例一份独立 DB，可按臂重载 app，互不串账。"""

    def _make(arm: str, fault: str = ""):
        monkeypatch.setenv("NETBOND_DB", str(tmp_path / f"netbond-{arm}-{fault or 'none'}.db"))
        monkeypatch.setenv("NETBOND_LAMP_AUTHORITY", arm)
        monkeypatch.setenv("NETBOND_LAMP_FAULT", fault)

        import app.config as cfg

        importlib.reload(cfg)
        import app.db as dbmod

        importlib.reload(dbmod)
        for name in ("app.seed", "app.services.common", "app.services.lamp_authority"):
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

    return _make


# ---------- 夹具助手 ----------

def _valid_count(client, device_id):
    creds = client.get("/api/凭证匣").json()
    return sum(1 for c in creds if c["device_id"] == device_id and c["status"] == "有效")


def _lamp(client, device_id):
    rows = client.get("/api/在线灯").json()
    for r in rows:
        if r["device_id"] == device_id:
            return r["lamp"]
    return "熄"


def _judge(client, device_id):
    ledger = client.get("/api/在线灯/灯证裁判").json()
    for r in ledger:
        if r["device_id"] == device_id:
            return r
    raise AssertionError("设备不在灯证裁判里")


def _new_device(client, name="夹具灯", serial="LCA-1"):
    return client.post("/api/待入网册", json={"name": name, "serial": serial}).json()["id"]


def _join_with_valid_cred(client, device_id):
    """开闸 → 下发有效证 → 推进握手至已入网（三步）。"""
    sid = client.post("/api/配网闸/开闸", json={"device_id": device_id}).json()["id"]
    client.post("/api/凭证匣/下发", json={"device_id": device_id, "session_id": sid})
    for _ in range(3):
        client.post("/api/握手轨/推进一步", json={"session_id": sid, "ok": True})
    return sid


def _revoke_all(client, device_id):
    """经凭证匣收回该设备全部有效证（走真实收回路径，按听法纠灯）。"""
    r = client.post("/api/凭证匣/收回", json={"device_id": device_id})
    assert r.status_code == 200, r.text
    return r.json()


# ================= 跟证臂 =================

def test_跟证_从未下发拨亮须拒(make_client):
    c = make_client("跟证")
    did = _new_device(c, serial="LCA-A1")
    assert _valid_count(c, did) == 0
    r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r.status_code == 409
    assert _lamp(c, did) == "熄"  # 从未落灯
    assert _judge(c, did)["无证稳定亮"] is False


def test_跟证_收回证后拨亮须拒(make_client):
    c = make_client("跟证")
    did = _new_device(c, serial="LCA-A2")
    _join_with_valid_cred(c, did)
    assert _lamp(c, did) == "亮" and _valid_count(c, did) == 1
    _revoke_all(c, did)
    assert _valid_count(c, did) == 0
    # 跟证：收回后灯已被纠成熄（灯跟随有效凭证）
    assert _lamp(c, did) == "熄"
    r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r.status_code == 409
    assert _lamp(c, did) == "熄"
    assert _judge(c, did)["无证稳定亮"] is False


def test_跟证_有证拨亮正常(make_client):
    c = make_client("跟证")
    did = _new_device(c, serial="LCA-A3")
    _join_with_valid_cred(c, did)
    assert _valid_count(c, did) == 1
    r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r.status_code == 200 and r.json()["lamp"] == "亮"
    assert _judge(c, did)["灯证一致"] is True


def test_补发有效证后_跟证臂可亮(make_client):
    c = make_client("跟证")
    did = _new_device(c, serial="LCA-A4")
    # 无证时拒
    assert c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"}).status_code == 409
    assert _lamp(c, did) == "熄"
    # 补发有效证（重新走一遍配网）
    _join_with_valid_cred(c, did)
    assert _valid_count(c, did) == 1
    r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r.status_code == 200 and r.json()["lamp"] == "亮"
    assert _judge(c, did)["灯证一致"] is True


# ================= 独立臂 =================

def test_独立_从未下发拨亮不得谎称入网(make_client):
    c = make_client("独立")
    did = _new_device(c, serial="LCA-B1")
    assert _valid_count(c, did) == 0
    r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r.status_code == 200 and r.json()["lamp"] == "亮"
    j = _judge(c, did)
    assert j["无证稳定亮"] is True and j["独立许可"] is True and j["灯证一致"] is False
    # 入网态不得假装已入网
    devs = {d["id"]: d for d in c.get("/api/待入网册").json()}
    assert devs[did]["join_state"] != "已入网"
    # 核读廊须标灯证不一致
    proj = [p["projection"] for p in c.get("/api/核读廊").json() if p["kind"] == "灯" and p["ref_id"] == did]
    assert any("灯证不一致" in p for p in proj)


def test_独立_收回证后拨亮可亮但标不一致(make_client):
    c = make_client("独立")
    did = _new_device(c, serial="LCA-B2")
    _join_with_valid_cred(c, did)
    _revoke_all(c, did)
    assert _valid_count(c, did) == 0
    # 独立臂收回后灯仍可亮，但入网态被清、须标不一致
    r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r.status_code == 200 and r.json()["lamp"] == "亮"
    j = _judge(c, did)
    assert j["无证稳定亮"] is True and j["独立许可"] is True and j["灯证一致"] is False
    devs = {d["id"]: d for d in c.get("/api/待入网册").json()}
    assert devs[did]["join_state"] != "已入网"
    proj = [p["projection"] for p in c.get("/api/核读廊").json() if p["kind"] == "灯" and p["ref_id"] == did]
    assert any("灯证不一致" in p for p in proj)


# ============ 两臂结论相反可核（同一无证条件） ============

def test_两臂对无证拨亮结论须相反(make_client):
    ca = make_client("跟证")
    da = _new_device(ca, serial="LCA-XA")
    ra = ca.post("/api/在线灯/拨灯", json={"device_id": da, "lamp": "亮"})
    stable_a = ra.status_code == 200 and _lamp(ca, da) == "亮"

    cb = make_client("独立")
    db_ = _new_device(cb, serial="LCA-XB")
    rb = cb.post("/api/在线灯/拨灯", json={"device_id": db_, "lamp": "亮"})
    stable_b = rb.status_code == 200 and _lamp(cb, db_) == "亮"

    # 跟证不得稳定亮；独立可稳定亮 → 相反可核
    assert stable_a is False
    assert stable_b is True


# ============ 半截 / 交错 / 回滚 ============

def test_拨亮与下发交错_半截不留脏亮(make_client):
    """会话已开、证未下发时拨亮（跟证臂）不得落成稳定亮；随后下发有效证方可亮。"""
    c = make_client("跟证")
    did = _new_device(c, serial="LCA-C1")
    sid = c.post("/api/配网闸/开闸", json={"device_id": did}).json()["id"]
    # 半截：仅开闸，未下发
    assert _valid_count(c, did) == 0
    r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r.status_code == 409
    assert _lamp(c, did) == "熄"
    assert _judge(c, did)["无证稳定亮"] is False
    # 补下发后灯可亮
    c.post("/api/凭证匣/下发", json={"device_id": did, "session_id": sid})
    assert _valid_count(c, did) == 1
    r2 = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r2.status_code == 200 and _lamp(c, did) == "亮"


def test_拨亮半截回滚_灯态回拨灯前(make_client):
    """注入 after_lamp：灯已写、旁证未写即崩 → 整笔回滚，灯态回拨灯前。"""
    c = make_client("独立", fault="after_lamp")
    did = _new_device(c, serial="LCA-D1")
    # 先确定灯前态
    before = _lamp(c, did)
    r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"})
    assert r.status_code >= 500
    # 回滚后不得残留灯态变化
    assert _lamp(c, did) == before
    # 也不得残留 LCA 旁证
    proj = [p for p in c.get("/api/核读廊").json() if p["kind"] == "灯" and p["ref_id"] == did]
    assert proj == []


def test_拨亮半截回滚_从亮回拨(make_client):
    """灯前为亮，半截失败后仍须为亮（回拨灯前，而不是被抹成熄）。"""
    # 先用 after_proj 注入的一份库起灯前态：灯前态本身得先成功点亮，
    # 故先无注入点亮，再在该库上换 after_proj 注入。
    c = make_client("独立")
    did = _new_device(c, serial="LCA-D2")
    assert c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"}).status_code == 200
    before = _lamp(c, did)
    assert before == "亮"

    import app.config as cfg
    old = cfg.LAMP_FAULT_INJECT
    cfg.LAMP_FAULT_INJECT = "after_proj"
    try:
        r = c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "熄"})
        assert r.status_code >= 500
        assert _lamp(c, did) == "亮"  # 回拨灯前，未落熄
    finally:
        cfg.LAMP_FAULT_INJECT = old


# ============ LCA 旁证闸 ============

def test_LCA10_旁证闸_跟证无坏账(make_client):
    c = make_client("跟证")
    g = c.get("/api/在线灯/LCA-10").json()
    assert g["夹具"] == "LCA-10" and g["听法"] == "跟证"
    assert g["无证稳定亮账"] == 0 and g["闸"] == "通过"


def test_LCA10_旁证闸_独立许可不计坏账(make_client):
    c = make_client("独立")
    did = _new_device(c, serial="LCA-F1")
    assert c.post("/api/在线灯/拨灯", json={"device_id": did, "lamp": "亮"}).status_code == 200
    g = c.get("/api/在线灯/LCA-10").json()
    # 独立臂下无证亮是「允许但标注」，不计未许可坏账
    assert g["听法"] == "独立"
    assert g["无证稳定亮账"] == 0
    j = _judge(c, did)
    assert j["独立许可"] is True and j["灯证一致"] is False
