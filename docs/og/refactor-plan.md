# og 重构计划（M1 拆分：通用 UI 模型 + App profile）

Status: 执行中。2i 已提交并推送（`bdcd971`），2h 已提交并推送（`6f027d9`，分支 `v2/object-graph-runtime`，推送范围 `a54794d..6f027d9`）。第 0 步（回放基线）、第 1 步已完成并提交。第 2a 步已提交（`5d85e0f`）。第 2b 步（`profiles/meituan.json` + 一致性测试）已完成并提交（`aa3eec1`）。第 2c 步（`project.py` / `pick.py` / `cycle.py` 改为读 profile，纯度棘轮基线清零，新增 `tests/test_og_surface_order.py`）已完成并推送（`67a28f8`）；replay 基线 `--check` OK。第 2d、2e 步已包含在 `67a28f8` 中（`pick.py` 读 profile；`og/` 中已无 `ROW_*` 像素常量）。第 2f 步已提交（`d5a3582`，文档对账 `4863547`，已推送）。第 2g 步代码已完成（`goal_for_session` 删除；回放先读 `task_spec.json`，历史 run 用 `docs/og/baseline/goals.json`；8 个 session 回放输出与改动前一致；新增 `tests/test_project_replay_goal.py`）。第 2i 步代码已完成（新增 `src/mano_android_use/device_fingerprint.py`（og 之外的 adb 层）：`wm size` / `wm density`，取 Override 优先、无 Physical 行即报错；`begin_run` 写入 journal 的 `device_fingerprint` 事件；`doctor` 输出 `fingerprint`；去掉 `tree.py` 的 2400 / 1080 默认值与 `explore_list.py` 的 1080×2400 默认和 200×400 钳制；新增 `tests/test_device_fingerprint.py`）。第 2h 步代码已完成：profile 的 layout 改为 dp（`unit: dp`，`layout.dp`），`layout_px_at(density)` 用 `px = dp × density / 160` 换算并规整到 1e-6 px；`project_xml` 与 `run_cycle` 必须显式传 density；参考密度 480 下 2239 步观测字典与 2e 逐字段一致。**2h 已完成**（验收第 3 条已降为可选，理由见下文「验收第 3 条的取舍」）。购物车名字错误（“匿名用户”被当作商品名）已在 2h 之后修复，修复只作用于购物车面板分支，历史样本中仅 3 步的 cart_lines 变化（`一口价` 改为 `双杯清新手打柠檬茶（特惠）`，已对照截图确认）。提交状态以 `git log` 为准。

**已解决（2c 前处理，`7440958`）**：purity 扫描器已扩展，检查 og/ 中比较运算里的行内整数字面量（绝对值 ≥ 10），并纳入棘轮基线。
Last updated: 2026-12-04（核对 `f53d3f2` 之后的状态；店切换规则与加购为本次未提交改动）。

目标：`og/` 核心不含任何 App 字面量、包名或固定像素。所有 App 相关数据放进 `profiles/<app>.json`。

## 已确认的决定

| # | 决定 | 说明 |
|---|---|---|
| 1 | purity 测试采用**棘轮式白名单** | 测试文件里的 `BASELINE` 记录每个文件的违规计数。计数只能下降。改完一处就同步降低基线。 |
| 2 | 固定像素放进 profile 的 `layout`，**行为不变** | 比例化需要单独评估，不在本次重构中做。 |
| 3 | `profiles/didi.json` 推迟到实现 DiDi surface 时再建 | 当前 `og/` 没有 DiDi 字面量。 |
| 4 | 2f（`checkout` 的 `HALT → HANDOFF`）纳入本次重构 | 与支付计划一致，单独一个子步骤。 |

## 第 0 步：回放基线（已完成）

- 脚本：`scripts/og_baseline.py`。
  - `--check`：只对基线里已有的步骤做比较；已有步骤有变化或消失则退出码为 1。`runs/` 里新出现的步骤只报告为 `NEW`，不算失败。
  - `--add RUN_ID ...`：显式加入新 run 的步骤。只接受 journal 里有 `device_fingerprint`、density 等于参考值 480、且无 Override 的 run；2i 之前的 run 没有该事件，会被拒绝。
  - `--write`：从全部 run 重新生成基线，会改变冻结集，只在明确要重置时使用。
