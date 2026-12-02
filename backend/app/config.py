from __future__ import annotations
import os
from pathlib import Path

PROJECT_NAME = "配网栓"
DB_PATH = Path(os.environ.get("NETBOND_DB", str(Path(__file__).resolve().parents[2] / "data" / "netbond.db")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

# LCA-10 · 灯证权威分叉
#   跟证  —— 灯跟随有效凭证：无有效证时拨亮必须被拒 / 即刻熄，绝不出现「无证稳定亮」。
#   独立  —— 灯可独立亮，但入网态不得谎称已入网；核读廊须留下「灯证不一致」证明。
# 站规硬钉：只有这两种听法，且同一「无有效证却拨亮」条件下两臂结论必须相反可核。
LAMP_AUTHORITY_ARM = os.environ.get("NETBOND_LAMP_AUTHORITY", "跟证")
if LAMP_AUTHORITY_ARM not in ("跟证", "独立"):
    raise ValueError(f"NETBOND_LAMP_AUTHORITY 只能是 跟证 / 独立，收到 {LAMP_AUTHORITY_ARM!r}")

# 拨灯与凭证校验中途失败时的注入点，仅用于可复跑夹具的「半截」脚本。生产留空。
#   after_lamp   —— 写完灯态、写核读廊前崩
#   after_proj   —— 写完核读廊、返回前崩
LAMP_FAULT_INJECT = os.environ.get("NETBOND_LAMP_FAULT", "")

# 冻结的灯证权威夹具编号（缺 LCA 旁证即打回）。
LCA_FIXTURE_ID = "LCA-10"

# LCA-11 · 格子时刻账
#   一条握手回执的成败只对应「推进一步」那一刻读到的廊格：回执同事务锚定格 id/投影/时刻，
#   事后刷新廊只追加新格，绝不回改回执。刷新廊是独立动作，不藏在握手判定里。
# 握手半截切断注入点，仅用于可复跑夹具的「半截」脚本。生产留空。
#   after_receipt —— 回执行已写、事务收口前崩，整笔回滚（回执/会话/格子都回到走之前）
STEP_FAULT_INJECT = os.environ.get("NETBOND_STEP_FAULT", "")
if STEP_FAULT_INJECT not in ("", "after_receipt"):
    raise ValueError(f"NETBOND_STEP_FAULT 只能是 '' / after_receipt，收到 {STEP_FAULT_INJECT!r}")

# 冻结的格子时刻夹具编号（缺时刻对账旁证即打回）。
MOMENT_FIXTURE_ID = "LCA-11"
