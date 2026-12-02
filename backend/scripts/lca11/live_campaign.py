#!/usr/bin/env python3
"""
LCA-11 · 真实服务走查（端到端，HTTP + 子进程 + 真实秒级时序）

与进程内夹具的区别：本脚本真的拉起 uvicorn（与 docker/生产同一启动方式），
所有动作走 HTTP，包含：
  · 跟证臂：吊销空列机「刷新在先→拒绝」、从未下发机分开留、有证对照机通过；
  · 并发：空列机连续刷新的同时，有证机在自己的会话上走第二步，回执只用它自己的格子；
  · 反复打开廊/匣两次，回执不变；
  · 杀掉服务进程、同库同端口重新拉起，按「先看格子 → 再看回执 → 开匣核对」顺序复验；
  · 独立臂：复现开场序列——放行那一下格亮写成功，真实等待 3 秒后刷新成灭，成功回执不改。

用法：/tmp/netbond-venv/bin/python scripts/lca11/live_campaign.py
（需要带 fastapi/uvicorn 的解释器；可用 LCA11_LIVE_DIR 换工作库目录。）
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

BACKEND = Path(__file__).resolve().parents[2]
CAMPAIGN_DIR = Path(os.environ.get("LCA11_LIVE_DIR", "/tmp/lca11-live"))

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  ✓ " if cond else "  ✗ ") + msg)
    if not cond:
        FAILS.append(msg)


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def http_request(method: str, path: str, port: int, body=None, timeout: int = 30):
    # 中文路由必须百分号编码，否则 urllib 按 ascii 拼请求行时报编码错。
    url = f"http://127.0.0.1:{port}{quote(path, safe='/')}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode()
            return resp.status, (json.loads(text) if text else None)
    except urllib.error.HTTPError as e:
        text = e.read().decode()
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = {"raw": text}
        return e.code, payload


class Api:
    def __init__(self, port: int):
        self.port = port

    def get(self, path):
        return http_request("GET", path, self.port)[1]

    def post(self, path, body=None):
        status, payload = http_request("POST", path, self.port, body or {})
        return status, payload

    # ---- 读面 ----
    def valid(self, did):
        return sum(1 for x in self.get("/api/凭证匣") if x["device_id"] == did and x["status"] == "有效")

    def lamp(self, did):
        for r in self.get("/api/在线灯"):
            if r["device_id"] == did:
                return r["lamp"]
        return "熄"

    def corridor(self):
        return self.get("/api/核读廊")

    def cell_rows(self, did):
        return [
            p for p in self.corridor()
            if p.get("ref_id") == did and p.get("kind") in ("在线", "灯", "灯证", "格子") and "id" in p
        ]

    def latest_cell(self, did):
        rows = self.cell_rows(did)
        assert rows, f"设备 {did} 无廊格"
        return max(rows, key=lambda p: p["id"])

    def receipt(self, rid):
        return next(s for s in self.get("/api/握手轨") if s["id"] == rid)

    def ledger_row(self, rid):
        return next(r for r in self.get("/api/核读廊/时刻账")["时刻账"] if r["回执id"] == rid)

    # ---- 写面 ----
    def new_device(self, serial, name):
        return self.post("/api/待入网册", {"name": name, "serial": serial})[1]["id"]

    def open_gate(self, did):
        return self.post("/api/配网闸/开闸", {"device_id": did})[1]["id"]

    def issue(self, did, sid):
        return self.post("/api/凭证匣/下发", {"device_id": did, "session_id": sid})

    def step(self, sid, ok=True):
        status, payload = self.post("/api/握手轨/推进一步", {"session_id": sid, "ok": ok})
        assert status == 200, f"推进一步失败 {status}: {payload}"
        return payload

    def join_full(self, did):
        sid = self.open_gate(did)
        self.issue(did, sid)
        for _ in range(3):
            self.step(sid)
        return sid

    def recall(self, did):
        status, payload = self.post("/api/凭证匣/收回", {"device_id": did})
        assert status == 200, f"收回失败 {status}: {payload}"
        return payload

    def refresh(self, did):
        status, payload = self.post("/api/核读廊/刷新格子", {"device_id": did})
        assert status == 200, f"刷新廊失败 {status}: {payload}"
        return payload["刷新"][0]


class Server:
    def __init__(self, arm: str, port: int, db_path: Path):
        self.arm, self.port, self.db_path = arm, port, db_path
        self.proc: subprocess.Popen | None = None
        self.log_path = CAMPAIGN_DIR / f"uvicorn-{arm}-{port}.log"
        self.log = open(self.log_path, "wb")

    def tail_log(self, n: int = 30) -> str:
        try:
            lines = self.log_path.read_text(errors="replace").splitlines()
            return "\n".join(lines[-n:])
        except Exception as e:
            return f"<读日志失败 {e}>"

    def start(self):
        env = os.environ.copy()
        env.update({
            "NETBOND_DB": str(self.db_path),
            "NETBOND_LAMP_AUTHORITY": self.arm,
            "NETBOND_LAMP_FAULT": "",
            "NETBOND_STEP_FAULT": "",
        })
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=str(BACKEND), env=env,
            stdout=self.log, stderr=subprocess.STDOUT,
        )
        deadline = time.time() + 45
        last_err = ""
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"[{self.arm}] uvicorn 提前退出 code={self.proc.returncode}\n{self.tail_log()}")
            try:
                status, _ = http_request("GET", "/api/健康", self.port, timeout=5)
                if status == 200:
                    print(f"  · 服务已起：arm={self.arm} port={self.port} db={self.db_path}（日志 {self.log_path}）")
                    return
            except Exception as e:  # 端口还没 ready
                last_err = str(e)
            time.sleep(0.5)
        raise RuntimeError(f"[{self.arm}] 健康检查超时：{last_err}\n{self.tail_log()}")

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.log.close()

    def restart(self):
        print("  · 杀掉服务进程并同库同端口拉起（模拟服务重启）…")
        self.stop()
        time.sleep(1.5)
        self.log = open(self.log_path, "ab")
        self.start()


# ---------------- 场景 ----------------

def scenario_genzheng(port: int) -> dict:
    print("== 真实服务 · 跟证臂：协议主序 + 并发 + 反复打开 ==")
    api = Api(port)

    x1 = api.new_device("LCA11-LG-X1", "live吊销空列机")
    api.join_full(x1)
    check(api.valid(x1) == 1 and api.lamp(x1) == "亮", "X1 入网后有效列1、灯亮")
    api.recall(x1)
    check(api.valid(x1) == 0 and api.lamp(x1) == "熄", "X1 吊销到空、跟证纠灯熄（未拨灯）")
    s1 = api.refresh(x1)
    check("灭·刷新格子·有效列0" in s1["projection"], f"X1 刷新成灭格：{s1['projection']}")
    st1 = api.step(api.open_gate(x1))
    check(st1["result"] == "失败" and st1["cell_id"] == s1["cell_id"], "X1 刷新在先走一步：拒绝且锚灭格")

    x2 = api.new_device("LCA11-LG-X2", "live从未下发机")
    s2 = api.refresh(x2)
    st2 = api.step(api.open_gate(x2))
    check(st2["result"] == "失败" and st2["cell_id"] == s2["cell_id"], "X2 从未下发：同样拒绝、独立锚格")

    y = api.new_device("LCA11-LG-Y", "live有证对照机")
    api.join_full(y)
    yb = api.latest_cell(y)
    sy = api.open_gate(y)
    sty = api.step(sy)
    check(sty["result"] == "通过" and sty["cell_id"] == yb["id"], "Y 有证对照第一步：通过、锚自己的亮格")

    # 并发：X1 连续刷新 vs Y 在自己会话上走第二步（同一时刻两种动作）
    barrier = threading.Barrier(2)
    x_ids: list[int] = []
    y_box: dict = {}

    def refresh_x():
        barrier.wait()
        for _ in range(6):
            x_ids.append(api.refresh(x1)["cell_id"])

    def step_y():
        barrier.wait()
        y_box["st"] = api.step(sy)

    with ThreadPoolExecutor(max_workers=2) as ex:
        f1 = ex.submit(refresh_x)
        f2 = ex.submit(step_y)
        f1.result()
        f2.result()
    sty2 = y_box["st"]
    check(sty2["step_no"] == 2 and sty2["result"] == "通过" and sty2["cell_id"] == yb["id"],
          "并发同时：Y 的第二步回执用它自己的亮格，不受 X 刷新影响")
    check(len(set(x_ids)) == 6, "X1 的 6 次刷新各追加不同格子")
    x_rows = [p for p in api.corridor() if p.get("id") in x_ids]
    check(all(p["ref_id"] == x1 and p["kind"] == "格子" for p in x_rows), "X1 刷新行全部只挂 X1")
    check(api.latest_cell(y)["id"] == yb["id"], "Y 当前格仍是自己的亮格，未被 X 后来的刷新牵动")

    # 廊匣来回打开两次
    before = api.receipt(st1["id"])
    for _ in range(2):
        api.get("/api/核读廊"); api.get("/api/凭证匣"); api.get("/api/握手轨")
    after = api.receipt(st1["id"])
    check(after["result"] == before["result"] and after["cell_id"] == before["cell_id"],
          "廊/匣/轨反复打开两次，X1 回执不变")

    return {
        "x1": {"id": x1, "receipt": st1["id"], "cell": s1["cell_id"], "latest": max(x_ids)},
        "x2": {"id": x2, "receipt": st2["id"], "cell": s2["cell_id"]},
        "y": {"id": y, "receipt": sty["id"], "cell": yb["id"], "receipt2": sty2["id"]},
    }


def post_restart_audit(port: int, refs: dict) -> None:
    print("== 重启后复验：先看格子 → 再看回执 → 开匣核对 ==")
    api = Api(port)
    # 先看格子
    corridor = api.corridor()
    x1_cur = next(p for p in corridor
                  if p.get("kind") == "格子" and p.get("ref_id") == refs["x1"]["id"] and p.get("当前格子"))
    check("灭·刷新格子·有效列0" in x1_cur["projection"], f"拉起后先看格子：X1 仍为灭格（{x1_cur['projection']}）")
    y_cur = api.latest_cell(refs["y"]["id"])
    check(y_cur["id"] == refs["y"]["cell"], "拉起后 Y 格子仍是它自己的亮格")
    # 再看回执
    r1 = api.receipt(refs["x1"]["receipt"])
    check(r1["result"] == "失败" and r1["cell_id"] == refs["x1"]["cell"], "拉起后 X1 拒绝回执仍在、锚格不变")
    r2 = api.receipt(refs["x2"]["receipt"])
    check(r2["result"] == "失败" and r2["cell_id"] == refs["x2"]["cell"], "拉起后 X2 回执仍在")
    ry = api.receipt(refs["y"]["receipt2"])
    check(ry["result"] == "通过" and ry["cell_id"] == refs["y"]["cell"], "拉起后 Y 并发步回执仍锚自己的亮格")
    # 再开匣核对有效列
    check(api.valid(refs["x1"]["id"]) == 0 and api.valid(refs["x2"]["id"]) == 0, "拉起后 X1/X2 有效列仍空")
    check(api.valid(refs["y"]["id"]) == 1, "拉起后 Y 有效证仍为 1")
    # 时刻账
    lg = api.get("/api/核读廊/时刻账")
    check(lg["闸"] == "通过" and lg["汇总"]["锚定格损坏"] == 0, f"拉起后时刻账闸：{lg['闸']}")
    m1 = api.ledger_row(refs["x1"]["receipt"])
    # X1 在并发段又被连续刷新过，当前格已迁移到更新的灭格；回执锚的仍是 st1 那格。
    # 重启后要核的是：锚定行原样可核、锚 id 不变，且当前格依旧是灭、有效列仍空。
    check(m1["锚定格子id"] == refs["x1"]["cell"] and m1["锚定格可核"] is True,
          "X1 回执仍锚它放行那一刻的格子，锚定行重启后可核")
    check(m1["当前格子亮"] is False and "灭" in m1["当前格子"] and m1["有效列"] == 0,
          "重启后 X1 当前格子仍是灭、有效列仍空（回执与各自时刻对得上）")
    check(m1["格子已迁移"] is True and m1["当前格子id"] == refs["x1"]["latest"],
          "X1 回执锚 C0，并发段 6 次刷新后的最新格 C6 成为当前格：迁移留痕但回执不跟走")
    mx2 = api.ledger_row(refs["x2"]["receipt"])
    check(mx2["锚定格子id"] == mx2["当前格子id"] == refs["x2"]["cell"], "X2 未再刷新，回执与当前格同一时刻")
    my = api.ledger_row(refs["y"]["receipt2"])
    check(my["锚定格子id"] == refs["y"]["cell"] and my["锚定格可核"] is True, "Y 回执时刻锚可核")


def scenario_duli(port: int) -> None:
    print("== 真实服务 · 独立臂：开场序列（放行在先亮→成功；隔 3 秒刷新灭→回执不改） ==")
    api = Api(port)
    x3 = api.new_device("LCA11-LD-X3", "live放行时刻机")
    api.join_full(x3)
    api.recall(x3)  # 独立臂：有效列空，灯页保持亮，收回旁证为最新亮格
    check(api.valid(x3) == 0, "X3 吊销后有效列为空")
    check(api.lamp(x3) == "亮", "X3 灯页未被拨过（独立臂收回不纠灯；本脚本从不调拨灯）")
    bright = api.latest_cell(x3)
    check(bright["id"] is not None and bright["projection"].startswith("亮"),
          f"放行那一下廊格是亮：{bright['projection']}")

    sid = api.open_gate(x3)
    st = api.step(sid)  # 放行在先，先不刷新
    check(st["result"] == "通过", f"放行那一下按亮格写成成功，实得 {st['result']}")
    check(st["cell_id"] == bright["id"] and st["cell_projection"] == bright["projection"],
          "成功回执锚定放行瞬间的亮格")
    rid = st["id"]

    print("  · 按规格真实等待 3 秒（隔几秒再刷新）…")
    time.sleep(3)
    rf = api.refresh(x3)
    check(rf["亮"] is False and "灭·刷新格子·有效列0" in rf["projection"],
          f"隔几秒刷新后格子成灭：{rf['projection']}")
    check(rf["cell_id"] > bright["id"], "刷新追加了更新的格子行")

    kept = api.receipt(rid)
    check(kept["result"] == "通过" and kept["cell_id"] == bright["id"],
          "刚才的成功还留着，且锚的仍是放行那一下的亮格（不按刷新后的灭改判）")
    check(api.latest_cell(x3)["id"] == rf["cell_id"], "廊上当前格已是刷新后的灭格")

    m = api.ledger_row(rid)
    check(m["锚定格子id"] == bright["id"] and m["当前格子id"] == rf["cell_id"], "时刻账：锚定亮格 vs 当前灭格分列")
    check(m["格子已迁移"] is True and m["锚定格可核"] is True and m["回执结果"] == "通过",
          "时刻账把「放行留下成功」与「刷新后成灭」分成两个时刻，回执不跟刷新换时刻")

    for _ in range(2):
        api.get("/api/核读廊")
        api.get("/api/凭证匣")
    check(api.receipt(rid)["result"] == "通过" and api.valid(x3) == 0, "廊匣来回打开两次后回执不变、有效列仍空")
    lg = api.get("/api/核读廊/时刻账")
    check(lg["闸"] == "通过", f"独立臂时刻账闸通过：{lg['闸']}")


def main() -> int:
    CAMPAIGN_DIR.mkdir(parents=True, exist_ok=True)
    print(f"LCA-11 真实服务走查 · 工作目录 {CAMPAIGN_DIR}")

    port_gz = free_port()
    srv_gz = Server("跟证", port_gz, CAMPAIGN_DIR / "genzheng.db")
    refs = None
    try:
        srv_gz.start()
        refs = scenario_genzheng(port_gz)
        srv_gz.restart()
        post_restart_audit(port_gz, refs)
    finally:
        srv_gz.stop()

    port_dl = free_port()
    srv_dl = Server("独立", port_dl, CAMPAIGN_DIR / "duli.db")
    try:
        srv_dl.start()
        scenario_duli(port_dl)
    finally:
        srv_dl.stop()

    print("\n—— LCA-11 真实服务走查结论 ——")
    print(f"  检查项失败数: {len(FAILS)}")
    if FAILS:
        print("打回：")
        for f in FAILS:
            print("  -", f)
        print(f"  服务日志见 {CAMPAIGN_DIR}/uvicorn-*.log")
        return 1
    print("通过：真实 uvicorn 下，空列两步时刻口径、并发隔离、重启持久化、延迟不变全部核对一致。")
    print(f"  库与日志保留在 {CAMPAIGN_DIR}（可自行用 sqlite3 打开核对）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