- 基线文件：`docs/og/baseline/replay-baseline.json`。冻结集最初为 2239 步（写于 2026-12-04 01:25）；之后经 `--add` 加入 3 步（run `20261204-023846-4bf330` 的 step-01、step-03，run `20261204-024147-839c88` 的 step-01，两段购物车屏为同一家店同一屏，只是两次采样），现为 2242 步。每一步记录 surface、cart_consistent、cart_panel、cart_badge。
- 未加入基线的 run：`20261204-021953-1ee1fe`（无 journal 指纹，密度无法证明，不纳入）。2i 之前的历史 run 同样不能用 `--add` 加入。
- 聚合数字：`cart_panel` 27 步，`cart_consistent=True` 27 步，`unknown` 246 步（不是此前记录的 48，那是 877 步的子集，口径不同，已修正）。
- 样本来源：journal 里没有记录设备序列号或 density，**无法从数据确认样本全部来自当前这台 480dpi 设备**。分辨率上 XML 的最大 bounds 是 1080×2412，与之一致。
- 每个子步骤后运行 `--check`，结果必须为 OK（2f 除外，2f 只允许 checkout 步的 surface 或终态变化，需逐条说明）。

## 第 1 步：purity 测试（已完成）

- 新增 `tests/test_og_purity.py`，检查三类内容：
  - `cjk`：字符串字面量（含 docstring）里有中文
  - `package`：形如 `com.x.y` 的字符串
  - `pixel`：模块级整数常量，绝对值 ≥ 10
- 允许的内容：比例小数（如 `0.04`）。它们与分辨率相关，但不是像素。
- 基线（当前）：`pick.py` 中文 4、包名 1；`project.py` 中文 98、包名 1、像素 3。
- TaskSpec 示例检查：语义字段（`forbid`、`forbid_states`、`keys` 等）不得含中文；包名只能出现在 `app.package`。
- 测试本身的自检：三种检测器各用一个已知违规样本验证。

## 第 2 步：M1 拆分

| 子步骤 | 内容 | 基线变化 |
|---|---|---|
| 2a | 新增 `og/profile.py`：加载并校验 `profiles/<app>.json`（schema `profile.v0`） | 无 |
| 2b | 新增 `profiles/meituan.json`：把包名、正则、词表、界面标签、饮品词表搬进去，**逻辑不变** | `project.py` / `pick.py` 下降 |
| 2c | `project.py` 改为读 profile。节点解析、surface 判定顺序、购物车切片留在核心 | `project.py` 下降 |
| 2d | `pick.py` 改为读 profile（重试、返回等角色，包名） | `pick.py` 下降 |
| 2e | **保持像素搬迁**：`ROW_NAME_WINDOW=260`、`ROW_SPEC_WINDOW=200`、`ROW_DEDUPE_PX=40` 移入 profile 的 `layout`，单位仍为像素，并在 profile 里记录参考设备（1080×2412，density 480，`adb shell wm density` 实测）。核心不再持有像素常量，行为不变。 | `project.py` pixel 归零 |
| 2f | `guard.py` 的 `checkout` 从 `VERDICT_HALT` 改为 `VERDICT_HANDOFF`，同步 `cycle.py` 和测试（**唯一有意的行为变化**） | 无 |
| 2g | `scripts/project_replay.py` 删除 `goal_for_session`，改为读取每个 run 的 `task_spec.json`；历史 run 用外部 `goals.json` | 无 |
| 2h | **改 dp**（新增，依赖 2e 和设备指纹）：`layout` 的单位改为 dp，运行时用 density 换算成像素。在回放样本上验证结果与 2e 一致后合并。 | 无 |
| 2i | **设备指纹**（新增）：启动时读取 `wm size` 和 `wm density`，写进 run 的 journal 和 `mau doctor` 输出；去掉 `tree.py:476`、`explore_list.py:253-257` 里的 1080 / 2400 默认值，没有指纹时报错而不是猜测。 | 无 |

## 第 3 步：回归与提交

- **回归基线**：在 2b 之前，用 `runs/` 样本生成快照（surface 计数、`cart_consistent` 结果、`unknown` 数量）。每个子步骤后对比，必须一致（2f 除外，单独说明）。
- **测试**：现有 og 测试 + purity 测试全部通过。
- **提交**：每个子步骤单独提交，便于回滚。提交指令由 Cursor 给出，由用户执行。

## 不做的事

- 不建 `apps/meituan/`：目前所有 Meituan 逻辑都能用 profile 数据表达。
- 不建 `profiles/didi.json`：见决定 3。
- 暂缓（待办）：单设备互斥与排队的实现。设计见 `taskspec.md` 第 12 节；目前只有一台手机、一个 Host 在用，等出现多 Host 或开放多调用方入口时再做。

## 固定像素的处理：两段式（2e → 2h）

`ROW_NAME_WINDOW`、`ROW_SPEC_WINDOW`、`ROW_DEDUPE_PX` 是在 1080×2412 设备上标定的像素值。

**为什么不用比例**：比例假设距离随屏幕高度变化，但行距和按钮大小由 dp 决定，像素数由 density 决定。比例化在其他分辨率上会改变回放结果，而且不一定更准确。

