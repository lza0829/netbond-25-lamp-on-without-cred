"""LCA-11 格子时刻账 · 夹具公共引导。

每次运行一份全新临时库；Harness 把「廊格 / 握手轨 / 凭证匣 / 灯页面 / 时刻账」
五个读面和真实写面封成小方法，供 moment_campaign.py 与后续夹具复用。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# 让 `app` 可导入（本文件在 backend/scripts/lca11/）
BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


class Harness:
    def __init__(self, client, db_path: Path):
        self.c = client
        self.db_path = Path(db_path)

    # ---------------- 读面 ----------------
    def valid_count(self, device_id: int) -> int:
        return sum(
            1
            for x in self.c.get("/api/凭证匣").json()
            if x["device_id"] == device_id and x["status"] == "有效"
        )

    def creds_of(self, device_id: int) -> list[dict]:
        return [x for x in self.c.get("/api/凭证匣").json() if x["device_id"] == device_id]

    def lamp(self, device_id: int) -> str:
        for r in self.c.get("/api/在线灯").json():
            if r["device_id"] == device_id:
                return r["lamp"]
        return "熄"

    def corridor(self) -> list[dict]:
        return self.c.get("/api/核读廊").json()

    def cell_rows(self, device_id: int) -> list[dict]:
        """带持久化 id 的廊格投影（排除 GET 时合成的当前行）。"""
        return [
            p
            for p in self.corridor()
            if p.get("ref_id") == device_id
            and p.get("kind") in ("在线", "灯", "灯证", "格子")
            and "id" in p
        ]

    def latest_cell(self, device_id: int) -> dict:
        rows = self.cell_rows(device_id)
        assert rows, f"设备 {device_id} 没有廊格投影"
        return max(rows, key=lambda p: p["id"])

    def ledger(self) -> dict:
        return self.c.get("/api/核读廊/时刻账").json()

    def ledger_row(self, receipt_id: int) -> dict:
        return next(r for r in self.ledger()["时刻账"] if r["回执id"] == receipt_id)

    def receipts(self, session_id: int | None = None) -> list[dict]:
        rows = self.c.get("/api/握手轨").json()
        if session_id is None:
            return rows
        return [s for s in rows if s["session_id"] == session_id]

    def receipt(self, receipt_id: int) -> dict:
        return next(s for s in self.c.get("/api/握手轨").json() if s["id"] == receipt_id)

    def session(self, session_id: int) -> dict:
        return next(s for s in self.c.get("/api/配网闸").json() if s["id"] == session_id)

    # ---------------- 写面（全部走真实 HTTP 路径） ----------------
    def new_device(self, serial: str, name: str = "LCA11机") -> int:
        return self.c.post(
            "/api/待入网册", json={"name": name, "serial": serial}
        ).json()["id"]

    def open_gate(self, device_id: int) -> int:
        return self.c.post("/api/配网闸/开闸", json={"device_id": device_id}).json()["id"]

    def issue(self, device_id: int, session_id: int) -> object:
        return self.c.post(
            "/api/凭证匣/下发",
            json={"device_id": device_id, "session_id": session_id, "ssid": "home-edge"},
        )

    def advance(self, session_id: int, ok: bool = True):
        return self.c.post(
            "/api/握手轨/推进一步", json={"session_id": session_id, "ok": ok}
        )

    def join_full(self, device_id: int) -> int:
        """开闸 → 下发有效证 → 三步握手至已入网。"""
        sid = self.open_gate(device_id)
        self.issue(device_id, sid)
        for _ in range(3):
            self.advance(sid)
        return sid

    def recall(self, device_id: int):
        return self.c.post("/api/凭证匣/收回", json={"device_id": device_id})

    def refresh(self, device_id: int | None = None):
        return self.c.post("/api/核读廊/刷新格子", json={"device_id": device_id})

    def set_step_fault(self, value: str) -> None:
        """运行时切换握手半截注入点（与 LCA-10 夹具切 LAMP_FAULT 同法）。"""
        import app.config as cfg

        cfg.STEP_FAULT_INJECT = value


def _make_client():
    import importlib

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
    from fastapi.testclient import TestClient

    return TestClient(main.app, raise_server_exceptions=False)


def boot(arm: str = "跟证", step_fault: str = "", db_path: str | Path | None = None) -> Harness:
    """以指定听法/注入点起一份库；db_path 缺省则全新临时库。"""
    dbfile = Path(db_path) if db_path else Path(tempfile.mkdtemp(prefix="lca11-")) / "netbond.db"
    dbfile.parent.mkdir(parents=True, exist_ok=True)
    os.environ["NETBOND_DB"] = str(dbfile)
    os.environ["NETBOND_LAMP_AUTHORITY"] = arm
    os.environ["NETBOND_LAMP_FAULT"] = ""
    os.environ["NETBOND_STEP_FAULT"] = step_fault
    return Harness(_make_client(), dbfile)


def reboot(h: Harness) -> Harness:
    """同库重新引导 app，模拟进程拉起；旧 Harness/client 不再使用。"""
    return boot(
        arm=os.environ.get("NETBOND_LAMP_AUTHORITY", "跟证"),
        db_path=h.db_path,
    )


def witness(title: str, **fields) -> None:
    print(f"—— LCA-11 · {title} ——")
    for k, v in fields.items():
        print(f"  {k}: {v}")
