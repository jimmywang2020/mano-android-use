# mau next development plan (active)

**North star:** Host picks goal/plan; mau orchestrates; Grounder sees screenshots; L0 sole execute.

## Status

| Phase | Status |
|-------|--------|
| A Docs / rule / tool narrative | Done |
| B `apply_action` + deprecate propose execute + `via` | Done |
| C Reduce empty spinning (`stuck_same_summary`, playbook) | Done — default `stuck_same_summary=3`; playbook + act grace |
| D Golden eval doc | Done (`docs/eval-golden.md`); `mau eval` CLI optional later |
| E Acceptance Phase 0–5 / Host sign-off | Phase 5.1 Host live filled 2026-11-24 (MCP resume + Meituan dual + DiDi airport); Phase 5 table still human-optional |
| F Local step trace (timing + tokens) | Done — `step` runs in `trace.jsonl` + `mau trace` |
| G MCP soft wall budget + L0/propose spans | Done — `TIME_BUDGET` / `continue_hint`; `propose_step` / `l0_step` + `by_via` |
| H Unchanged-screen + tree-first vision gating | Done — `tree_hints` / quoted labels → `tree_shortcut`; `docs/eval-vision-gating.md` |
| I Structured run memory (cross-stage progress, ResumeSpec always, Grounder instruction, evidence_refs) | Done — `ea1fb08` wave |
| J Host TaskState (`task_patch` + `progress_json`) | Done — `913d00f`; MCP resume drill verified |
| K Recipe gates (`forbid_labels` / production DiDi plans) | Done — `d0d90ae` |
| L Optional U2 observe backend | Done (opt-in) — default remains ADB; `docs/eval-latency.md` |
| **M Anti-redo (Host编排 + mau Guard)** | **Done** — M0–M5 code + Host live Phase 5.1 sign-off 2026-11-24 (`docs/acceptance.md`) |
| **N Label index + safe tree_shortcut** | **Done** — N0–N5 (DiDi live GOAL 2026-11-24; Meituan via fixture+live XML) |
| **O Host Continuity (A short runs + B lost-MCP)** | **Done*** — O0–O2+O4–O6 Meituan live PASS 2026-11-26; O3 optional leftover |
| **P Cut spin (wrong-page / soft-gate / dull hints)** | **Done*** — P0–P5; live PASS* 2026-11-26 (~3.7min mau vs O6 5.5) |
| **Q Wall-clock hygiene (no STUCK→L0; dump137; dynamic C hints)** | **Done*** — Q0–Q3 + Q4/Q4r2 live 2026-11-26（completion OK；墙钟≲3min 未达，见 acceptance） |
| **R Orchestration hard gate + wall leftovers** | **Done*** — R0–R5 + R4 smoke + Q4r3 live 2026-11-27（完成 OK；墙钟~6.7min 未达 ≲3min，见 acceptance） |
| **S In-loop wrong-context early stop** | **Done*** — S0–S4；见 acceptance |
| **T Enter-once + gap compress (enforce)** | **Done*** — T0–T4；MCP dual-drink PASS* 墙钟~8.8min（&lt;S4 12；未达 ≲3）；见 acceptance |
| **U World-state loop（对齐 CU 手感）** | **Done*** — U0–U4 + U5 live（粿条 PASS* / 瑞幸 FAIL*）；见 acceptance |
| **V Explore + Verify APIs** | **Done*** — V0–V4；V5 live 部分（进店 OK，explore 出店）；见 acceptance |
| **W Context Roles（三桶合同）** | **Done*** — W0–W4；W5 live PASS*（完成~10min，explore 空耗）；见 acceptance |
| **X Surface-gated explore** | **Done*** — X0–X4；X5 live PASS*（完成~5.2min，explore=0；未达 ≲3min） |
| **Y Enter-once + type-in-run** | **Done*** — Y0–Y4 + Y5 live PASS*（完成~3.3min；未达 ≲3min；A′/L0 纠偏税） |
| **Z Wall ≤100s** | **Done*** — Z0–Z4 PASS；Z5 live FAIL*/PASS*混（进店 A2 税；未达 ≤100s） |
| **AA Arrive→search-add** | **Done*** — AA0–AA4 PASS；AA5 live FAIL*（堂食店假到店→explore→-32001） |
| **AB Strong arrive + task↔ui** | **Done*** — AB0–AB5 PASS；AB6 live PASS* 墙钟~523s（完成；店头 SKU explore 税） |
| **AC Open-search handoff** | **Done*** — AC0–AC4 PASS；AC5×5 FAIL* 墙钟（最佳~342s；中位~9min）→ **Phase AD** |
| **AD Sheet-aware 2nd SKU + gap/stage cap** | **Done*** — AD0–AD5；AD6 live 可与 AE 并行另窗（AD 合同保留） |
| **AE Stage↔ui preflight（硬闭环）** | **Done*** — AE0–AE6 PASS；AE7 live PASS*（完成+闸有效；墙~6–7min / ~11 枪，未回 Y）→ **Phase AF** |
| **AF API 强制 Y-thin（闸保留）** | **Done*** — AF0–AF5 Done；AF6 live×3 **FAIL**（0/3 墙≲220s，2026-12-15）→ **Phase AG** |
| **AG Slot commit 验真闸** | **Done*** — AG0–AG5 code Done；AG6 live×1 **PASS** 2026-12-15 |
| **AG7 Host 合同强制** | **Done*** — AG7.0–7.4 code/docs PASS；7.5 live 另窗可选 |
| **AG8 每槽 verify + 进店品牌/外送** | **Done*** — AG8.1–8.2 code；8.3 live 另窗待 |
| **AH terminate/type 落地** | **Done*** — code：`terminate:success` 不当 DONE；type 须落入输入框（见 `act_verify`） |
| **AI–AO 缺口×保留（Skydive 对照）** | **挂起 2026-12-29** — 计划仍保留；代码不开工 |
| **AP 日志规范化（thread → trace → run）** | **Done 2026-12-28** — AP0–AP8；见 [`tracing.md`](tracing.md) |

## Phase AI–AO — 缺口 × 保留（只做两边都硬的）

**Why：** 对照 Skydive / Freefall / openSkydive 后，只补 mau 缺、且必须挂在现有 Host 合同上的循环结构。不改北星，不换产品形态。

**North star 不变：** Host 选题；mau 编排；Grounder 看图；L0 执行。

**交叉硬约束（每相都要守）：**

- 短 MCP：默认 ~90s / `max_steps≈10`；禁止一次调用跑完整单
- 交还点仍是 `task_patch` + `resume.do`；丢响应仍 `resume_from_trace`
- `tree_hints` ≠ `success_check`；`GOAL_REACHED` ≠ `completed_slots`；写槽只经 `commit_slot`
- 支付 / 提交仍 `NEED_HUMAN` / `BLOCKED_BY_POLICY`
- 零新 SKU 进引擎；业务针留在 slots / recipe
- 三目标：完成不降；墙钟下降；泛化（闸通用）

**已确认（2026-12-22）：**

| 项 | 决议 |
|----|------|
| 范围 | AI–AO 七项都写入；按波次做 |
| 第一波 | AI → AJ → AK；unit 过后 **停**，live 另窗 |
| AJ 形态 | 树快捷连做；miss / 需看图再叫 VLM |
| AK 确认 | Host/Cursor 问人；`NEED_CONFIRM` + `task_patch` 续跑 |
| 快判断模型 | 规则 Decider 必有、默认；外部决策模型可选、默认 off。候选见下，**不绑死 Jev** |
| 开工 | **挂起 2026-12-29**。恢复前不写代码 |

### 快判断 backend（AI，可选）

规则先判。仅当规则给不出稳定是否时，才可问外部 Decider。Decider **不得**写 `completed_slots`、不得批准支付、不得绕过 `success_check`。

| 档 | Backend | 接入 | 图 | 备注 |
|----|---------|------|----|------|
| 0 默认 | `local` 规则 / 启发式 | 无新 key | 树 + 现有 success/Safety | 无外部模型时的地板 |
| 1 少新供应商 | 现有 Grounder 结构化是否题（DashScope / 智谱） | 已有 `.env` key | 可截图 | 仍走 chat，比专用决策模型慢，但是零新账号 |
| 2 专用决策 | TypeSafe **Jev**（`jev-latest` / `jev-1.14`） | `TYPESAFE_API_KEY`；或 OpenRouter `typesafe/jev-1.14` | TypeSafe 直连可带图（需 images header）；OpenRouter 路径目前不收图 | Freefall 同款 Decider |
| 2 专用决策 | OpenAI **`gpt-6-luna`** Decisions | `OPENAI_API_KEY`；`/v1/decisions` | 可 | Freefall 默认决策档之一 |
| 2 专用决策 | Gemini **Decision 1 / 2** | `GEMINI_API_KEY` | 可（多图） | |
| 3 其它云 | Cloudflare Clef、Nace Drex、Perplexity `pplx-decider`、Microsoft Decision、Fireworks rune、Databricks OpenJev | 各家 key | 部分可图 | 本计划不首发；接口留 `vendor:model` |
| 3 本机 | vLLM 结构化决策、Laya、Bespoke Nimble、Strands Decider | 本机 `api_base` | 通常无图 | 离线可选 |

推荐默认顺序：`local` →（可选）已有 Grounder 结构化 →（可选）Jev 或 Luna 或 Gemini Decision。截图外送新供应商须单独同意；第一版 state 优先树摘要 + 目标。

环境（开工后才加）：`MAU_DECIDER=local`（默认）；`MAU_DECIDER=typesafe:jev-latest` 等。无 key 或调用失败 → 回退 `local`，不得把失败当成 `step_done`。

### Success metrics（三目标）

| # | 目标 | 衡量 |
|---|------|------|
| 1 | 完成 | 假 GOAL 不升；GOAL 仍须 success_check；需验真槽仍须 commit；支付仍停 |
| 2 | 墙钟 | 第一波：幸福路径 VLM 次数下降；MCP 预算不拉长；live 另窗再记墙三分 |
| 3 | 泛化 | Decider / 树连做 / NEED_CONFIRM 不写美团 SKU；换 App 只换 slots |

### 不做

语音、覆盖层、桌面 Background、任意换 Grounder 主模型、脑手拆进程、og 2.0、加长单次 MCP、Decider 直接 DONE、支付 Allow 放行。

### 波次与子相

