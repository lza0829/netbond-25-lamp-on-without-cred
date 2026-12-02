#!/usr/bin/env python3
"""
LCA-11 夹具 · 格子时刻账总走查（跟证臂，进程内可复跑）

按用户规格的操作顺序把六条线走一遍并逐条核对：
  ① 吊销到有效列为空 → 不拨灯 → 只刷新廊 → 走一步：锚灭格，拒绝；
  ② 从未下发过证的一台照样走，与刚吊销空掉的分开留账；
  ③ 有效列里还有证的对照机走一步：通过，锚它自己的亮格，不能套空列；
  ④ 亮→灭之后同一申话走第二步：两步同一种时刻口径，各锚各的放行瞬间；
  ⑤ 放行后隔几秒再刷新、廊匣来回打开两次：回执不换时刻、不变；
  ⑥ 回执写后切断（after_receipt 注入）：整笔回滚，回执/会话/格子回到走之前；
  ⑦ 同库拉起：回执还在、有效列仍空、格子与回执仍对应同一时刻。

独立臂下「放行在先亮格 → 成功留下 → 刷新成灭不改回执」的开场序列，
由 tests/test_lca11_moment.py 与 scripts/lca11/live_campaign.py（真实服务）覆盖。
"""
from __future__ import annotations

import sys
import time

from _boot import boot, reboot, witness

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        FAILS.append(msg)
        print(f"  ✗ {msg}")
    else:
        print(f"  ✓ {msg}")


