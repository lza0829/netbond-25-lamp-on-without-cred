# LCA-11 · 格子时刻账（一步只对应一个时刻的格子）

> 域名词对照：**匣** = 凭证匣 `credentials`（「有效列」= `status='有效'` 的凭证数）；
> **灯页面** = 在线灯 `online_lamps`（亮/熄/闪，本夹具全程不拨灯）；
> **廊** = 核读廊 `verify_proj`（「格子」= `kind IN ('在线','灯','灯证','格子')` 的最新投影行，按自增 `id` 定先后）；
> **握手轨 / 回执** = `handshake_steps` 行，`result` 为 通过/失败。

## 要解决的缺陷

旧实现里，推进一步的判定会**顺手在廊里写格子**：某一步按走之前读到的亮格把回执写成
`通过`，同一笔判定又插入一行 `灭·有效列空` 并成为「最新格子」。于是这条回执对应的
格子在写入前后换了时刻——回执对不上任何一个瞬间。规格要求的两条可区分口径也因此被混成
一种「放行按亮写成功、刷新后又拿灭来判、回执却不改」的矛盾账。

## 现行口径（本次修复后的固定语义）

1. **一步一时刻**：`POST /api/握手轨/推进一步` 在一个事务里先取该设备**当前最新一格**
   （`cell_moment`，只认格子族投影的首段亮灭 `projection.startswith("亮")`，
   不用全串 `in` 匹配，避免 `灭·…·灯页亮` 后缀里的「亮」污染判断），
   判定后把 `cell_id / cell_projection / cell_at` 三列**快照进回执行**，与结果同事务落库。
2. **判定是纯读**：`judge_admission` 不再插入任何投影。亮格 → 放行；灭格且有效列为空 →
   拒绝；灭格但有效列非空且调用方主张成功 → 放行（有证对照路径）。
3. **刷新是独立显式动作**：`POST /api/核读廊/刷新格子`（可带 `device_id`，不带则刷整条廊）
   只追加一行 `格子` 投影，不拨灯、不下证、不改回执；GET 打开廊/匣/轨不产生任何写。
4. **回执不可变**：事后刷新使当前格迁移到新行时，回执锚的仍是放行那一下的格子；
   「放行时亮→成功留下」与「刷新后灭→拒绝」是两种**操作顺序**，都被测试和走查分别钉死，
   并由 `GET /api/核读廊/时刻账` 逐回执并排展示「锚定格子 vs 当前格子 / 是否迁移 / 锚定行可核」。
5. **切断原子性**：`NETBOND_STEP_FAULT=after_receipt` 在回执插入后、会话收口与提交前抛错，
   `db()` 上下文整笔回滚——回执、投影 id 序列、会话状态都回到走之前。
6. **重启持久**：SQLite 同库重启（新进程重新 `init_schema`，含旧库 `ALTER TABLE` 补列迁移）
   后回执与锚格原样可核；时刻账闸以「锚定行存在且投影文本一致」为损坏判据。
7. **跨设备隔离**：所有格子/有效列/灯页查询都带 `device_id`；空列机的连续刷新不影响
   有证机回执锚自己的亮格（live 走查用线程屏障真并发验证）。

> 范围外（沿用 LCA-10 现状，本夹具不碰）：「没有有效证时能不能把灯拨亮」的灯权分叉
> （`NETBOND_LAMP_AUTHORITY=跟证|独立`）；窗期握手、连点开闸等样本。

## 改动文件

| 文件 | 改动 |
| --- | --- |
| `app/services/lane_cell.py` | 重写为纯时刻快照服务：`cell_moment / projection_bright / judge_admission / refresh_cell / refresh_all_cells / lane_snapshot`；删除判定内写格的副作用。 |
| `app/routers/handshake.py` | 推进流程改为「取时刻格 → 纯判定 → 回执带 `cell_id/cell_projection/cell_at` 同事务插入 → 故障注入点 → 收口」。 |
| `app/routers/verify.py` | 新增 `POST /核读廊/刷新格子`、`GET /核读廊/时刻账`；`GET /核读廊` 的每设备合成「当前格子」行改为只给当前格原文 + `有效列/灯页/格子亮` 分列。 |
| `app/config.py` | 新增 `NETBOND_STEP_FAULT`（`""` / `after_receipt`）与 `MOMENT_FIXTURE_ID="LCA-11"`。 |
| `app/db.py` | `handshake_steps` 建表加三个锚格列；`init_schema` 对旧库做 `PRAGMA table_info` 驱动的 `ALTER TABLE` 迁移。 |
| `tests/test_lca11_moment.py` | 8 个 pytest（见下），全量后端套件 20 passed（含 LCA-10 的 12 个）。 |
| `scripts/lca11/_boot.py` | 进程内夹具引导：每用例全新临时库 + 环境变量 + `importlib.reload` 链 + `Harness` 五面读写。 |
| `scripts/lca11/moment_campaign.py` | 进程内七段总走查（约 45 项 ✓），结尾 `失败项: 0`。 |
| `scripts/lca11/live_campaign.py` | 真实 uvicorn 子进程 + HTTP + 线程并发 + 杀进程同库重启 + 真实 3 秒时序，40+ 项 ✓，`检查项失败数: 0`。 |
| `frontend/src/pages/Verify.jsx` / `Handshake.jsx` / `styles.css` / `vite.config.js` | 核读廊页加「刷新此台/整条廊」按钮与时刻账表；握手轨回执加「放行锚定的格子」列；vite 加 `/api` 开发代理。 |