| ID | 交叉 | Scope | Exit |
|----|------|--------|------|
| **AI0** | — | 本节 + acceptance 骨架 | Docs **confirmed** |
| **AI1** | 快判断 × GOAL≠commit | `Decider` 接口 + `local` 规则：`step_done` / `risk` / `needs_replan` / `surface`；trace `decide_ms` | Code + unit；无外部 key 回归绿 |
| **AI2** | 同上 | 可选外部 backend（Grounder 结构化 / Jev / Luna / Gemini）；默认 off；失败回退 local | Code + unit；Decider 不得单独 GOAL |
| **AI3** | 同上 | tips：Decider 建议 ≠ commit | Docs |
| **AJ1** | 一枪多步 × 短预算 | 同枪连续 `tree_shortcut` + 每步 check；miss 才 VLM；Safety/Guard/AH 每步过；仍 TIME_BUDGET | Code + unit |
| **AJ2** | 同上 | trace：`tree_burst` 步数、VLM 次数 | Code + unit |
| **AK1** | 确认后继续 × 支付硬停 | `NEED_CONFIRM`；无票据不执行；支付类不走 Confirm | Code + unit |
| **AK2** | 同上 | `resume.do` 带确认票据；`cold_start=false` | Code + unit |
| **AK3** | 同上 | tips / playbook / rule | Docs |
| **W1-stop** | — | 第一波停；live 另窗 | acceptance |
| **AL1** | 变了才看 × ui 桶 | XML 指纹 + 截图未变则跳过满观察；更新 `verified_t`；变则更新 evidence；shot-only 仍 `summary_stale` | Code + unit |
| **AM1** | 中途改口 × 三桶 | 续跑改口：新 goal/slot 写 task、旧 stage 作废、`dont: resend_same_goal`；环内不改当前枪目标 | Code + unit |
| **AN1** | 人占用暂停 × ready / 禁 L0 主环 | 非本 loop 的界面突变 → `NEED_HUMAN`；不 BACK；Host 不得 L0 抢回 | Code + unit |
| **AO1** | 流式执行 × Safety/Guard/via | 已解析动作立即执行；闸每步过；`via=android_run`；真流式等 Grounder 支持 | Code + unit |
| **AO2** | 同上 | `early_done`：check 已完成则取消未执行动作 | Code + unit |

**Order:** 挂起。恢复后再按 AI1–AI3 → AJ1–AJ2 → AK1–AK3 → **停** →（另窗 live）→ AL1 → AM1 → AN1 → AO1–AO2。

### 文件落点（预期，开工后）

| 路径 | 变更 |
|------|------|
| `src/mano_android_use/decide.py`（新） | Decider 接口 + local + 可选 HTTP backend |
| `run_loop.py` | 环内 decide；tree burst；NEED_CONFIRM；early_done |
| `safety.py` | Confirm 类 vs 支付硬停 分流 |
| `mcp_server.py` / `cli.py` | `NEED_CONFIRM`、确认票据、`MAU_DECIDER` |
| `tips.py` / playbook / rule | Host：Confirm 问人；Decider≠commit |
| `tests/test_decide.py` 等 | 门闩：不得单独 GOAL、无 key 回退、支付不 Confirm |
| `.env.example` | `MAU_DECIDER` 与可选决策 key（默认注释掉） |

### Risks

| 风险 | 缓解 |
|------|------|
| Decider 假 `step_done` | 只作建议；GOAL 仍只来自 success_check |
| 树连做点错 | 每步 check + Guard；miss 立即停 burst 交 VLM 或 Host |
| NEED_CONFIRM 被 Host 忽略 | 无票据不执行；tips 硬句 |
| 新供应商看到截图 | 默认 local；送图需显式打开 |
| 为墙钟拉长单枪 | 预算与 max_steps 不放宽 |

### 与前后相

- **AH：** 已挡住模型口头 DONE 与假 type；AI 的 `step_done` 不得推翻 AH。
- **AG：** commit 闸保留；AI/AJ 只影响停枪与步数，不写槽。
- **AF：** Y-thin 短枪保留；AJ 是枪内少 VLM，不是并槽。
- **AG8.3 live** 仍另窗待；不与本计划绑死。

## Phase AP — 日志规范化

**Why：** `journal.jsonl` 平铺记录，没有父子关系；多次调用之间缺少共同 ID；grounder 的 prompt 和每次尝试的原始回复没有留下；`step_ms` 由三个阶段相加，会漏掉其余耗时。

**命名：** `thread` 是一个任务，`trace` 是一次调用，`run` 是调用里的一个操作。格式以 [`tracing.md`](tracing.md) 为准。

**约束：**

- 只覆盖 1.0。og 长期挂起，不接入，`og/`、`og_model.py` 和 og 脚本保持不动。
- 每个子相单独提交，`pytest` 保持通过。
- AP1–AP7 过渡期 `journal.jsonl` 按旧格式并行写入，AP8 起 1.0 停写。
- 不改变编排行为、预算和安全闸。

| ID | Scope | Exit |
|----|-------|------|
| **AP0** | `docs/tracing.md` + 本节 + acceptance 骨架 | Docs |
| **AP1** | 旧 `run_id` / `run_dir` / `runs_root` / `begin_run` / `new_run` 改为 `trace_id` / `trace_dir` / `traces_root` / `begin_trace` / `new_trace`；目录改为 `traces/<thread_id>/<trace_id>/`；`resume_from_trace`；旧日志兼容读取 | 1.0 代码里没有旧含义的 `run_id`（兼容别名和旧 `journal.jsonl` 除外）；旧 `runs/` 仍能读取。**Done** |
| **AP2** | 新增 `tracing.py`：`contextvars` run 栈、`tracer.run()`、`tracer.event()`、`MAU_TRACE` | 单测覆盖嵌套、异常、无父节点、上下文隔离、写失败不中断。**Done** |
| **AP3** | MCP 和 CLI 入口包装；每次调用一条 trace；根 run 记录参数和版本信息 | 连续 `android_run` 和 `verify_cart` 得到两个 `trace_id`；STUCK 后的 L0 闸不受影响。**Done** |
| **AP4** | `step` run；设备动作 run；旧事件转发；唯一附件文件名 | 假设备跑 `android_run`，树结构正确，每个 run 都有结束时间。**Done** |
| **AP5** | `grounder` / `grounder_call` / `normalize_action` | 解析失败重试时，每次尝试的原始回复和 token 都可见。**Done** |
| **AP6** | `thread_id`、`stage`、`new_thread`；写入 `task_patch` 和 `resume` | 同一 thread 的调用落在同一目录，可汇总耗时、token 和调用间隔。**Done** |
| **AP7** | `cost_report` 改从 `trace.jsonl` 计算，输出字段不变；`mau trace` 增加树形展示和 thread 汇总 | 新旧算法 token 总数一致；总耗时接近实际经过时间。**Done** |
| **AP8** | `resume_from_trace`、`trace_report`、`kpi`、`journal_tail` 迁到 `trace.jsonl` 后停写 `journal.jsonl`；feedback；跨任务汇总；清理命令。LangSmith 导出器挂起 | 新 trace 只靠 `trace.jsonl` 即可恢复和统计。**Done** |

**Order:** AP0–AP8（Done）。

### 文件落点

| 路径 | 变更 |
|------|------|
| `src/mano_android_use/tracing.py`（新） | Tracer、schema、旧日志兼容读取 |
| `trace_entry.py`（新） | 每次调用开 trace、根 run 的参数和版本信息 |
| `trace_ops.py`（新） | `step`、设备动作和内嵌检查 run；旧事件转发 |
| `session.py` | `begin_trace`、`open_trace`、设备动作 run、事件转发、og 兼容别名 |
| `observe_backend.py` | 唯一附件文件名 |
| `run_loop.py` / `run_plan.py` | `step` / `stage` run，`task_patch` 带 ID |
| `grounder.py` / `trace_grounder.py`（新） | 每次模型请求和解析 |
| `mcp_server.py` / `cli.py` | 入口包装、`thread_id` 参数、`resume_from_trace` |
| `trace_cost.py`（新） | 从 `trace.jsonl` 计算步骤成本、树形展示 |
| `trace_admin.py`（新） | feedback、`trace-stats`、`trace-clean` |
| `trace_report.py` / `kpi.py` / `resume_from_trace.py` | 迁移读取 |
| `.gitignore` / `.env.example` / `mcp.json` / `examples/mcp.*` / `scripts/mau-mcp-with-mumu.sh` | `traces/`、`MAU_TRACES_DIR`、`MAU_TRACE` |
| `tips.py` / playbook / `rules/` / `.cursor/rules/mau-android-agent.mdc` / `skills/mano-android-use/SKILL.md` / README | 新名称和 `thread_id` 回传 |

### Risks

| 风险 | 缓解 |
|------|------|
| `run_id` 同名不同义 | AP1 先腾出旧名；`journal.jsonl` 与 `trace.jsonl` 按文件名区分 |
| og 静默失效 | `DeviceSession` 保留 `run_id`、`run_dir`、`begin_run` 别名；og 不开 trace，仍写 `journal.jsonl` |
| 开 trace 时解除 STUCK 后的 L0 闸 | 切换日志目录与解除闸分开 |
| 每次调用都重读设备指纹 | 会话内缓存 |
| mano Core 写死 `step-NN.png` | 采集后由 mau 移到唯一文件名 |
| 入口包装丢失 MCP 参数 | 保留原函数签名，并加签名测试 |
| 进程中断时未结束的 run 丢失 | 已结束的子 run 立即落盘 |
| 日志体积和隐私 | `MAU_TRACE` 开关；图片只存路径；显式清理 |

### 与前后相

- **AI–AO：** 两者都改 `run_loop.py`，不同时开工。AP 先落地的话，AI 的 `decide_ms` 和 AJ 的 `tree_burst` 直接记成 run 或 event。
- `scripts/project_replay.py` 等回放脚本服务于 og，继续只读旧 `runs/`。

## Phase AG — Slot commit 验真闸（焊进工具）

**Why (AF6)：** 枪停靠裸「已添加N件」假 GOAL；Host 把 `GOAL_REACHED` OR-merge 进 `completed_slots`，下一枪吃假进度（#2：2×生椰）。`verify_cart` / `on_done` 已有，但是 **软纪律**。要把 2.0「验真」语义焊进 1.0 默认交换：**未 verify 不得 commit 槽。**

**North star 不变。** 不引入 LangGraph；不把逐步 verify 丢给 Host；不加美团 FSM。

**一句话：** `success_check` 仍只停枪；**`completed_slots` 只经 `commit_slot`（验真通过）写入。**

### Success metrics

| # | 目标 | 度量 |
|---|------|------|
| 1 | 假进度 | 加购槽 GOAL 后 `task_patch.progress.completed_slots` **不含**该槽，直至 VERIFIED |
| 2 | Host 合同 | `needs_verify` + `resume.do` → `verify_cart`/`commit_slot`；tips/rule 硬句 |
| 3 | 回归 | dual-drink slots：B/C 无 verify 无法 `next_slot` 到下游；unit + 1×live 烟 |

### 不做

自动开抽屉进 `android_run` 主环；Host 逐步复验每一屏；把 Ledger/og 读回整锅搬进 1.0。

### Sub-phases

| ID | Scope | Exit |
|----|--------|------|
| **AG0** | 本合同 + acceptance 骨架；AF6→Done*；`failure-taxonomy` 链到 commit 规则 | Docs **Done** |
| **AG1** | Slot 合同：`host_notes.verify_key` / `forbid_when_done.sku_keys` → `requires_verify: true`；A/A1 默认 false；B/C/D true | Code **Done** |
| **AG2** | `on_done` / `next_slot`：**拒绝**在无 `verified_slots` 时把 requires_verify 槽当完成；暴露 `pending_verify` | Code **Done** |
| **AG3** | `android_run` `GOAL_REACHED`：`task_patch` **不** append 该槽 id；设 `needs_verify` + `resume.do`→commit_slot | Code **Done** |
| **AG4** | MCP/CLI：`commit_slot`；`verify_cart` 空格归一 + `commit_hint`；`MCP_REV=ag-commit-slot-20261215` | Code **Done** |
| **AG5** | tips / rule / playbook / 半页合同：GOAL≠completed | Docs **Done** |
| **AG6** | Live×1 烟：B→needs_verify→commit→C→commit→D | Live **PASS** 2026-12-15 |