**为什么选 dp**：同一个 dp 值在不同屏幕上对应的物理距离基本一致。换算关系是 `px = dp × density / 160`（Android 的标准定义，density 单位为 dpi）。参考设备是 480dpi，所以 260px ≈ 86.7dp（260 × 160 / 480）。

**验收标准（2h）**：
1. 在参考设备上，dp 版本的结果与 2e 的像素版本逐项一致（surface 计数、`cart_consistent`、`unknown` 数量）。
2. 若不一致，逐条解释差异。解释不了的差异不合并。
3.（可选，不作为 2h 完成的前提）在第二种密度的真实样本上检查一致性。

**验收第 3 条的取舍**：
- 原意是证明 `px = dp × density / 160` 的缩放在真机上成立。但 480dpi 上写死 480 的做法也能通过，所以 480 样本无法区分两者。
- 对这个 profile，只有 4 个 px 类参数随密度变化（名字窗口、规格窗口、去重距离、名字下方距离），而且它们只在候选正好落在窗口边界附近时才影响结果。
- 440dpi 的真机样本（购物车面板）检查过：dp 与写死 px 的结果完全相同。落进敏感区间的几何（440 实际距离，规格 (183.3, 200]，名字 (238.3, 260]）需要行距约 110–128 px（480 基准），正常购物车行距约 240 px，屏幕上碰不到这种情况。
- 因此第 3 条很难失败，也几乎证明不了什么。真正的保证来自：合成几何测试覆盖 420 与 440 的缩放；2i 的设备指纹记录每次 run 的真实密度，历史 run 标注为 `assumed`。
- 决定：2h 按上述三项收口。第 3 条只在遇到窗口相关错误、并且有对应的非 480dpi 屏幕时再针对性验证。

**前提**：参考设备 density 为 480（2e 实测）。历史 run 的 journal 没有设备指纹，回放按假设 480 处理，输出标注 `density_sources: assumed`（决定 B1）。2i 已让新 run 在 journal 中记录 density，因此之后的 run 会标注为 `journal`。第 3 条可选的非 480dpi 真实样本只有一份 440 购物车屏，对窗口不敏感，见上文「验收第 3 条的取舍」。

**B1 复验（2026-12-04）**：2i 之后的 run `20261204-024147-839c88` 的 journal 记录了 `device_fingerprint`（480dpi，无 Override），回放标注为 `journal`。该屏是两件商品的购物车面板，投影结果与屏幕一致（名字正确、两行各 1 件、徽章 2、`cart_consistent` 为 true）；440 下的投影结果相同。这只能确认"当前设备是 480dpi、journal 的密度与布局一致"，不能证明历史 run（标注为 `assumed`）当时也是 480dpi，历史 run 保持 `assumed`。同一批次的 run `20261204-023846-4bf330` 用于检查 journal 的写入，它的第 1 步曾误触底部区域（无可见效果），不作为验证依据。

## surface 判定顺序（固定，以 `og/project.py` 为准）

判定是从上到下的 if 链，先命中先返回：

`non_target_app` → `captcha` → `checkout` → `spec_sheet` → `cart_panel` → `store_header` → `item_detail` → `store_menu` → `global_search` → `store_search` → `store_list` → `waimai_home` → `error` → `image_viewer` → `xml_empty` → `unknown`

`tests/test_og_surface_order.py` 守护 `spec_sheet` 与 `item_detail`、`checkout`、`waimai` 之间的先后关系。改顺序前必须先改这个测试。

## 2.0 实现排期

以下是 2.0 的待做项，状态以 2026-12-04 的代码核对为准：

