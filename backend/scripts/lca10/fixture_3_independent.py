#!/usr/bin/env python3
"""
LCA-10 夹具③：独立路「标灯证不一致」。
独立臂：无有效证也可拨亮（稳定亮），但核读廊灯证行须标「灯证不一致」，
且入网态不得谎称已入网。可反复复跑。
"""
from __future__ import annotations
import sys
from _boot import boot, witness

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def main():
    h = boot("独立")
    did = h.new_device(name="独立灯", serial="LCA-INDEP-1")

    check(h.valid_count(did) == 0, "初始有效计数应为 0")
    r = h.toggle(did, "亮")
    check(r.status_code == 200, f"独立臂无证拨亮应 200，实得 {r.status_code}")
    check(h.lamp(did) == "亮", f"独立臂无证可亮，实得 {h.lamp(did)}")

    j = h.judge(did)
    check(j["无证稳定亮"] is True, "独立臂无证亮应记为无证稳定亮")
    check(j["独立许可"] is True, "独立臂无证亮应记为独立许可")
    check(j["灯证一致"] is False, "独立臂无证亮应标灯证不一致")

    # 核读廊灯证行须显式标「灯证不一致」
    proj = h.lamp_proj(did)
    check(any("灯证不一致" in p for p in proj), f"核读廊灯证行应标灯证不一致，实得 {proj}")

    # 入网态不得谎称已入网
    dev = h.device(did)
    check(dev["join_state"] != "已入网", f"无证亮时入网态不得作弊，实得 {dev['join_state']}")

    lca = h.lca()
    check(lca["听法"] == "独立", f"听法应为独立，实得 {lca['听法']}")
    check(lca["无证稳定亮账"] == 0, "独立许可的无证亮不计未许可坏账")

    witness(
        "夹具③ 独立路标灯证不一致",
        valid_now=h.valid_count(did),
        lamp_now=h.lamp(did),
        join_state=dev["join_state"],
        灯证一致=j["灯证一致"],
        灯证行=proj,
        LCA闸=lca["闸"],
    )
    return FAILS


if __name__ == "__main__":
    fails = main()
    if fails:
        print("打回：")
        for f in fails:
            print("  -", f)
        sys.exit(1)
    print("通过：LCA-10 夹具③（独立路标灯证不一致）")