**Order:** AG0–AG5 → **停** →（另窗 AG6）→ **AG7**.

### Phase AG7 — Host 合同强制（范围 B）

**Why：** AG0–AG6 有 `needs_verify`/`commit_slot`，但 Host 可不种 `active_slot`、手写 OR-merge `completed_slots`。AG7 焊默认路径。

| ID | Scope | Exit |
|----|--------|------|
| **AG7.0** | plan-next + acceptance 骨架 | Docs |
| **AG7.1** | rule/tips/playbook 默认句；`MCP_REV=ag7-host-contract-20261215` | Docs |
| **AG7.2** | `sanitize_progress_for_slots` 剥非法 completed + warnings | Code + unit |
| **AG7.3** | `android_run`/`mau run`：`slots_path`+`slot_id` 种 `active_slot`；SlotSpec 覆盖 goal/hints | Code + unit |
| **AG7.4** | `slot_peek` tip + sanitize warnings | Code |
| **AG7.5** | Live×1 烟（另窗，可选）：只走 `slot_id`+`commit_slot` | acceptance 待另窗 |

**一句话：** 默认句禁止手写 completed；ingest 剥非法槽；`android_run(slot_id=)` 服务端种闸。

### 交换形状（目标）

```text
android_run → GOAL_REACHED
  task_patch.progress.completed_slots   # 不含本槽（若 requires_verify）
  needs_verify: { slot_id, sku_keys, min_count, evidence_refs }
  resume.do: commit_slot | verify_cart

commit_slot / verify_cart(VERIFIED) →
  progress.completed_slots += [slot_id]
  progress.verified_slots += [slot_id]
  world/policy ← forbid_when_done
```

### 文件落点

| 路径 | 变更 |
|------|------|
| `host_slots.py` | `requires_verify`；`on_done` 门闩；`pending_verify`；`commit_slot` 纯函数 |
| `run_loop.py` / `build_task_patch` | GOAL 时不偷偷完成槽；`needs_verify` |
| `mcp_server.py` / `cli.py` | `commit_slot`；`MCP_REV` |
| `verify_cart.py` | 可选 normalize SKU 空白；返回 `commit_hint` |
| slots JSON | B/C/D 标明 verify；A/A1 显式免验 |
| tips / rule / playbook / `failure-taxonomy.md` / acceptance | Host 硬纪律 |
| `tests/test_host_slots.py` 等 | 门闩矩阵 |

### Risks

| 风险 | 缓解 |
|------|------|
| Host 忽略 `needs_verify` 仍手写 progress | `next_slot` 读 `verified_slots`；缺则卡住 + tip |
| verify 必须开抽屉，墙+1 枪 | 合同允许；短枪 `open_cart`→`commit_slot`；计入墙三分 |
| `标准美式` vs `标准 美式` | AG4 normalize / slots 双针 |
| 非加购槽误要求 verify | 仅 `verify_key` 或 `forbid_when_done.sku_keys` 或 slot 显式 flag |

### 与前后相

- **AF：** Y-thin 保留；AG 修假进度，不解决墙≲220s（可另开复测）。
- **P7：** AG 落地后再固定起点多臂，避免 og/1.0 都吃假 `completed_slots`。

## Phase AF — API / 标准交换强制 Y-thin（闸保留）

**Why (AE7)：** AE 闸关住了错 stage，但 **Wire 标准化 ≠ Host 闭环**。AE7 完成 OK、墙~**6–7min** / ~**11×**`android_run`（对标 Y5~219s / ~4 枪）。主税 = Host 不 echo `resume.do`、可见 SKU2 仍改搜、STUCK→L0/dump、gap≫60s。需要的不是再加业务 FSM，而是 **用 API/合同把默认路径压回 Y**。

**North star 不变。** 不回撤 W…AE。不做美团 FSM / 第五 Agent / 加长单槽。

**一句话：** 正确性闸（AB/AC/AD/AE）继续托底；**默认路径 = Y 瘦路径**，靠 `pick_affordance` + MCP/ResumeSpec **强制**，tips 只辅。

### Success metrics（三目标）

| # | 目标 | 衡量 | 基线 | 本 Phase 期望 | 评估 |
|---|------|------|------|---------------|------|
| 1 | 完成 | 双杯 verify + 停支付；mismatch 后跟 `resume.do` | AE7 PASS* | 不降 | 持平 |
| 2 | 墙钟 | A→verify | Y~219；AE7~410+ | **≲220s≥2/3 live**；**≤5 枪**；C 在 SKU2 可见时 **0×type_replace**；STUCK 后 **L0 主环=0**；真 Host gap Σ **≪60s**（目标 20–45s） | **主升** |
| 3 | 泛化 | chrome / affordance id | AE 针 | pick 表通用；**零新 SKU 进 mau**；闸集不扩（仅 FP + 一条 C 软闸） | 升 |

### Locked design

#### Y 瘦路径（默认枪结构，冻结）

| # | 槽 | affordance | 成功 |
|---|-----|------------|------|
| 1 | A | `enter_store` | 强 arrive |
| 2 | A1 | `open_search`（可 skip） | 请输入商品名 |
| 3 | B | `acquire_sku1`（type+spec+add；STUCK 才拆） | 已添加1件 |
| 4 | C | `list_tap_sku2` / 先 `dismiss_sheet`；**禁止默认 `type_replace`** | 已添加2件 |
| 5 | D | `verify_cart`（工具；理想不计第 6 次 android_run） | VERIFIED |

`type_replace`：**仅** ui 断言 SKU2 **ABSENT**（find/explore ≤1）。

#### API / 标准交换（强制瘦路径）

| 方向 | 合同 | AF 强制点 |
|------|------|-----------|
| Host→mau | MCP `android_run` | 下一枪优先 **结构 echo `resume.do`**；或 `pick_affordance`→`build_stage` 产出的窄 goal/hints（禁槽位默认改搜话术直出） |
| mau→Host | `task_patch.v1` | 每枪 `context{ui,task,stage}` + `resume.do`；B GOAL 且 ui 见 SKU2 → do=**list_tap**；C 违例 type_replace∧SKU2 可见 → **软闸**（preflight `P-c` 或等价） |
| 三桶合流 | `pick_affordance(task, ui)→stage` | `host_slots` 纯函数；**B→C 默认 0×find**（digest 够用） |
| STUCK | ResumeSpec `dont` | 硬写 `L0_main_loop`；连续 `ui_refresh_error` 早停，禁 force_l0 连环 |
| gap | 纪律+KPI | GOAL/MISMATCH 后 **立即**下一 MCP；验收记 host_gap |

C 决策表（pick 唯一出口）：sheet+未加本杯→`confirm_add`；sheet+残层→`dismiss_sheet`；无 sheet+SKU2 可见→`list_tap`；ABSENT→`type_replace`；不确定→find≤1 且不发 run。

#### 正确性闸（保留）

AB 强到店 / AC A1+header / AD sheet 假 GOAL / AE preflight+`force_stage` —— **全部保留**；收紧 wrong_store 首页瓷片 FP；sheet+confirm 时 recover **禁 BACK 拆层**。

#### 非目标

取消 AE/AD 换墙钟；美团 FSM；SKU 硬编码进 mau；加长单槽；第五 Agent。

### Sub-phases

| ID | Scope | Exit | ① | ② | ③ |
|----|--------|------|---|---|---|
| **AF0** | 本节 + acceptance AE7/AF 骨架；AE→Done* | Docs **Done** | — | — | — |
| **AF1** | tips/rule/playbook：echo do + Y 枪表 + 合流 4 步；`MCP_REV=phase-af-y-thin` | Docs **Done** | → | ↑ | ↑ |
| **AF2** | slots `candidates` + `pick_affordance`/`build_stage_from_ui` + unit | Code **Done** | ↑ | ↑↑ | ↑ |
| **AF3** | mau：`P-c`；B→C list_tap do；sheet 禁 BACK；wrong_store FP | Code **Done** | ↑ | ↑↑ | ↑ |
| **AF4** | STUCK/`dont: L0_main_loop`；post_stop KPI | Code **Done*** | → | ↑ | → |
| **AF5** | acceptance KPI：墙三分、枪结构、改搜/L0/gap | Docs **Done** | — | — | — |
| **AF6** | Live×3（另窗）≲220s≥2/3 | acceptance | 验① | 验② | 验③ |

**Order:** AF0–AF5 **Done** → **停** →（另窗 AF6）。

### 文件落点（预期）

| 路径 | 变更 |
|------|------|
| `docs/plan-next.md` / `acceptance.md` / playbook / tips / rule | AF 合同 |
| `docs/examples/slots/meituan-dual-drink.slots.json` + plan/recipe | candidates / list-first 默认 |
| `src/mano_android_use/host_slots.py` + tests | pick/build API |
| `stage_preflight.py` / `run_loop.py` | P-c 软闸；sheet 禁 BACK；FP |
| `examples/mcp.cursor.json` | `MCP_REV=phase-af-y-thin` |

### Risks

| 风险 | 缓解 |
|------|------|
| 新针变暗 FSM | 只加一条 chrome 针；intent=`other` 仍放行 |
| Host 仍忽略 do | AF6 机制 FAIL*；rule 硬句 |
| gap 仍大 | KPI 曝光；不把思考写进 mau |
| 禁 BACK 卡死 | K 次后 STUCK + confirm_add repair |

### AE7 反事实 → AF 杠杆

| AE7 税 | AF 手段 |
|--------|---------|
| ~11 枪 / 改搜 C | pick + list-first 默认 + P-c |
| STUCK 后 L0/OpenATX | `dont: L0_main_loop` + dump 早停 |
| Host gap ≫60s | echo do + 即时续跑 KPI |
| wrong_store / 小象 FP | 收紧 P-enter 条件 |

## Phase AE — Stage↔ui preflight (hard Context closed loop) — Done*

**Why (AD live 复盘 Q1–Q4)：** 1–4 同源——**Host 用过期/臆造 stage 覆盖 live ui**。W 已建三桶 + tips「切槽看图」；AD 已 **否决假 GOAL**（弹层下 list/search）与 ResumeSpec dont；仍缺 **开跑闸门**：错误 stage 会被跑到 STUCK/BUDGET。墙钟相对 Y5~219s 变差的主因之一是失步空转 + Host gap，不是 Grounder 变慢。

**North star 不变：** Host 定 task；mau 编排；Grounder 看图；L0 执行。  
**不回撤** W/X/Y/Z/AA/AB/AC/AD；**不做** 美团 FSM / 第五 Agent / Session 自动改买 / 加长单槽代切枪。

### Success metrics（三目标）

| # | 目标 | 衡量 | 基线 | 本 Phase 期望 | 评估 |
|---|------|------|------|---------------|------|
| 1 | 完成 | 双杯 verify + 停支付；`CONTEXT_MISMATCH` 后 Host 跟 `resume.do` 仍能完成 | AD 可完成但易空转 | 完成率不降；失步空转枪 **↓** | **持平→升** |
| 2 | 墙钟 | A→verify | Y~219s；AD 实测常 ≫5min | **先稳 ≲3.5min（Y）**；冲 ≤100s 仍北星；幸福 ≤5 枪；mismatch 后 0×同错 stage 重开 | **主升** |
| 3 | 泛化 | 规则用 chrome 针 | AD 假 GOAL 针 | preflight 针通用（sheet/搜框/店卡/列表）；**零 SKU 字面进 mau**；`force_stage` 逃生 | **升** |