- 已完成（2026-12-04）：TaskSpec v0 编译器（`og/taskspec.py` 的 `compile_taskspec`，范围为 `collection` + `L0`），实现 taskspec 第 5 节的映射。见 taskspec 第 11 节，测试 `tests/test_og_taskspec.py`。
- 已完成：`cycle.py` 读取 `Limits`（`max_steps=10`、`max_wall_s=90`，与 taskspec §6 一致），替代硬编码的 `max_steps=8`；墙钟在每步前检查；耗尽返回 `BUDGET_EXHAUSTED`（原 `MAX_STEPS`，与 taskspec §9 一致）。见 `src/mano_android_use/og/cycle.py` 的 `Limits`、`tests/test_og_cycle.py` 的 `test_cycle_wall_budget_stops_before_next_step`。
- 已决定（taskspec 第 10 节第 9–11 项）：谓词命名分两层（TaskSpec 用 `item_exists` / `attrs`，Ledger 用 `class_exists` / `class_pred`）；v0 删除 `qty`；同款多杯用 `count` 表达（编译为 `class_count`），attrs 相同的单位条目拒绝编译。（2026-12-04 更新：旧文「同款多杯 v0 不支持」已废弃。）
- 已完成（10.2 全部 6 步，2026-12-04）：`class_count` 谓词（第 2 步，`og/ledger.py` 的 `_class_count_ok`，`tests/test_og_class_count.py`）；`ingest` 与 `project_replay` 都按「名字 + 规格原文」行键去重（第 3、4 步，`tests/test_og_cart_identity.py`）；TaskSpec 的同款规则（第 5 步，`og/taskspec.py`）；文档同步（第 6 步）。`Predicate.qty` 字段已删除（`og/ledger.py`，旧键报错）。
- 已完成（2026-12-04，店上下文门）：锁店、品牌拦截（`f_brand`）和回放的店上下文，只读进店页面的店名（`store_header`、`cart_panel`，见 `og/project.py` 的 `ENTERED_STORE_SURFACES` 与 `entered_store`）。`store_list`、`global_search` 等页面的店名只是搜索或列表结果，不锁店、不拦截。修复前：11-30 S04 锁到列表项“悦方广场店”，购物车双杯全部绑不上；12-02 S01 在搜索页被误拦截（`f_brand`）。修复后：11-30 S04 绑定 2 个 witness，12-02 S01 不再拦截，基线门禁 OK。测试 `tests/test_og_store_context.py`（9 项，恢复旧行为时其中 4 项失败）。
- 已完成（2026-12-04，店切换规则，见 taskspec 第 10 节第 13 项）：购物车只有在运行的店上下文（`StoreContext`）是锁定分店时才算证据（绑定 witness、计入 `class_count`、DONE）。离店页（`global_search`、`store_list`）清空上下文，他店店头把上下文设为他店（漂移，不拒绝、不改锁）。12-01 S05 的购物车帧出现在离店之后，因此不计证据，结果仍为 0 witness（这是规则的结果，不再是待定）。live 循环与回放都调用 `og/cycle.py` 的 `step_frame` / `ingest`；回放改为逐帧判 DONE（此前只看最后一帧，与 live 不一致）。代价：离店后要重新看到店头才能恢复归属，可能多一次 Host 介入。测试 `tests/test_og_store_switch.py`（19 项；改成恒真时 7 项失败）。
- 已完成（2026-12-04，加购，10.2 第 6 项）：`profiles/meituan.json` 的 `roles.stepper_plus`；`cart_lines[].plus`；`pick_increment`；`cycle.py` 在 class_count 不足且购物车可归属时点一次 +1，同行数量没变则重看一次，仍没变则 ESCALATE。只对已存在的行加购，qty 0 的新行仍未实现。
- 回放结果（改动后，`scripts/project_replay.py`）：11-30 S02 DONE（锁店后的第一个购物车帧，两杯均为冰）；11-30 S04（W5）DONE（锁店后的购物车帧，两杯均为冰）；12-01 S04 DONE；12-01 S07 DONE；12-01 S05 仍为 0 witness（离店后的购物车，按规则不计）；12-02 S01（AF6，库迪）仍无 DONE，原因不是店上下文：购物车里的美式是“热”（`ice=False`），不满足目标。
- 未做：qty 0 的新行的加购（走选规格路径）；N 的上限与 `limits` 的关系（taskspec 10.2 未决项）；离店后恢复店上下文的动作（目前只能由 Host 回到店头）。
- 待做：审批通道设计（payment-enablement 第 5 项，开启支付前的阻塞项）。
- 待做（暂缓）：设备锁（第 12 节）。
- 待定：多对象任务（第 15 节，未决）。

## 文档维护规则

1. **头部要有核对记录**：每份 og 文档的 `Status` 与 `Last updated` 必须写明核对日期和 commit。只有核对过代码之后才能更新。
2. **决定分三类标注**：
   - **已定**：有依据，写明理由。
   - **待定**：有建议，等待确认。
   - **未决**：没有建议。
   对话里形成的结论，只有写进文档的 `§10` 或"决定"表，才算记录；没写进去的视为未决。
3. **实现状态以代码和测试为准**。文档写"已实现"，必须能指到具体文件或测试。写"未实现"或"未完成"，要确认代码里确实没有。
4. **同一个提交同时更新文档**：每个子步骤的提交，同时更新本文件的状态行，以及受影响的设计文档状态。
5. **每个子步骤结束时对账**：检查文档中的文件路径和函数名是否仍然存在，检查"已完成"和"未完成"的标注是否与代码一致。
6. **不记录未经确认的内容**：未确认的建议放"待定"，不放"已定"。

## 相关文档

- [oas.md](oas.md)：递归对象–动作–状态（契约、策略接口、规则审计；P0 草案，待审阅）
- [taskspec.md](taskspec.md)：TaskSpec 契约与等级定义
- [payment-enablement.md](payment-enablement.md)：开启支付的清单（依赖第 2f 步的 HANDOFF）