def main() -> int:
    h = boot("跟证")
    c = h.c

    print("== ① 刚吊销空列机：刷新在先，一步判拒绝 ==")
    x1 = h.new_device("LCA11-C-X1", "吊销空列机")
    h.join_full(x1)
    check(h.valid_count(x1) == 1, "入网走完后有效列应为 1")
    check(h.lamp(x1) == "亮", "入网满步后灯页应为亮（握手自身收口，非拨灯页面）")
    rev = h.recall(x1)
    check(rev.status_code == 200, f"收回应 200，实得 {rev.status_code}")
    check(h.valid_count(x1) == 0, "吊销后有效列应为空")
    check(h.lamp(x1) == "熄", "跟证臂收回按站规纠灯为熄；本流程全程未调用拨灯")

    snap = h.refresh(x1).json()["刷新"][0]
    check(snap["有效列"] == 0 and snap["亮"] is False, "刷新回执应报：有效列0、格子不亮")
    check("灭·刷新格子·有效列0" in snap["projection"], f"新格投影应为灭格，实得 {snap['projection']}")
    sid1 = h.open_gate(x1)
    st1 = h.advance(sid1).json()
    check(st1["result"] == "失败", f"空列+灭格这一步应拒绝，实得 {st1['result']}")
    check(st1["cell_id"] == snap["cell_id"], "回执锚定的格子 id 必须就是刷新出的灭格")
    check(st1["cell_projection"] == snap["projection"], "回执锚定投影文本必须与刷新格一致")
    m1 = h.ledger_row(st1["id"])
    check(m1["锚定格可核"] is True and m1["锚定格子id"] == snap["cell_id"], "时刻账锚定格可核")
    check(m1["当前格子id"] == snap["cell_id"] and m1["格子已迁移"] is False, "此刻当前格即锚定格")
    check(m1["有效列"] == 0 and m1["灯页"] == "熄", "三处并排：有效列空、灯页熄")

    print("== ② 从未下发机：同样走一遍，与吊销机分开留 ==")
    x2 = h.new_device("LCA11-C-X2", "从未下发机")
    check(h.creds_of(x2) == [], "从未下发机在凭证匣应无任何凭证行")
    s2 = h.refresh(x2).json()["刷新"][0]
    check("灭·刷新格子·有效列0·灯页熄" in s2["projection"], "从未下发机刷新应为灭格")
    sid2 = h.open_gate(x2)
    st2 = h.advance(sid2).json()
    check(st2["result"] == "失败", "从未下发空列机这一步应拒绝")
    check(st2["cell_id"] == s2["cell_id"], "从未下发机回执锚自己的刷新格")
    check(st1["session_id"] != st2["session_id"], "两台会话分开")
    check(snap["cell_id"] != s2["cell_id"] and x1 != x2, "两台设备与格子 id 分开留账")
    check(h.valid_count(x1) == 0 and h.valid_count(x2) == 0, "两台有效列都仍为空")

    print("== ③ 有证对照机：应当通过，锚自己的亮格 ==")
    y = h.new_device("LCA11-C-Y", "有证对照机")
    h.join_full(y)
    y_bright = h.latest_cell(y)
    check("亮·握手满步" in y_bright["projection"], "对照机走完入网应有亮·握手满步格")
    sy = h.open_gate(y)
    sty = h.advance(sy).json()
    check(sty["result"] == "通过", f"有证机走一步应通过，实得 {sty['result']}")
    check(sty["cell_id"] == y_bright["id"] and "亮" in sty["cell_projection"], "对照回执锚定它自己的亮格")
    ry = h.refresh(y).json()["刷新"][0]
    check(ry["亮"] is True and ry["cell_id"] != y_bright["id"], "有证机刷新仍为亮格且追加新格")
    check(h.receipt(sty["id"])["cell_id"] == y_bright["id"], "刷新后对照机回执锚定不迁移")
    check(h.latest_cell(y)["id"] == ry["cell_id"], "对照机当前格是新亮格")

    print("== ④ 亮→灭之后走第二步：两步同一种时刻口径 ==")
    x4 = h.new_device("LCA11-C-X4", "亮灭两步机")
    h.join_full(x4)
    b4 = h.latest_cell(x4)  # 亮·握手满步
    s4 = h.open_gate(x4)
    a1 = h.advance(s4).json()  # 第一步：放行瞬间格亮
    check(a1["step_no"] == 1 and a1["result"] == "通过", "第一步在亮格时刻应成功")
    check(a1["cell_id"] == b4["id"], "第一步锚定放行时的亮格")
    h.recall(x4)  # 吊销到有效列为空（跟证同时纠灯、留熄格）
    rf4 = h.refresh(x4).json()["刷新"][0]  # 显式刷新，格子亮→灭
    check(rf4["亮"] is False and "灭·刷新格子·有效列0" in rf4["projection"], "刷新后格子已成灭")
    a2 = h.advance(s4).json()  # 第二步：同一口径读本步放行瞬间
    check(a2["step_no"] == 2 and a2["result"] == "失败", f"第二步在灭格时刻应拒绝，实得 {a2['result']}")
    check(a2["cell_id"] == rf4["cell_id"], "第二步锚定刷新后的灭格")
    check(h.receipt(a1["id"])["result"] == "通过", "第一步的成功没有被第二步/刷新改写")
    check(h.receipt(a1["id"])["cell_id"] == b4["id"], "第一步回执仍锚原亮格")
    lm = {r["回执id"]: r for r in h.ledger()["时刻账"]}
    check(lm[a1["id"]]["格子已迁移"] is True and lm[a2["id"]]["格子已迁移"] is False,
          "时刻账正确标注第一步锚格已迁移、第二步锚的就是当前格")

    print("== ⑤ 隔几秒再刷新 + 廊匣来回打开两次：时刻不换、回执不变 ==")
    rid = a1["id"]
    time.sleep(1.2)  # 夹具里的「隔几秒」（真实跨秒；顺序由自增 id 保证）
    proj_n = len(c.get("/api/核读廊").json())
    for _ in range(2):
        c.get("/api/核读廊")
        c.get("/api/凭证匣")
        c.get("/api/握手轨")
    kept = h.receipt(rid)
    check(kept["result"] == "通过" and kept["cell_id"] == b4["id"], "延迟与反复打开后回执原样")
    check(h.valid_count(x4) == 0, "有效列不因打开次数变化，仍为空")
    check(len(c.get("/api/核读廊").json()) == proj_n, "GET 打开廊不新增投影行")

    print("== ⑥ 回执写后切断：整笔回滚，这一步与格子回到走之前 ==")
    x5 = h.new_device("LCA11-C-X5", "半截切断机")
    s5 = h.open_gate(x5)
    h.issue(x5, s5)
    before_ids = sorted(p["id"] for p in c.get("/api/核读廊").json() if "id" in p)
    h.set_step_fault("after_receipt")
    try:
        cut = h.advance(s5)
        check(cut.status_code >= 500, f"注入切断应返回 5xx，实得 {cut.status_code}")
    finally:
        h.set_step_fault("")
    check(h.receipts(s5) == [], "切断后握手轨不留这一步回执")
    after_ids = sorted(p["id"] for p in c.get("/api/核读廊").json() if "id" in p)
    check(after_ids == before_ids, "廊上投影一行不多，格子回到走之前")
    check(h.session(s5)["status"] == "握手中", "会话状态回到走之前（故障点在收口更新前）")
    check(h.valid_count(x5) == 1, "凭证未受影响")

    print("== ⑦ 同库拉起（重新引导 app）：回执/空列/格子时刻仍对应 ==")
    h2 = reboot(h)
    rx1 = h2.receipt(st1["id"])
    check(rx1["result"] == "失败" and rx1["cell_id"] == snap["cell_id"], "拉起后①的拒绝回执仍在、锚格不变")
    rx2 = h2.receipt(st2["id"])
    check(rx2["result"] == "失败" and rx2["cell_id"] == s2["cell_id"], "拉起后②的回执仍在")
    ry = h2.receipt(sty["id"])
    check(ry["result"] == "通过" and ry["cell_id"] == y_bright["id"], "拉起后③对照回执仍锚 Y 的亮格")
    check(h2.valid_count(x1) == 0 and h2.valid_count(x2) == 0, "拉起后两台空列有效计数仍为 0")
    check(h2.valid_count(y) == 1, "拉起后对照机有效证仍为 1")
    cur_x1 = h2.latest_cell(x1)
    check(cur_x1["id"] == snap["cell_id"] and "灭" in cur_x1["projection"], "拉起后先看格子：X1 仍是刷新出的灭格")
    lg = h2.ledger()
    check(lg["闸"] == "通过" and lg["汇总"]["锚定格损坏"] == 0, f"拉起后时刻账闸应通过，实得 {lg['闸']}")
    mx1 = h2.ledger_row(st1["id"])
    check(mx1["锚定格子id"] == mx1["当前格子id"] == snap["cell_id"], "拉起后 X1 回执与格子仍对应同一时刻")

    witness(
        "LCA-11 格子时刻账总走查（跟证臂）",
        **{
            "①刷新在先_空列步": st1["result"],
            "①锚格": snap["projection"],
            "②从未下发机": st2["result"],
            "③有证对照": sty["result"],
            "④两步": [(a1["step_no"], a1["result"]), (a2["step_no"], a2["result"])],
            "⑥半截切断": "已整体回滚无残留",
            "⑦拉起后闸": lg["闸"],
            "失败项": len(FAILS),
        },
    )
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