**取舍：** ② 主验收；误拒时用 `force_stage=true` 保①；针集合冻结在 AE1，新增针须另开子相。

### 问题→闸门映射（AD Q1–Q4）

| AD 现象 | Preflight 针 ID | 冲突时 mau 行为 |
|---------|-----------------|-----------------|
| 店卡已出仍继续搜品牌 | **P-enter** | `CONTEXT_MISMATCH`；`do.goal`≈点店名卡进店；hints=店卡/自取相关 chrome，**非**再搜 |
| B 未见货不举证就乱切 | **P-absent**（弱） | 不在入口强杀；在枪内/STUCK ResumeSpec 要求 explore 或下滑后再切 C（AE4）；入口只挡「搜框未开却 type」类 |
| A1 已开搜框仍开「点搜索」或空等 | **P-searchbox** | 早 `GOAL_REACHED`（success 已是请输入商品名）**或** mismatch→`do`=直接 type SKU（若 progress 有下一针） |
| 层已开仍写「去选规格」 | **P-sheet** | mismatch；`do`=只点「加入购物车」/success=`已添加N件`；`dont: type_query_while_sheet` |

### Locked design

#### 入口算法（每枪 `android_run` 开头）

```
observe(ui)  # 一次；计入 observe_ms / wall
intent = classify_stage_intent(goal, tree_hints, success_check)  # 通用类别，非业务 FSM
verdict = preflight(ui, intent, progress)
if verdict.ok:
    进入既有 run_loop
elif force_stage:
    trace event preflight_bypassed; 进入 run_loop
else:
    返回 status=CONTEXT_MISMATCH
         reason=verdict.code
         task_patch + resume.do = verdict.repair   # 已填窄 goal/hints/success
         不跑 Grounder 主环
```

#### Stage intent 类别（冻结集合，AE1）

| intent | 启发式（goal/success/hints 子串） | 备注 |
|--------|----------------------------------|------|
| `open_search` | 顶栏搜索 / 放大镜 / 直到请输入商品名 | A1 |
| `type_search` | 输入…并搜索 / type-in-run / 改搜 | B/C 搜 |
| `open_spec` | 点…选规格 / 打开规格 | 开层 |
| `confirm_add` | 加入购物车 / 选好了 / 已添加N件 | 加购 |
| `enter_store` | 打开…进入…门店 / 搜索品牌并进入 | A |
| `dismiss_sheet` | 关掉弹层 / 关闭规格 | C 前置 |
| `other` | 其余 | **不拦截**（保③） |

#### UI 谓词（复用 AD/AB，禁止新 SKU）

| 谓词 | 来源 |
|------|------|
| `sheet_open` | `is_spec_sheet_open`（份量/杯型/已选规格） |
| `searchbox_open` | 「请输入商品名」∈ blob |
| `store_header` | `is_store_header_without_search` / 商家背景墙 |
| `wrong_store` | `wrong_store_chrome` |
| `list_shop_cards` | 列表 chrome + 店名卡模式（综合排序/起送等）且非 in-store 搜框——**仅用于 P-enter 提示，不自动点具体店** |

#### 冲突矩阵（硬）

| ui 状态 \ intent | open_search | type_search | open_spec | confirm_add | enter_store |
|------------------|-------------|-------------|-----------|-------------|-------------|
| sheet_open | MISMATCH→confirm/dismiss | MISMATCH | MISMATCH→confirm_add | OK | other |
| searchbox_open | OK/早 GOAL | OK | OK | OK | — |
| searchbox_open + intent=open_search | **早 GOAL 或 MISMATCH→type** | — | — | — | — |
| sheet_open + intent=open_spec | — | — | **MISMATCH→confirm_add** | OK | — |
| list_shop_cards + enter_store 已见可进店却 goal 仍「再搜」 | — | — | — | — | **MISMATCH→tap_store_card**（repair 通用文案） |

`other` / 未知 ui → **放行**（避免误伤）。

#### 返回合同

- 新终端态：`CONTEXT_MISMATCH`（计入非 OK；**不**记 GOAL；**不**消耗 Host「同 done_when 第二枪」名额的成功侧）。  
- `resume.next_actor=host`；`do` 必须可直接再调 `android_run`；`dont` 含触发针相关项。  
- `task_patch.context.ui` = 刚 observe 的 ui；`context.stage` = **repair 后的 stage**（让 Host 看到校正）。  
- `warnings[]` / `needs_confirm`：可选列出冲突摘要。  
- MCP/CLI：`force_stage: bool = false`；`trace.jsonl` event `stage_preflight` `{ok, code, bypassed}`。

#### Host 纪律（tips/rule，AE5）

1. 收到 `CONTEXT_MISMATCH` → **禁止**原 goal 重发；必须用 `resume.do` 或按 ui 重写 stage。  
2. GOAL 后仍 **立即**下一枪（AE 不解决 gap 思考时长，但减少「写错再跑」的 gap 税）。  
3. Override 仅当 digest 明显错：`force_stage=true` 一次并看图。

### Sub-phases

| ID | Scope | Exit | ① | ② | ③ |
|----|--------|------|---|---|---|
| **AE0** | 本节 + AD Q1–Q4 映射；acceptance 骨架 | Docs **Done** | — | — | — |
| **AE1** | `stage_preflight.py`：intent 分类 + 冲突矩阵纯函数 + unit | Code **Done** | → | ↑ | ↑ |
| **AE2** | `android_run` / MCP / CLI：`CONTEXT_MISMATCH` + repair；`force_stage` | Code **Done** | ↑ | ↑↑ | → |
| **AE3** | P-sheet + P-searchbox e2e unit | Code **Done** | ↑ | ↑↑ | ↑ |
| **AE4** | P-enter + wrong_store + absent ResumeSpec | Code **Done** | ↑ | ↑ | ↑ |
| **AE5** | tips / rule / playbook；`MCP_REV=phase-ae-preflight` | Docs **Done** | → | ↑ | ↑ |
| **AE6** | acceptance KPI 表 | Docs **Done** | — | — | — |
| **AE7** | Live（另窗） | acceptance **Done*** | 验①✓ | 验②✗（墙未回 Y） | 验③✓ |

**Order:** AE0–AE7 **Done*** → **Phase AF**（闸保留；瘦路径用 API 强制）。

### 文件落点（预期）

| 路径 | 变更 |
|------|------|
| `src/mano_android_use/stage_preflight.py` | **新建**：classify + preflight + repair builders |
| `src/mano_android_use/run_loop.py` | 入口调用；新终端态；continue_hint 识别 mismatch |
| `src/mano_android_use/mcp_server.py` / `cli.py` | `force_stage`；文档字符串 |
| `src/mano_android_use/success_check.py` | 复用谓词，尽量不复制 |
| `src/mano_android_use/tips.py` + rule + playbook | Host 纪律 |
| `tests/test_stage_preflight.py` | 矩阵单测 + mismatch 返回形 |
| `docs/plan-next.md` / `acceptance.md` | 本合同 + KPI |
| `examples/mcp.cursor.json` | `MCP_REV=phase-ae-preflight` |

### 预期墙钟（幸福，对标 Y）

| 段 | Y5 | AE 目标 |
|----|-----|---------|
| 枪数 | ~4 | ≤5（含 A1） |
| mau Σ | ~98s | ≲120s（+入口 observe） |
| Host gap 合计 | 较小 | ≪60s + **0×错 stage 空转** |
| 墙合计 | ~219s | **≲210–230s 稳定带**（先平 Y，再冲 100s） |

### Risks

| 风险 | 缓解 |
|------|------|
| digest 漏「份量」→ 误放行 open_spec | 与 AD 相同谓词；误放行仍靠 AD3 假 GOAL；不靠 preflight 100% |
| digest 假「份量」→ 误拒 | `force_stage`；trace bypass 计数 KPI |
| P-enter 误伤「就是要换一家」 | intent=enter_store 且 goal 含「另一家/换店/离开」→ **放行** |
| 变成暗 FSM | intent=`other` 默认放行；新针必须 AE 子相 + 三目标评估 |
| Host 忽略 mismatch 原样重发 | tips/rule 硬句；二次同 code mismatch → `dont` 升级 + suggestion 加粗 |

### 非目标（本 Phase）

- 自动 `verify_cart` / 自动切槽  
- mau 内写死「金烘*」  
- 消灭 Host 思考 gap（只消灭错 stage 跑枪）  
- 替换 AD sheet/list-first 配方（AE **加强执行**，不改 C 语义）

## Phase AD — Sheet-aware 2nd SKU + Host gap / stage cap

