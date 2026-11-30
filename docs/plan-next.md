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
| F Local step trace (timing + tokens) | Done — `android_run_step` journal + `trace.json` + `mau trace` |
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
| **S In-loop wrong-context early stop** | **Landed (S0–S4)** — unit PASS；CLI+MCP live 双杯完成；MCP 复测打到 `no_progress`/`wrong_context`；墙钟仍差目标 |
| **T Enter-once + gap compress (enforce)** | **Done*** — T0–T4；MCP dual-drink PASS* 墙钟~8.8min（&lt;S4 12；未达 ≲3）；见 acceptance |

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

| | **A — short `android_run` default** | **B — journal → ResumeSpec** |
|--|--------------------------------------|------------------------------|
| Role | **Prevent** fat MCP wall time | **Recover** when `task_patch` never arrives |
| Happy path | N× short runs + merge `task_patch` each time | Unused |
| After `-32001` | Reduces how often B is needed | Rebuild progress from journal/`find`, then short resume |

**Shared gate:** dual-drink C/D must require **已添加2件** (not bare `labels_any:已添加`). A/B without this still false-PASS.

**Non-goals:** Session TaskStore auto-seed; auto `on_done(cart_count)` from GOAL; delete `android_run_plan`; mau Meituan SM; UNSAT.

| Sub-phase | Status | Scope / exit |
|-----------|--------|----------------|
| **O0 Contract** | **Done** | This section + playbook「A vs B」+ acceptance Phase O skeleton. |
| **O1 Dual-drink gates** | **Done** | Plan/slots C/D → `已添加2件`; unit: 1-item screen ≠ C/D DONE. |
| **O2 Short-run default** | **Done** | tips / MCP `android_run_plan` docstring / rule: Cursor multi-stage → slots short runs; plan = CLI or short plans. |
| **O3 `slot-next` (optional)** | Pending | CLI/MCP read-only next MCP args from slots+progress (no device). |
| **O4 `resume_from_run`** | **Done** | CLI+MCP code; scans journal + `step-*.xml`; never GOAL-count→cart_count. |
| **O5 Rule harden B** | **Done** | Rule 2b / playbook Lost-MCP → call `resume_from_run` first. |
| **O6 Live accept** | **Done*** | Meituan dual short-run → 2件+去结算; A TIME_BUDGET short resume; CLI resume_from_run cart=2. DiDi skipped (N5). Cursor MCP schema may omit new tool until full reconnect. |

**Priority leftover:** O3 optional; MCP reconnect so `resume_from_run` appears in Cursor tool list.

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
| mau | 提高 dump 成功率 / 缩短 137 重试；journal 可观测 | 失败就跳过 tree 校验（伤完成） |
| L0 | 仅 install 对话框 / 单点纠偏（如非 clickable「加入购物车」祖先） | STUCK 后连环 tap/BACK |

### Sub-phases

| ID | Scope | Exit | 对三目标 |
|----|--------|------|----------|
| **Q0 Contract** | 本节 + playbook「Wall-clock hygiene」+ acceptance Phase Q；墙钟指标不计 token | **Done** | — |
| **Q1 Host：禁 STUCK→L0** | rule / tips / playbook / recipe 硬纪律 | **Done** | 完成↑/持平；墙钟 −~70s（按上次账）；泛化强 |
| **Q2 mau：ui_dump 137** | Act 前若 observe XML 仍新鲜则 **跳过** 二次 `ui_dump`（`MAU_UI_REFRESH_MAX_AGE_MS`，默认 8s）；journal `ui_refresh_skipped` / `ui_refresh_error.code`；失败保留旧 XML（不吞成成功） | **Done**（unit）；live 减 137 见 Q4 | 完成↑；墙钟预期大降；泛化强 |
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

## Phase T — Enter-once + gap compress (enforce) (next)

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

## Env flags

| Flag | Effect |
|------|--------|
| `MAU_ALLOW_PROPOSE_EXECUTE=1` | Allow deprecated `propose_action(execute=true)` / `mau propose --execute` |
| `MAU_OBSERVE_BACKEND=adb\|u2` | Observe path (`u2` needs `uv sync --extra u2`; fallback to ADB on failure) |
| `MAU_STUCK_SAME_SUMMARY` | Override unchanged-screen threshold when CLI/MCP leave default |
| `MAU_UI_REFRESH_MAX_AGE_MS` | Phase Q2: skip act-path `ui_dump` when `last_xml` younger than this (default `8000`; `0` = always dump) |
| `MAU_NO_PROGRESS_K` | Phase S1: consecutive no-progress executes before recover/STUCK (default `3`; `0` = off) |

## Trace / KPI

- Each `android_run` step logs `event=android_run_step` with `observe_ms` / `grounder_ms` / `act_ms` / token fields.
- Bypass: `propose_step` / `l0_step` (only when `via` is propose / l0_direct — not for `via=android_run`).
- On stop, rebuilds `runs/<id>/trace.json` from journal (works across `run-plan` stages + later L0/propose).
- Totals include `by_via`; CLI: `mau trace [runs/<id>]` (table with `via` + KPI block) or `--json`.
- Anti-redo KPIs: `mau kpi [runs/<id>]` → `guard_noop`, `redo_same_act_class`, `l0_as_main_loop_share_pct`, …; also `cost_report.kpis`.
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
| Pack / WeChat / cloud / iOS / MCP profile split / LangSmith | Not planned; local journal is the KPI path |
| 业务约束失败专用回传（价带/库存等 → `NEED_HUMAN`/`UNSAT` + evidence） | **记待办，暂不做**（2026-11-24 柠檬茶复盘）。先靠 Host 分 stage + 短预算；勿用加长单次 run 替代编排 |
| MCP 可选暴露 `wall_budget_ms` | 认同可做；默认仍短预算；Host 按 stage 调 `max_steps`，禁止加长一次 run 扛全单 |
| Session TaskStore（自动 merge/种子） | Phase O 非目标；见 O 节 Deferred |

## Lemon-tea retro consensus (2026-11-24)

- **full-every-step**：为消灭 tree→full 双税、保住 VLM 正确性；美团类慢病在 **步数与 Host 编排**，不在「少了一张树」。
- **预算**：默认短；Host 按 stage 设 `max_steps`；可选暴露 `wall_budget_ms`；禁止用加长一次 run 替代分 stage。
