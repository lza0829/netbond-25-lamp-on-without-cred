"""LCA-10 夹具公共引导：每次运行一份全新临时库，可反复复跑不串账。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# 让 `app` 可导入（本文件在 backend/scripts/lca10/）
BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


class Harness:
    def __init__(self, client):
        self.c = client

    # ---- 读面 ----
    def valid_count(self, device_id):
        return sum(
            1
            for x in self.c.get("/api/凭证匣").json()
            if x["device_id"] == device_id and x["status"] == "有效"
        )

    def lamp(self, device_id):
        for r in self.c.get("/api/在线灯").json():
            if r["device_id"] == device_id:
                return r["lamp"]
        return "熄"

    def judge(self, device_id):
        for r in self.c.get("/api/在线灯/灯证裁判").json():
            if r["device_id"] == device_id:
                return r
        raise AssertionError("设备不在灯证裁判里")

    def device(self, device_id):
        for d in self.c.get("/api/待入网册").json():
            if d["id"] == device_id:
                return d
        raise AssertionError("设备不在待入网册里")

    def lca(self):
        return self.c.get("/api/在线灯/LCA-10").json()

    def lamp_proj(self, device_id):
        return [
            p["projection"]
            for p in self.c.get("/api/核读廊").json()
            if p["kind"] == "灯" and p["ref_id"] == device_id
        ]

    # ---- 写面 ----
    def new_device(self, name="夹具灯", serial="LCA-S"):
        return self.c.post("/api/待入网册", json={"name": name, "serial": serial}).json()["id"]

    def open_gate(self, device_id):
        return self.c.post("/api/配网闸/开闸", json={"device_id": device_id}).json()["id"]

    def issue(self, device_id, session_id, ssid="home-edge"):
        return self.c.post(
            "/api/凭证匣/下发",
            json={"device_id": device_id, "session_id": session_id, "ssid": ssid},
        )

    def advance(self, session_id, ok=True):
        return self.c.post("/api/握手轨/推进一步", json={"session_id": session_id, "ok": ok})

    def join_full(self, device_id):
        sid = self.open_gate(device_id)
        self.issue(device_id, sid)
        for _ in range(3):
            self.advance(sid)
        return sid

    def toggle(self, device_id, lamp):
        return self.c.post("/api/在线灯/拨灯", json={"device_id": device_id, "lamp": lamp})

    def recall(self, device_id):
        return self.c.post("/api/凭证匣/收回", json={"device_id": device_id})


def boot(arm: str, fault: str = "") -> Harness:
    """以指定听法/注入点，起一份全新临时库的 TestClient。"""
    dbfile = Path(tempfile.mkdtemp(prefix="lca10-")) / "netbond.db"
    os.environ["NETBOND_DB"] = str(dbfile)
    os.environ["NETBOND_LAMP_AUTHORITY"] = arm
    os.environ["NETBOND_LAMP_FAULT"] = fault

    from fastapi.testclient import TestClient

    import app.main as main

    return Harness(TestClient(main.app, raise_server_exceptions=False))


def witness(title: str, **fields) -> None:
    print(f"—— LCA-10 · {title} ——")
    for k, v in fields.items():
        print(f"  {k}: {v}")