**Why (AC5×5 + #4/#5 人眼）：** A1/`store_header_sku_gate` 已杀掉店头 SKU explore。墙钟仍 **5.7–15.7min**（最佳~342s）。mau 幸福核 ~135–180s；**墙−mau ≈ Host gap**。第2杯是主抖动：

| 实测 | 现象 | 正确 stage |
|------|------|------------|
| **#4** | 金烘拿铁「搜→加→STUCK→再搜」循环 | 关层/确认加购闭环；禁止同目标第三枪 |
| **#5** | 美式弹层未关，列表**已有**金烘拿铁；Host 仍改搜 | **dismiss 弹层 → 列表点拿铁选规格 → 加入购物车** |

**不回撤** AC 开搜 / AB 强到店 / explore×budget；**不做** 美团 FSM / 加长单槽 / 回店头 SKU explore / **把 type-replace 当第2杯默认**。

### Success metrics（三目标）

| # | 目标 | 衡量 | 基线 (AC5) | 本 Phase 期望 | 评估 |
|---|------|------|------------|---------------|------|
| 1 | 完成任务 | 双杯 `verify_cart` + 停支付前 | 2/5 稳完成；#4/#5 第2杯失败/空转 | ≥4/5 完成；列表已曝光时 **0×改搜空转** | **持平→略升**（修失败模，不牺牲已完成路径） |
| 2 | 墙钟 | A→verify | 最佳 342s / 中位~9min / 最差~16min | 先稳 **≲220s**（平 Y）；冲 **≤100s**；幸福 **≤5×android_run** | **主升** |
| 3 | 泛化 | 不绑死 SKU 字面 | 开搜通用；C 仍「改搜」教条 | C：**sheet/list-first**；type-replace **仅 ABSENT**；错店早停通用 | **升** |

**取舍：** ② 主验收；① 禁止弹层下「见到 SKU₂」假 GOAL；③ slots/tips 写通用「关层→列表选规格」，**禁止**瑞幸品名进 mau 核心。

### Locked design

**幸福路径：** `A → A1 → B(第1杯至已添加1件) → C(关层?→列表选规格→已添加2件) → verify_cart`

- 若 B 结果**已含**第2杯：C **禁止** type-replace / reopen_search。
- 仅画面/`find` 确认 ABSENT 才允许 **一枪** type-replace，再 add。
- GOAL 后立即下一枪；STUCK 后 ≤1×find 或换 hints；**L0=0** 主环。
- 同一 `done_when` 最多 2 枪；第3枪同目标 = Host 违规。

**mau 最小护栏：**

1. 见 `份量|杯型|已选规格` 且 goal 在追改搜/搜框 → **不**记搜框 GOAL；`dont: type_query_while_sheet` / `reopen_search_enter`。
2. `confirm_add` 后仍 sheet → ResumeSpec 指关层或下一 SKU 行，不是 A1/改搜。
3. Host C 建议 `banned_hint` 上一杯 SKU，防 tree_shortcut 点回（#5）。

### Sub-phases

| ID | Scope | Exit | ① | ② | ③ |
|----|--------|------|---|---|---|
| **AD0** | 本节 + AC5/#4/#5 | Docs **Done** | — | — | — |
| **AD1** | tips/rule/playbook：即时续跑；禁 L0；C=sheet/list-first | Docs **Done** | → | ↑↑ | ↑ |
| **AD2** | slots/plan/recipe：≤5 枪；重写 C | Docs **Done** | ↑ | ↑↑ | ↑ |
| **AD3** | mau sheet 假 GOAL 护栏 + ResumeSpec + unit | Code **Done** | ↑ | ↑ | ↑ |
| **AD4** | 错店 chrome arrive veto + ResumeSpec | Code **Done** | → | ↑ | ↑ |
| **AD5** | acceptance KPI | Docs **Done** | — | — | — |
| **AD6** | Live（另窗） | acceptance | 验 | 验 | 验 |

**Order:** AD0–AD5 **Done** → **停** →（另窗 AD6）。

### 预期墙钟拆解（幸福）

| 段 | AC5 典型 | AD 目标 |
|----|----------|---------|
| A+A1+B | ~40–60s mau | 同 |
| C 第2杯 | 3–8 枪 / 数分钟墙 | **1 枪** list+add（改搜仅 ABSENT） |
| Host gap | 往往 > mau Σ | 总 gap ≪ 60s |
| **墙合计** | 342s–16min | **≲220s 门槛；≤100s 冲刺** |

### Risks

- 误点「去结算」→ forbid 支付文案；dismiss 避开结算。
- 列表无第2杯仍禁改搜 → 伤①；故 ABSENT 才 type-replace。
- 只改 docs 不改 mau → #5 假 GOAL 仍在；**AD3 必做**。
- Host 不守 gap → ② 仍败；live 记 gap KPI。

## Phase M — Anti-redo (closed)

**North star unchanged.** Host owns slots/edges/DONE/hints; mau adds generic gates later.
**Anti-patterns:** giant single goal; success labels in `tree_hints`; lengthen one run instead of staging; mau Meituan state machine; UNSAT price stop (deferred).

| Sub-phase | Status | Notes |
|-----------|--------|-------|
| **M0–M5** | **Done** | See git / acceptance 5.1. Live follow-ups moved to **Phase N**. |

## Phase N — Label index + safe tree_shortcut (closed)

**Why:** Phase 5.1 showed `success_check` false-FAIL when Meituan/DiDi key labels sit below document-order `compact_nodes` budget; DiDi C then `tree_shortcut` on non-clickable「特价拼车」hit bottom `operation_view` → 代叫 → `NEED_HUMAN`.

| Sub-phase | Status | Scope / exit |
|-----------|--------|----------------|
| **N0–N4** | **Done** | Fixtures, `label_index`, wire `success_check`, safe `tree_shortcut`, DiDi C hints. |
| **N5 Live re-accept** | **Partial → O** | DiDi PASS. Dual-drink false GOAL on 1-item → **Phase O1** gates + **O6** re-sign. |

## Phase O — Host Continuity (A short runs + B lost-MCP) (closed*)

**Why:** Cursor `-32001` + Host skipping TaskState merge caused dual-drink false PASS (`154056-51197c`). Docs alone insufficient.

**Two layers (not the same bug):**

| | **A — short `android_run` default** | **B — trace → ResumeSpec** |
|--|--------------------------------------|------------------------------|
| Role | **Prevent** fat MCP wall time | **Recover** when `task_patch` never arrives |
| Happy path | N× short runs + merge `task_patch` each time | Unused |
| After `-32001` | Reduces how often B is needed | Rebuild progress from `trace.jsonl`/`find`, then short resume |

**Shared gate:** dual-drink C/D must require **已添加2件** (not bare `labels_any:已添加`). A/B without this still false-PASS.

**Non-goals:** Session TaskStore auto-seed; auto `on_done(cart_count)` from GOAL; delete `android_run_plan`; mau Meituan SM; UNSAT.

| Sub-phase | Status | Scope / exit |
|-----------|--------|----------------|
| **O0 Contract** | **Done** | This section + playbook「A vs B」+ acceptance Phase O skeleton. |
| **O1 Dual-drink gates** | **Done** | Plan/slots C/D → `已添加2件`; unit: 1-item screen ≠ C/D DONE. |
| **O2 Short-run default** | **Done** | tips / MCP `android_run_plan` docstring / rule: Cursor multi-stage → slots short runs; plan = CLI or short plans. |
| **O3 `slot-next` (optional)** | Pending | CLI/MCP read-only next MCP args from slots+progress (no device). |
| **O4 `resume_from_trace`** | **Done** | CLI+MCP code; scans `trace.jsonl` + `step-*.xml`; never GOAL-count→cart_count. Old name `resume_from_run` remains an alias. |
| **O5 Rule harden B** | **Done** | Rule 2b / playbook Lost-MCP → call `resume_from_trace` first. |
| **O6 Live accept** | **Done*** | Meituan dual short-run → 2件+去结算; A TIME_BUDGET short resume; CLI resume_from_run cart=2. DiDi skipped (N5). Cursor MCP schema may omit new tool until full reconnect. |

**Priority leftover:** O3 optional; MCP reconnect so `resume_from_trace` appears in Cursor tool list.

**Deferred (eval):** mau Session TaskStore — helps lost `task_patch`, amplifies false GOAL if auto-seeded; revisit only with explicit `task_begin` + no auto `on_done`.

## Phase P — Cut spin (wrong-page / soft-gate / dull hints) (closed*)

**Why (O6 retro):** Dual-drink mau ~5.5min of which ~1min effective add+verify; ~4.5min spin from **wrong stage page**, **soft enter gate** (`点菜` tab), **wide `tree_shortcut` hints**, **no pre-`find` before next short run**. Cross-task mechanisms; dual-drink amplifies.

| ID | Scope | Exit |
|----|--------|------|
| **P0–P5** | **Done*** | Soft A gate, SKU-first hints, shortcut→VLM, `slot_peek`, live PASS* 2026-11-26. Follow-ups → **Phase Q**. |

## Phase Q — Wall-clock hygiene (active)

**Why (P5 / 意图分流重测 2026-11-26):** A→D 墙钟 ~**5.6min**，有效 `step_ms`（A+B+C2+D）仅 ~**1.8min**。差额主要来自：

| 桶 | 大约 | 根因 |
|----|------|------|
| STUCK 后 Host **L0 连点** | ~51s + 空隙 | C1 STUCK 后 observe/tap/BACK；每次叠 **ui_dump 137** |
| **ui_dump / ui_refresh_error 137** | in-run 间隔合计 ~99s | 无线 ADB / uiautomator 重试把一步撑胖 |
| **首轮 C hint 不对** | C1 整段 ~34s+ | 店内无「奶茶」仍用配方 hint → STUCK → 再 C2 |

意图分流已单独落地（搜框 focus>submit）；本 Phase **不再做分流**。

### Success metrics（三目标）

| # | 目标 | 衡量 | 非目标 |
|---|------|------|--------|
| 1 | **完成任务** | dual-drink：`已添加2件`+`去结算`、停支付前；SKU 尽量柠檬茶+另一单杯（允许无奶茶时动态换） | 假 PASS（1 件当 2 件） |
| 2 | **降成本** | **墙钟** A→D（及 mau `Σstep_ms`）；对标上次 ~5.6min → 目标 **≲3min** 墙钟 | **不计 token** |
| 3 | **泛化** | 纪律/基建 app-agnostic；第二杯 hint **当场 find**，禁止写死店内 SKU | Meituan SM；slots 死写「林里招牌」 |

### Do / Don't

| | Do | Don't |
|--|----|-------|
| Host | STUCK/`TIME_BUDGET` → **`find` / `slot_peek` → 换 hint → 短 `android_run`** | STUCK 后 L0 连点当主路径 |
| Host | 进 C 前 `find` 可见第二杯（奶茶或另一单杯）再开 **一次** C | 为「跳过 C1」写死 SKU |
| mau | 提高 dump 成功率 / 缩短 137 重试；trace 可观测 | 失败就跳过 tree 校验（伤完成） |
| L0 | 仅 install 对话框 / 单点纠偏（如非 clickable「加入购物车」祖先） | STUCK 后连环 tap/BACK |

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **Q0 Contract** | 本节 + playbook「Wall-clock hygiene」+ acceptance Phase Q；墙钟指标不计 token | **Done** | — |
| **Q1 Host：禁 STUCK→L0** | rule / tips / playbook / recipe 硬纪律 | **Done** | 完成↑/持平；墙钟 −~70s（按上次账）；泛化强 |
| **Q2 mau：ui_dump 137** | Act 前若 observe XML 仍新鲜则 **跳过** 二次 `ui_dump`（`MAU_UI_REFRESH_MAX_AGE_MS`，默认 8s）；trace event `ui_refresh_skipped` / `ui_refresh_error.code`；失败保留旧 XML（不吞成成功） | **Done**（unit）；live 减 137 见 Q4 | 完成↑；墙钟预期大降；泛化强 |
| **Q3 Host：进 C 动态 hint** | recipe/playbook：B 后 `find` → 填 C hints；禁死 SKU | **Done**（docs） | 完成持平/升；少 C1；泛化靠流程 |
| **Q4 Live re-measure** | 同机 dual-drink：禁 L0、新 dump、进 C 前 find；记录墙钟 / dump137 / C 轮数 | **Done***（Q4 + Q4r2；completion+禁 L0 主环 OK；墙钟≲3min 未达） | 完成↑；墙钟↓未达目标；泛化靠流程 |

**Order:** Q0 → Q1 ∥ Q2 → Q3 → Q4（Q1/Q2 可并行；Q3 不依赖 Q2 代码，但 live 建议三项齐）。

**Predicted wall (上次 333s 账，非承诺):**

| 组合 | 预测墙钟 |
|------|----------|
| 仅 Q1 | ~4.4min |
| 仅 Q2（保守） | ~4.1–4.4min |
| Q1+Q2 | ~2.9–3.2min |
| Q1+Q2+Q3（无 C1） | ~2.5–3.0min |

**Non-goals:** 优化 token；加长单次 `android_run`；Session TaskStore；支付自动化；把第二杯 SKU 写进 slots 死数据；关闭 tree-first / unchanged skip。

**Risks:** Q2 若「跳过失败 dump」→ shortcut 误判成功（伤目标1）— 必须修成功率而非吞错。Q3 若 Host 偷懒写死 SKU → 伤目标3 并间接伤目标1。

## Phase R — Orchestration hard gate + wall leftovers (active)

**Why (Q4r2):** Q1 只在 tip；意图分流曾有 STUCK→L0 链 ~86s；Q4r2 完成 OK、墙钟 ~297s 未达 ≲3min。硬闸是**护栏/防回退**，不是墙钟主杠杆。

### Success metrics（同 Phase Q）

| # | 目标 | 衡量 | 本 Phase 预期 |
|---|------|------|----------------|
| 1 | 完成任务 | dual-drink：`已添加2件`+`去结算`，停支付前 | **持平**（保留 1 次 L0 / `force_l0`） |
| 2 | 减少任务时长 | **墙钟**（不计 token）；对标 Q4r2 ~297s → 仍瞄 ≲180s | 闸本身对 Q4r2 **≈0～−30s**；防回退到 +60～90s L0 洞；≲3min 靠 R5/R6 |
| 3 | 泛化 | 闸不绑美团文案；与 Safety/Guard 正交 | **强**（代码闸 > tip） |

### Locked design

- Arm **only on `STUCK`**；**`TIME_BUDGET` does not arm**
- Quota **= 1**；用尽后需 `force_l0=true`
- Gate **Host L0 only** (`VIA_L0_DIRECT`)；never `android_run` internal acts
- Disarm on new `android_run` begin or non-STUCK terminal
- Deny: `ok:false`, `code:L0_BLOCKED_AFTER_STUCK`, `next` → find → short `android_run`

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **R0 Contract** | 本节 + acceptance Phase R + playbook 硬闸一句 | **Done** | — |
| **R1 Session 状态** | `DeviceSession` arm/quota/disarm；`android_run` begin disarm；`android_run_stop` STUCK→arm | **Done** | 3↑ |
| **R2 L0 入口** | tap/swipe/type/press + MCP `force_l0`；`L0_BLOCKED_AFTER_STUCK` | **Done** | 1 持平；2 防回退；3↑ |
| **R3 Host 面** | tips / rule / playbook 教读 code+next | **Done** | 1↑ |
| **R4 Live smoke** | 故意 STUCK 后闸行为；`force_l0`；`via=android_run` 不拦 | **Done**（`134855-1abe61`） | 1/2/3 |
| **R5 进店一次到位** | 软门/残车假 GOAL：A 须「选规格/请输入商品名」；残车不作进店证明 | **Done**（docs） | **2 主杠杆** |
| **R6 压缩编排 gap** | Host 模板化 `continue_hint`；find 仅换页/换杯；Q4r3 墙钟复测 | **Done***（Q4r3 完成、墙钟未达） | **2 主杠杆** |

**Order:** R0 → R1 → R2 → R3 → R4；然后 R5 ∥ R6。禁止加长单次 `android_run`。

**Non-goals:** 优化 token；永远禁止 L0；靠硬闸单独打到 ≲3min；Session TaskStore；支付自动化。

**Risks:** Agent 忽略拒绝码 → 必须带 `next`；MCP reload 清空闸（可接受）；新 `force_l0` schema 须重连 MCP。

## Phase S — In-loop wrong-context early stop (active)

**Why (Q4r3):** C1/C2 在详情页打满 `BUDGET_EXCEEDED`（~113s）；unchanged STUCK 未触发；Phase R 闸不武装 BUDGET。需要 **环内早停交还 Host**。

### Success metrics

| # | 目标 | 本 Phase |
|---|------|----------|
| 1 | 完成 | 持平；早停+resume 优于打满 10 步 |
| 2 | 墙钟 | 主收益：无进展约 3–4 步停 |
| 3 | 泛化 | 进展闸默认；context 标签 Host 填 |

### Locked design

- **S1 进展闸（默认 ON）：** 连续 K=3 次已执行 device act 且 `cart_count` 未升、success 未达成 → BACK 一次 → 再无进展 → **`STUCK` `no_progress`**（武装 Phase R L0 闸）。`MAU_NO_PROGRESS_K=0` 关闭。
- **S2 Context 闸（Host 可选）：** `context_forbid_labels` / `context_expect_any`；连续 2 observe 违规 → 同上 recover → **`STUCK` `wrong_context`**。不复用 `success_check.forbid_labels`。
- 共享每次 run **一次** early BACK recover。

### Sub-phases

| ID | Scope | Exit |
|----|--------|------|
| **S0** | 本节 + acceptance + playbook | Docs |
| **S1** | run_loop 进展闸 + unit | unit |
| **S2** | MCP/CLI context 标签 + unit | unit |
| **S3** | tips/rule/recipe | docs |
| **S4** | Q4r4 live vs Q4r3 | acceptance |

**Order:** S0 → S1 → S2 → S3 → S4。

**Non-goals:** VLM 判错页；美团 FSM；加长 max_steps。

## Phase T — Enter-once + gap compress (enforce) (done)

**Why (S4 MCP ~12min / Q4r3 ~6.7min):** R 硬闸防 STUCK→L0；S 早停砍 BUDGET 空转。墙钟大头仍是 **假进店 / 回搜重进 / Host find·L0 空转 / 回合 gap**。R5/R6 已在 recipe/playbook/rule 落 docs，但 S4 复测未兑现 → 本 Phase **兑现 + 可测加固**，不新开美团 FSM，不回撤 R/S。

### Success metrics（三目标）

| # | 目标 | 衡量 | 本 Phase 预期 |
|---|------|------|----------------|
| 1 | 完成任务 | 双杯 `已添加2件`+`去结算`，停支付前 | **持平～略升**（少假进店分叉） |
| 2 | 减少任务时长 | **墙钟** A→D；对标 S4 MCP ~12min / Q4r3 ~6.7；仍瞄 **≲3min** | **主收益**；未兑现 R5/R6 则本 Phase 失败 |
| 3 | 泛化 | R6 纪律全 App；R5「菜单证据」抽象，needle 在 SlotSpec/recipe | **R6 强；R5 中～强（禁止 mau 内美团状态机）** |

与 R/S：**正交加分**。R/S 保留。S 的 BACK 出店后必须走 R6（店内短跑），禁止默认回搜重进。

### Locked design

**T-R5 进店一次到位（enforce）**

- A DONE = 真实菜单证据：优先稳定「选规格」行；「请输入商品名」**仅当**同屏已有菜单/分类/规格行（禁单独搜框当进店成功）。
- 残车 `去结算` / `cart_count` / 裸「点菜」**不得**跳过 A/A2。
- 可选 mau 软门（泛化）：`success_labels_any` 含店内搜框类 needle 时，要求 `labels_all` 另含 Host 提供的 menu proof（或 recipe 改为 labels_all）——**文案不进 mau 核心**。
- Host：店头无规格 → **只** A2（`外送`/上滑），禁止点评价/商家/店内搜当捷径。

**T-R6 压缩编排 gap（enforce）**

- 每段 `android_run` 返回后：**合并 `task_patch` → 立刻**下一短跑（`omit_package` / `cold_start=false` / **替换** `tree_hints`）。
- `find` **仅**换页或换杯；禁止同 dull-hint 再开一轮。
- B→C：禁把 `banned_hint_labels` 设成「已添加/去结算」（易 GUARD_DENY + `progress_hold`）；SKU 用可见品名。
- C：默认 **不传** `context_expect_any=选规格`（digest 易截断 → 误 `wrong_context`）；需要时用店头稳定词或先 `find`。
- STUCK/`wrong_context`/`no_progress` 后：**find → 店内换 hints 短跑**；**禁止**「回搜索列表再进店」当默认恢复（除非 find 证明已不在店包名/店 chrome）。
- 详情/规格/周边弹层：加购成功或换杯前须回到列表（关层或 BACK **一次**），再开下一槽。

**Non-goals:** 回撤 R/S；加长 `max_steps`；美团硬编码 FSM；优化 token；支付自动化；靠本 Phase 单独承诺 ≲3min 若 Host 仍人工长考。

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **T0 Contract** | 本节 + acceptance Phase T 表 + playbook/tips 补「禁回搜重进 / 禁单独搜框 DONE / B→C ban 清单」 | Docs | — |
| **T1 SlotSpec/recipe** | `meituan-dual-drink`：A `labels_any` 收紧；A2 依赖；C hints 动态；`forbid_when_done` 勿 ban 已添加/去结算 进 progress | Docs + slots JSON | 1↑ 2↑ 3→ |
| **T2 Host footgun 闸（可选代码）** | tips 在 `wrong_context`/`no_progress` 的 `resume.do` 写明 `dont: reopen_search_enter`；可选 warn：progress 含 ban「已添加」且目标为加购 | tips / 小代码 | 1→ 2↑ 3↑ |
| **T3 R5 软门（可选）** | 单测：搜框-only 不得 GOAL；菜单+搜框可 GOAL。实现选最小改动（success_check 或 recipe-only） | unit 或 recipe | 1↑ 2↑ 3↑（抽象） |
| **T4 Live** | MCP N×短跑+slots；`MAU_OBSERVE_BACKEND=u2`；记墙钟 A→D + mau Σ；对照 S4 ~12min / Q4r3 ~6.7 | acceptance | **2 验收** |

**Order:** T0 → T1 → T2；T3 可选并行；T4 最后。禁止先加长单次 `android_run`。

### Acceptance sketch

| Check | Pass |
|-------|------|
| T0–T1 docs/slots | A 不再单独「请输入商品名」DONE；C 无默认 context_expect=选规格 |
| T4 dual-drink | `已添加2件`+`去结算` 停支付前；**墙钟 < S4 MCP 12min**（期望 ≤ Q4r3 6.7，冲 ≲3min）；无「回搜再进店」主路径；l0 非主环 |

### Risks

- Host（Cursor）仍忽略 tips → T4 墙钟不降（记 FAIL*，不归咎 R/S）。
- T3 过严误杀合法 A → 仅 recipe/双针 labels_all，勿全局改 success 语义。
- S BACK 仍可能出店 → T2 `dont` + T4 跑法必须覆盖。

## Phase AC — Open-search handoff (store-header → 顶栏搜索 → SKU)

**Why (Y5→AA5→AB6):** Y5 PASS* ~219s；AA5 FAIL* 假堂食店；AB6 PASS* ~**523s**（mau~182；有效核~41s）。AB 修到店完成，税在 **店头带 SKU hints → embed explore**（surface 常为 unknown）+ Host 间隙；店头顶栏「搜索」已可搜，配方字面「请输入商品名」与 ui 错位。

**不回撤** AB 强到店 / A2-skip / task↔ui / explore×budget；**不做** 美团 FSM / 回弱堂食店 DONE / 加长单槽。

### Success metrics（三目标）

| # | 目标 | 衡量 | 本 Phase |
|---|------|------|----------|
| 1 | 完成任务 | 双杯 verify + 停支付前 | 持平～略升 |
| 2 | 墙钟 | 先平 Y5 ≲220s，冲 **≤100s**（对标 AB6 523） | **主升** |
| 3 | 泛化 | 开搜=顶栏「搜索」/搜框；禁店头 SKU explore | **升** |

### Locked design

- **AC1** 未开搜框时加购 hints **禁止** SKU/`选规格`/`选好了`/`加入购物车`；先 `搜索` 或 success=`请输入商品名`
- **AC2** tips/rule/recipe：店头先点顶栏 **搜索**，再 type SKU
- **AC3** `商家背景墙` 且无「请输入商品名」→ **跳过** SKU embed explore（除非 goal 显式上滑/翻页）
- **AC4/AC5** acceptance + Live

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **AC0** | 本节 + Y5/AA5/AB6 对齐 | Docs | — |
| **AC1** | slots/plan/recipe 开搜槽 | Docs | **2↑ 3↑** |
| **AC2** | tips + rule + playbook | Docs | **2↑** |
| **AC3** | store-header skip SKU embed + unit | Code | **2↑** |
| **AC4** | acceptance KPI | Docs | — |
| **AC5** | Live 瑞幸双杯 ×5 | acceptance FAIL* | **1↑ 2✗** → AD |

**Order:** AC0 → AC1 ∥ AC2 → AC3 → AC4 → AC5。

**AC5 结论：** 开搜交接 **有效**；墙钟 **未达标**（最佳 342s / 中位~9min）。详见 acceptance AC5 表 → **Phase AD**。

## Phase AB — Strong arrive + task↔ui (Y backbone) — Done*

**Why (AA5):** 假堂食店 → explore → `-32001`。强到店 + task↔ui + explore budget。

**AB6 PASS*:** 双杯 verify；墙钟~**523s**；`android_run`×7；店头 SKU explore 税 → **Phase AC**。

## Phase AA — Arrive-store → search-add (skip menu-expose) — Done*

**Why (Z5 reload ~10:47):** 砍到店先露菜单；到店即 B；A2 默认 skip。

**AA5 FAIL*:** 「堂食店」假到店 → explore → `-32001` → **Phase AB**。

Locked: AA A2-skip / ResumeSpec→搜框 / 到店即 B 保留；arrive 证据升级见 **AB1**。

## Phase Z — Wall ≤100s (kill recovery tax) — Done*

**Why (Y5 23:11):** 完成 OK，期刊墙钟 ~**219s** / mau Σ≈**98s**。有效核 B+C≈40s；税在 **A 偏松 GOAL → B 后掉店头 → A′外送 STUCK + find/L0** 与 Host gap。

**Z5：** CLI captcha FAIL*；MCP reload PASS* 但墙钟~475s（A2 税）→ **Phase AA**。

**不回撤** W/X/Y；**不做** 美团 FSM / SKU 写死 mau / 加长单槽 / fat MCP plan。

### Success metrics（三目标）

| # | 目标 | 衡量 | 本 Phase |
|---|------|------|----------|
| 1 | 完成任务 | 双杯 verify + 停支付前 | 持平 |
| 2 | 墙钟 | A→D **≤100s**（对标 Y5 ~219s） | **主升/验收** |
| 3 | 泛化 | list soft-gate + post-add ResumeSpec 通用；SKU 仍 Host | 持平 |

### Locked design

- **Z1** enter soft-gate：`选规格` + list chrome（综合排序/起送…）且无店内证明 → veto GOAL
- **Z2** `GOAL_REACHED` + cart≥1 + 店头 → ResumeSpec 指 type-in-run/`请输入商品名`；`dont: tap_外送_after_add`
- **Z3** 最短 **A→B→C→verify**；A2 条件化（AA 改为默认 skip）
- **Z4** Live KPI：墙钟≤100s / mau Σ≤70s / run≤3 / L0=0

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **Z0–Z5** | 见上 / acceptance | Done* | — |

## Phase Y — Enter-once + type-in-run (wall ≲3min) — Done*

**Why (X5 17:27):** 完成 OK，墙钟 ~**5.2min**；mau Σ≈**2.1min**。X 已消空 explore；差额在 **A 店头 BUDGET + A2/Host L0 滑菜单 + B type 换行 ERROR + C L0 改搜**。

**Y5 (2026-11-30 23:11):** 双杯+verify PASS*；墙钟~**3.3min**（期刊~219s）；mau Σ≈98s；含 A′外送 STUCK + L0 — 未达 ≲3min → **Phase Z**。

**不回撤** W/X；**不做** 美团 FSM / SKU 写死 mau / 加长单槽。

### Success metrics（三目标）

| # | 目标 | 衡量 | 本 Phase |
|---|------|------|----------|
| 1 | 完成任务 | 双杯 verify + 停支付前 | 持平 |
| 2 | 墙钟 | A→D **≲3min**（对标 ~5.2） | **主升/验收** |
| 3 | 泛化 | 进店 ResumeSpec + type 消毒通用；SKU 仍 Host | 持平～略升 |

### Locked design

- **Y1** 店头（有外送/无选规格）STUCK/BUDGET → ResumeSpec 一支 `android_run` 点外送；`dont: l0_swipe_menu`
- **Y2** `type`/`type_text` 剥离 `\n`/C0 控制符；tips：改搜必须 type-in-run，禁 L0 改搜主环
- **Y3** slots/recipe 硬 4 枪；C goal 内含改搜+加购
- **Y4** Live KPI：墙钟 / mau Σ / `android_run` 次数 / Host L0 次数

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **Y0** | 本节 + acceptance + playbook/tips/rule | Docs | — |
| **Y1** | 店头 ResumeSpec + dont l0_swipe_menu | Code | **2↑** |
| **Y2** | type 消毒 + unit + tips | Code | **2↑ 1↑** |
| **Y3** | dual-drink 4 枪（C 含改搜） | Docs | **2↑** |
| **Y4** | acceptance KPI 表 | Docs | — |
| **Y5** | Live 瑞幸双杯 | acceptance | **1+2** |

**Order:** Y0 → Y1 ∥ Y2 → Y3 → Y4 → Y5。

## Phase X — Surface-gated explore (cut empty explore; keep generalization)

**Why (2026-11-30 16:49 双杯 W5):** 完成 OK，墙钟 ~**10min**；三次菜单/店名 embed explore ABSENT ≈**107s**。有效核：店内搜冰美式 ~18s + 全冰经典拿铁 ~14s。W 有 `surface_guess`/`dirty`，但 embed 仍在 `menu`/`cart` 开火。

**不回撤** W；**不做** 美团 FSM / 写死瑞幸·全冰经典 / 加长单槽。

### Success metrics（三目标）

| # | 目标 | 衡量 | 本 Phase |
|---|------|------|----------|
| 1 | 完成任务 | 双杯 verify + 停支付前 | 持平～略升 |
| 2 | 墙钟 | A→D **≲3min**（对标 ~10min） | **主升** |
| 3 | 泛化 | 按 surface/hint 形态门禁，零品类常量进 mau 核心 | **升** |

### Locked design

- **X1** Embed 仅当 `surface_guess ∈ {list, unknown}` **或** goal 含探表意图（上滑/翻页/下滑/browse/explore）。`menu`/`cart`/`home` → 跳过 embed。
- **X2** 含「店」、过长门店/地址专名 → 不进 `explore_targets_from_hints`（Host 显式 MCP explore 不受限）。
- **X3** `absent_after_explore` + dirty + surface∈{menu,cart} → ResumeSpec 指向店内搜短跑；`dont: explore_again_same_surface`。
- **X4** Host 4 枪模板（docs）：进店 → 店内搜杯1 → 店内搜杯2 → verify。

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **X0** | 本节 + acceptance + playbook/tips/rule | Docs | — |
| **X1** | embed surface 门禁 + unit | Code | **2↑ 3↑** |
| **X2** | 店名/地址过滤 + unit | Code | **2↑ 3↑** |
| **X3** | ABSENT+dirty ResumeSpec | Code | 1↑ 2↑ |
| **X4** | recipe/slots 4 枪最短路径 | Docs | 2↑ |
| **X5** | Live 瑞幸双杯 | acceptance | **1+2** |

**Order:** X0 → X1 ∥ X2 → X3 → X4 → X5。

## Phase W — Context Roles (working memory has pipes; roles were unset)

**Why (2026-11-30 瑞幸 V5):** Phase I/J/O 已有显式、可合并、可 checkpoint 的工作记忆编排（`task_patch` / `progress_json` / `trace.jsonl`），但 **没把「记什么」与角色说死**。V5：`155309` A2 已 `GOAL「选规格」` → Host `explore_list(冰美式)`（默认 BACK）→ UI「综合排序」出店，Host 叙事仍当店内。管道有了，**ui / task / stage 未分权**。

**不回撤** R/S/T/U/V；**不做** 美团 FSM / 第五执行 Agent / Session 全自动 TaskStore（仍 O deferred）。

### Roles

| 层 | 上下文角色 |
|----|------------|
| **Host** | **`task` 唯一权威**；切槽前读 `ui.evidence`；空 `progress_json` 冷开 = 违规 |
| **mau** | 发 `task_patch.context`；改 UI 的工具必须刷新 `ui` + `dirty` |
| **Grounder** | 只读当步 `ui` + `stage`；不写 task |
| **L0** | 无语义记忆；执行后 mau observe 更新 `ui` |
| **Context 合同** | 三桶横切（非第五 Agent） |

### 三桶

| 桶 | 内容 | TTL | 谁写 |
|----|------|-----|------|
| **`ui`** | package / digest / evidence / `surface_guess` / `dirty` | observe/explore/BACK 后重采 | mau |
| **`task`** | slots / world / policy | 跨短跑；仅 `progress_json` 续 | Host 权威 |
| **`stage`** | goal / tree_hints / success_check | 单枪；下槽 replace | Host 命题 |

硬规则：改 UI → 更新 `ui`；宣称完成 → 只改 `task` 且先对 evidence；店内找 SKU **优先店内搜 `android_run`**，`explore_list` 仅断言 ABSENT 前；进店后默认 `dismiss_ime=false`。

### Success metrics（三目标）

| # | 目标 | 衡量 | 本 Phase |
|---|------|------|----------|
| 1 | 完成任务 | 双杯 verify + 去结算停支付；explore 出店假 ABSENT=0 | **主升** |
| 2 | 减少时长 | 墙钟 A→D；&lt; U5 B ~20min；≤ T4 ~8.8min，冲 ≲6min | **主升** |
| 3 | 泛化 | 三桶合同不绑瑞幸；店内搜 vs explore 规则可搬 | **强** |

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **W0** | 本节 + acceptance + playbook/tips/rule | Docs | — |
| **W1** | `task_patch.context={ui,task,stage}` + merge unit | Code | 3↑ |
| **W2** | explore 默认 `dismiss_ime=false`；返回 `ui`/`dirty`/`surface_guess` | Code | **1+2** |
| **W3** | 品牌/店名不进 embed `explore_targets_from_hints` | Code | 2↑ |
| **W4** | 空 progress 冷开 tip；店内找货≠explore 主路径 | Docs | 1↑ 2↑ |
| **W5** | Live 瑞幸双杯 | acceptance | **1+2** |

**Order:** W0 → W1 ∥ W2 → W3 → W4 → W5。  
**禁止：** 第五 Agent；ABSENT 后自动改买 forbid；加长单次 run 代切槽。

### 瑞幸反事实（V5 日志）

| 节点 | 无 W | 有 W |
|------|------|------|
| A embed「瑞幸」 | 首页刷品牌 | W3 店名不 explore |
| A2 GOAL 选规格 | 已进菜单 | `ui.surface≈menu`；立刻下一枪 |
| Host explore+BACK | 出店综合排序 | W2 不 BACK；`ui.dirty` → 改店内搜 |
| 找冰美式 | 错探取消 | 对齐 U5 `140653` 店内搜 |

### Acceptance sketch

| Check | Pass |
|-------|------|
| W0–W4 | 三桶文档；explore 默认不 BACK；品牌不 embed；unit 绿 |
| W5 | 双杯+去结算；explore 出店=0（或 dirty 后店内恢复）；墙钟 ≤ T4 |

## Phase V — Explore + Verify + Embed (done*)

**Why (U5 B):** 首屏未下滑就换目标；Host 允许生椰 fallback；宽「拿铁」验车假完成。U 软门不够 → **API 硬化**。

### Success metrics（三目标）

| # | 目标 | 本 Phase |
|---|------|----------|
| 1 | 完成任务 | ABSENT/MISMATCH 硬码挡住盲换与近义假完成 |
| 2 | 墙钟 | 少纠偏长尾；探表 K 有界；**不**默认长环 CUA |
| 3 | 泛化 | targets/forbid/sku 参数化 |

### API

- `explore_list(targets[], forbid?, max_swipes)` → `FOUND` \| `ABSENT_AFTER_EXPLORE`
- `verify_cart(sku_keys[], forbid?, min_count?)` → `VERIFIED` \| `MISMATCH`
- `android_run`：SKU-like `tree_hints` 首屏未命中时内嵌 explore（`dismiss_ime=false`）；ABSENT → STUCK + ResumeSpec

### Sub-phases

| ID | Scope | Exit |
|----|--------|------|
| **V0** Contract docs/tips/rule | Docs |
| **V1** explore_list MCP/CLI + unit | Code |
| **V2** verify_cart MCP/CLI + unit | Code |
| **V3** run_loop embed | Code |
| **V4** recipe/slots 示例 | Docs |
| **V5** Live 可选 | acceptance |

**禁止：** 美团 FSM；ABSENT 后自动改买 forbid；默认加长单槽。

## Phase U — World-state loop (Computer-Use feel without thinning mau) (done*)

**Why (2026-11-30 粿条 live + vs CU):** ChatGPT/Claude Computer Use 手感来自**同上下文看屏闭环**。mau 不及预期主因不是缺 tap，而是：

| 桶 | 粿条日志（`110405`→`111917`，墙钟≈**16.7min**） |
|----|--------------------------------------------------|
| **假 GOAL** | `110629`：`success_labels_any=已添加/去结算` + **残车** → GOAL，车内实为「加量牛肉」非粿条 |
| **Host 盲切槽** | 未强制看 `evidence_refs` 截图就开清空/加购空转（`110930`–`111414`） |
| **世界态错** | 「未点必选品」被当成加「加量牛肉」；终局车内粿条+牛肉 **到手约¥31**，且再卡必选 |
| **曾接近达标** | `111541`：仅「汕头鱼饺墨鱼丸粿条」第1件 **¥23** +「未点必选品」——正确下一刀是 **餐具/无需餐具**，不是加肉 |

**不回退 R/S/T；不把 mau 收成纯 L0。** 对齐的是回路：世界态验收 + 阶段界证据回 Host + 切槽纪律。

### Roles (unchanged)

| 层 | 本 Phase |
|----|----------|
| **Host** | 写 SKU/价针；切槽前看截图；禁残车当加购 DONE |
| **mau** | 按 Host 针做世界态 `success_check`；`task_patch` 带齐证据；冷启后 package 不符早停 |
| **Grounder** | 仍只提议本帧动作 |
| **L0** | 仍唯一执行 |

### Success metrics（三目标）

| # | 目标 | 衡量 | 本 Phase 预期 |
|---|------|------|----------------|
| 1 | **完成任务** | 粿条：车内主品为粿条、**到手菜价≤25**（默认不含配送；打包是否计入由 recipe 声明）、停支付前「去结算」；无错误配菜当主品 | **主升**（消假 GOAL / 错必选） |
| 2 | **减少任务时长** | 墙钟；对标粿条 16.7min → 目标 **≲6min**（理想最短路径 4–6 短跑）；双杯回归不差于 T4 | **主升**（少清空空转与假切槽） |
| 3 | **泛化** | 世界态针在 SlotSpec/recipe（`sku`/`price_ceil`/forbid 配菜类）；mau 不写死「餐具/加量牛肉」 | **强**（抽象针 + Host 纪律） |

### Locked design

**U1 成功看世界态（非裸标签）**

- 加购/验车阶段：禁止单独 `labels_any=已添加|去结算` 作为 DONE。
- Host 应提供：目标 `sku` 子串（如「粿条」+具体品名）∈ 车层或 `world.sku_keys`；可选 `price_ceil`（读「到手约」/车行优惠后价——实现选最小可行解析，失败则 `NEED_HUMAN`/`STUCK`+证据，不假 GOAL）。
- `forbid`：明确非目标主品（Host 填；美团示例「加量牛肉」放 recipe 非 mau 核心）。

**U2 阶段界截图回 Host**

- 每次 `android_run` 终止（含 GOAL/STUCK/BUDGET）：`task_patch.evidence_refs.screenshot` **必须可打开**；tips/`continue_hint` 一句：**切槽前看图**。
- 可选 MCP：`observe(detail=screenshot)` 在 Host 续跑默认路径写进 playbook（不强制每步回传，避免税爆炸）。

**U3 少假短跑**

- 残车 `cart_seen` + 目标 `sku` 未命中 → **不得** GOAL 加购槽（软门或 recipe `labels_all`）。
- cold_start/`launch` 后首帧 `package` ∉ 目标 App（如 `com.android.mms`）→ 早停 STUCK/`NEED_HUMAN` + resume 提示 BACK，禁止当进店 BUDGET 烧满。
- Host：`completed_slots` 仅在世界态针满足后 OR-merge。

**U4 取舍（文档冻结）**

- 默认仍短 MCP；不靠加长 `max_steps` 对齐 CU。
- 若 Host 要 CU 粘性：允许单槽 `max_steps` 上调或「加购+必选」合并为一短跑——**写 playbook 可选**，不作本 Phase 默认。

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **U0 Contract** | 本节 + acceptance Phase U 表 + playbook「世界态 DONE / 切槽看图」 | Docs | — |
| **U1 Recipe/slots 粿条** | `meituan` 粿条≤25 示例：A 选规格；B sku+价；C 必选=餐具类 hints；forbid 加量牛肉；禁裸已添加 | slots/plan/recipe | 1↑ 2↑ 3→ |
| **U2 假 GOAL 软门** | unit：残车已添加但无目标 sku → 加购槽失败；可选 price 解析 fixture | unit | 1↑ 2↑ 3↑ |
| **U3 冷启 package 闸** | 非目标 package 早停 + tip | 小代码 + unit | 1↑ 2↑ 3↑ |
| **U4 Host tips/rule** | 切槽前看 screenshot；必选品先 find 餐具/无需餐具；禁残车当 B | docs/rule | 1↑ 2↑ 3↑ |
| **U5 Live** | 同机「25元以内粿条」+ 双杯冒烟；记墙钟/假 GOAL 次数/终局车内容 | acceptance | **1+2 验收** |

**Order:** U0 → U1 ∥ U4 → U2 → U3 → U5。禁止美团 FSM；禁止回撤 R/S/T。

### 粿条反事实（日志推演）

| 若已有 U | 原失败 | 期望 |
|----------|--------|------|
| U2 残车≠加购 GOAL | `110629` 假成功 | 仍 STUCK/未完成 → Host 先清空再 B |
| U3 mms 早停 | `110405` 烧满短信页 | 秒级 BACK 回美团 |
| U1 sku+价 + U4 必选=餐具 | `111541` 后加牛肉 → ¥31 | `111541` 后只加「无需餐具」→「去结算」、到手约≤25 |
| 最短路径 | 16.7min / 13 轮 | **清空→¥23 粿条→无需餐具→停**（约 4–6 短跑） |

### Acceptance sketch

| Check | Pass |
|-------|------|
| U1–U4 docs/unit | 裸已添加不能过加购槽；非目标 package 早停；tips 含切槽看图 |
| U5 粿条 live | 终局车内粿条主品、到手菜价≤25、可「去结算」、停支付；**无**加量牛肉当必选；墙钟 **≲6min**（冲 ≲4） |
| 双杯回归 | 不差于 T4 PASS* 门禁（2件+去结算停支付） |

### Risks

- 到手价解析不稳 → 价针失败时宁可 STUCK+截图，不假 GOAL（保①伤一点②）。
- Host 仍不看图 → U5 FAIL*，记 Host 纪律非 U2 无效。
- 价含配送歧义 → recipe 默认「菜价/到手约商品合计」，配送单列声明。

## Env flags

| Flag | Effect |
|------|--------|
| `MAU_ALLOW_PROPOSE_EXECUTE=1` | Allow deprecated `propose_action(execute=true)` / `mau propose --execute` |
| `MAU_OBSERVE_BACKEND=adb\|u2` | Observe path (`u2` needs `uv sync --extra u2`; fallback to ADB on failure) |
| `MAU_STUCK_SAME_SUMMARY` | Override unchanged-screen threshold when CLI/MCP leave default |
| `MAU_UI_REFRESH_MAX_AGE_MS` | Phase Q2: skip act-path `ui_dump` when `last_xml` younger than this (default `8000`; `0` = always dump) |
| `MAU_NO_PROGRESS_K` | Phase S1: consecutive no-progress executes before recover/STUCK (default `3`; `0` = off) |

## Trace / KPI

- Each `android_run` step is a `step` run in `traces/<thread_id>/<trace_id>/trace.jsonl`; `mau trace` derives `observe_ms` / `grounder_ms` / `act_ms` / tokens from its children.
- Bypass: `propose_action` and direct `tap` are their own traces; `mau trace` shows them as `propose_step` / `l0_step` rows. `android_run` internal taps stay under the `step`.
- CLI: `mau trace [trace_id]` prints the step table, KPI block, and run tree; `--json` for the raw doc; `--thread` for a whole task.
- Anti-redo KPIs: `mau kpi [trace_id]` → `guard_noop`, `redo_same_act_class`, `l0_as_main_loop_share_pct`, …; also `cost_report.kpis`.
- MCP: `wall_budget_ms≈90s`, default `max_steps=10` → `TIME_BUDGET` + `task_patch` / `continue_hint` instead of Host `-32001`.
- Unchanged screen skips VLM (`vlm_skipped` / `unchanged_recover`); tree-first uses `via=tree_shortcut`.
- Follow-up: if DashScope/`GuiVLM` ever stops updating client token counters, gui-plus per-step tokens may stay `0` (fields still present).

## Still optional / deferred

| Item | Notes |
|------|-------|
| ADB same-path对照（机场 plan） | Optional latency check only |
| Host verified short rules (P2) | Manual promotion of `when` → hints; do not auto-write |
| `dest_set` / `loading` progress bits | Add when false BACK / false GOAL needs them |
| L0 → memory hints | Low ROI vs default `android_run` path |
| Pack / WeChat / cloud / iOS / MCP profile split | Not planned; local `trace.jsonl` is the KPI path |
| LangSmith export | Suspended 2026-12-29 |
| 业务约束失败专用回传（价带/库存等 → `NEED_HUMAN`/`UNSAT` + evidence） | **记待办，暂不做**（2026-11-24 柠檬茶复盘）。先靠 Host 分 stage + 短预算；勿用加长单次 run 替代编排 |
| MCP 可选暴露 `wall_budget_ms` | 认同可做；默认仍短预算；Host 按 stage 调 `max_steps`，禁止加长一次 run 扛全单 |
| Session TaskStore（自动 merge/种子） | Phase O 非目标；见 O 节 Deferred |

## Lemon-tea retro consensus (2026-11-24)

- **full-every-step**：为消灭 tree→full 双税、保住 VLM 正确性；美团类慢病在 **步数与 Host 编排**，不在「少了一张树」。
- **预算**：默认短；Host 按 stage 设 `max_steps`；可选暴露 `wall_budget_ms`；禁止用加长一次 run 替代分 stage。
