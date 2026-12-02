#!/usr/bin/env python3
"""
LCA-10 夹具②：跟证路「补发有效证后灯态」。
跟证臂：无证时拨亮须拒、灯熄；补发有效证后灯可亮且灯证一致。
可反复复跑。
"""
from __future__ import annotations
import sys
from _boot import boot, witness

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def main():
    h = boot("跟证")
    did = h.new_device(name="补证灯", serial="LCA-REISSUE-1")

    # 无证先拨：拒、熄
    check(h.valid_count(did) == 0, "初始有效计数应为 0")
    r = h.toggle(did, "亮")
    check(r.status_code == 409, f"无证拨亮应 409，实得 {r.status_code}")
    check(h.lamp(did) == "熄", f"无证时灯应为熄，实得 {h.lamp(did)}")

    # 补发有效证（完整配网至已入网）
    sid = h.join_full(did)
    check(h.valid_count(did) == 1, "补发后有效计数应为 1")

    r2 = h.toggle(did, "亮")
    check(r2.status_code == 200, f"补证后拨亮应 200，实得 {r2.status_code}")
    check(h.lamp(did) == "亮", f"补证后灯应为亮，实得 {h.lamp(did)}")
    j = h.judge(did)
    check(j["灯证一致"] is True, "补证后亮应灯证一致")
    check(j["无证稳定亮"] is False, "补证后不得有无证稳定亮")

    lca = h.lca()
    witness(
        "夹具② 跟证路补发有效证后灯态",
        session=sid,
        valid_now=h.valid_count(did),
        lamp_now=h.lamp(did),
        灯证一致=j["灯证一致"],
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
    print("通过：LCA-10 夹具②（跟证路补发有效证后灯态）")
