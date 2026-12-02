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
