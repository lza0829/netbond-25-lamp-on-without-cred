#!/usr/bin/env python3
"""
LCA-10 夹具①：拨亮与下发交错。
跟证臂下，会话已开、有效证未下发时拨亮不得落成稳定亮；
下发有效证后拨亮方可稳定亮。可反复复跑。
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
    did = h.new_device(name="交错灯", serial="LCA-INT-1")
    sid = h.open_gate(did)

    # 半截一：仅开闸，未下发
    check(h.valid_count(did) == 0, "开闸后、未下发前有效计数应为 0")
    r = h.toggle(did, "亮")
    check(r.status_code == 409, f"无证拨亮应 409，实得 {r.status_code}")
    check(h.lamp(did) == "熄", f"无证拨亮后灯应为熄，实得 {h.lamp(did)}")
    check(h.judge(did)["无证稳定亮"] is False, "交错半截后不得有无证稳定亮")

    # 补下发
    h.issue(did, sid)
    check(h.valid_count(did) == 1, "下发后有效计数应为 1")
    r2 = h.toggle(did, "亮")
    check(r2.status_code == 200, f"有证拨亮应 200，实得 {r2.status_code}")
    check(h.lamp(did) == "亮", f"有证拨亮后灯应为亮，实得 {h.lamp(did)}")
    check(h.judge(did)["灯证一致"] is True, "有证亮应灯证一致")

    lca = h.lca()
    witness(
        "夹具① 拨亮与下发交错",
        valid_after_gate=h.valid_count(did),
        lamp_now=h.lamp(did),
        灯证一致=h.judge(did)["灯证一致"],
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
    print("通过：LCA-10 夹具①（拨亮与下发交错）")