## 怎么跑

解释器用带依赖的 venv（系统 `python3` 没有 fastapi）：

```bash
# 1) 单元/集成测试（8 个 LCA-11 + 12 个 LCA-10 = 20 passed）
cd /workspace/backend
/tmp/netbond-venv/bin/python -m pytest tests/test_lca11_moment.py -q
/tmp/netbond-venv/bin/python -m pytest -q

# 2) 进程内七段总走查（临时库，无需起服务）
cd /workspace/backend/scripts/lca11
/tmp/netbond-venv/bin/python moment_campaign.py

# 3) 真实服务端到端走查（自动起两个 uvicorn：跟证臂 + 独立臂；
#    含并发、杀进程重启、真实 3 秒延迟；库与日志留在 /tmp/lca11-live）
rm -rf /tmp/lca11-live
/tmp/netbond-venv/bin/python live_campaign.py
# 可换工作目录：LCA11_LIVE_DIR=/path/to/dir /tmp/netbond-venv/bin/python live_campaign.py
```

### 浏览器里点一遍

```bash
# 后端（与容器同端口 12500；库文件随意，首次自动建表+种子）
cd /workspace/backend
NETBOND_DB=/tmp/lca11-ui.db /tmp/netbond-venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 12500

# 前端（另一个终端；vite 已配 /api -> 127.0.0.1:12500）
cd /workspace/frontend
HOME=/tmp/npmhome npm run dev      # 依赖已安装；生产构建：npm run build
```

打开 http://127.0.0.1:5173/verify ：用「刷新整条廊」追加格子，到「握手轨」推进一步，
回「核读廊」看「格子时刻账」里每条回执锚的格子与当前格；再刷新一次可看到
「已迁移」标记而回执结果不变。

## 三个验证产物分别覆盖什么

- **pytest 8 项**：①刷新在先空列步拒绝并锚灭格；②从未下发机与吊销空机分开留账；
  ③有证对照机通过且锚自己的亮格；④放行在先亮格成功、隔 1.2s 刷新成灭不改回执
  （独立臂）；⑤亮→灭后第二步同口径（首段亮灭回归，防后缀「亮」毒化）；
  ⑥`after_receipt` 切断整笔回滚；⑦同库 reboot 持久复验；⑧空列机 5 次刷新不牵动有证机。
- **moment_campaign.py**：跟证臂把规格的操作顺序（吊销空列→不拨灯→只刷廊→走步；
  两机分开；对照机；同会话两步跨亮灭；延迟+两次打开；切断；拉起）一次性走完并出 witness。
- **live_campaign.py**：真实 HTTP/子进程层面的同口径复验，外加线程屏障并发
  （X1 连刷 6 格 ∥ Y 第二步）、SIGTERM 后同库同端口重启的「先格子→再回执→开匣」审计、
  独立臂真实 `sleep(3)` 的「放行亮→成功留下→刷新灭→回执不改」开场序列。

## 时刻账接口速查

`GET /api/核读廊/时刻账` 返回：

- `口径`：固定说明；`闸`：`通过` 或 `打回：有回执锚定的格子对不上`；
- `汇总`：`回执总数 / 亮格锚定_成功留下 / 灭格锚定_拒绝 / 凭证对照_无格放行 /
  回执后格子已迁移 / 锚定格损坏`；
- `时刻账[]`：每条回执的 `回执id、会话id、步号、回执结果、回执时刻、设备id、
  锚定格子id、锚定格子、锚定格子亮、锚定格子时刻、锚定格可核、当前格子id、当前格子、
  当前格子亮、当前格子时刻、格子已迁移、有效列、灯页、口径`。

两条规格要求的可区分读法在账上的落点：

- **放行时刻口径**（「看放行那一下，当时是亮，成功就留下」）：先在亮格上推进一步
  （不刷新或之后才刷新），账上该回执 `锚定格子亮=true、回执结果=通过`，
  事后 `格子已迁移=true` 也不改它——见 live 独立臂 X3 与 pytest ④。
- **刷新后口径**（「看刷新之后格子已经是灭，这一步就改成拒绝」）：先吊销到有效列空、
  只刷新廊得到灭格，再推进一步，账上 `锚定格子亮=false、回执结果=失败`、
  锚即当前格——见 pytest ① 与 live 跟证臂 X1。
