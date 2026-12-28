# Phase acceptance checklist (mano-android-use)

## Roles

- **Cursor Agent (coding):** implement, unit tests, configs, troubleshooting.
- **Human:** API keys, start MuMu/USB device, approve MCP in hosts, **sign Phase 5**.

## Phase 0 — Repo & device

- [ ] Independent env works: `uv sync --extra dev` (do **not** reuse `mano/` venv)
- [ ] MuMu on Android desktop, then `eval "$(bash scripts/mumu-adb.sh)"` (no hardcoded port / no serial in `.env`)
- [ ] `.env` has Grounder keys only (from `.env.example`)

**Human:** start MuMu, create `.env` with keys  
**Cursor:** scaffold + install help

## Phase 1 — L0

```bash
cd /Users/wangjinxiang/Desktop/Projects/mano-android-use
eval "$(bash scripts/mumu-adb.sh)"
uv run mau doctor
uv run mau ready
uv run mau observe
```

- [ ] doctor ok
- [ ] observe prints `tree_compact` + `summary`, `screenshot_for_host: false`
- [ ] `runs/<id>/journal.jsonl` created

## Phase 2 — Safety

```bash
uv run pytest -q tests/test_safety.py
```

- [ ] unit tests green
- [ ] (optional) live block evidence on a checkout-looking screen

## Phase 3 — Grounder

```bash
eval "$(bash scripts/mumu-adb.sh)"
export MAU_GROUNDER_MODEL=gui-plus-2026-02-26
export MAU_GROUNDER_API_KEY=...
uv run mau observe
uv run mau propose "点击搜索框"

export MAU_GROUNDER_MODEL=glm-4.6v-flash
export MAU_GROUNDER_BASE_URL=https://open.bigmodel.cn/api/paas/v4
export MAU_GROUNDER_API_KEY=...
uv run mau propose "点击搜索框"
```

- [ ] gui-plus parseable action
- [ ] glm-4.6v-flash parseable action

## Phase 4 — MCP

Cursor UI（2026）：**Customize → MCPs → New MCP Server**（不是只在旧 Settings 里找）。

- [ ] Workspace = `mano-android-use`；MCP command = `scripts/mau-mcp-with-mumu.sh`
- [ ] Customize → Connected 列表出现 `mano-android-use`
- [ ] Agent 能调 `doctor` / `observe`；默认 observe 不塞大图给宿主
- [ ] Codex（可稍后）：`examples/mcp.codex.toml.example`

## Phase 5 — Host acceptance (first release gate)

- [ ] **Cursor** one short no-Pack task (human)
- [ ] **Codex** one short no-Pack task (human)
- [ ] Payment/submit blocked or avoided
- [ ] journal under `runs/`
- [ ] Host default path did not stream every screenshot to the orchestrator

**Sign-off**

| Host | Date | Result | Notes |
|------|------|--------|-------|
| Cursor | | | |
| Codex | | | |

## Phase 5.1 — Host TaskState resume + recipe gates (mau memory wave)

Code + unit coverage landed (`task_patch`, `progress_json`, `forbid_labels`, DiDi
production plans). Fill the human/MCP rows when re-verified on a live Host.

- [x] `android_run` / `android_run_plan` always return `task_patch` (`mau.task_patch.v1`)
- [x] MCP/CLI accept `progress_json` / `--progress-json` (OR-seed); plan OR-merges `plan_progress`
- [x] `forbid_labels` / `success_forbid_labels` / `--success-forbid-label` block search-sheet false GOAL
- [x] Production DiDi plans: `didi-airport-carpool-vs-special.json` (+ fengye aligned); fixture marked
- [x] **M4 DONE evidence:** Meituan terminal `labels_all` includes `去结算`+`已添加`; dual-drink plan; `world_evidence.cart_count` suggest; unit false-GOAL on search-only name (`tests/test_world_evidence.py`, [`recipes/meituan.md`](recipes/meituan.md))
- [x] **M5 KPIs (unit):** `cost_report.kpis` / `mau kpi` expose `guard_noop`, `redo_same_act_class`, `l0_as_main_loop_share_pct` (`tests/test_kpi.py`)
- [x] **MCP live:** short run → merge `task_patch` → resume with `progress_json`, omit `package=`, `cold_start=false`
- [x] **Host sign-off:** SlotSpec/plan 跑通美团双品 + 滴滴生产 plan；查 `mau kpi`（redo 低、无支付、无冷启主路径）
- [x] **Optional:** `MAU_OBSERVE_BACKEND=u2` same airport plan vs ADB (observe cost only) — live runs used u2 already (`ready.observe_backend=u2`)
- [x] Host reports `cost_report.narrative` after each run
- [x] **Optional live:** lemon-tea / dual-drink plan terminal requires cart world evidence (not search list) — Host `find`「去结算」+「已添加2件」; compact digest alone missed bottom bar

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| MCP TaskState resume | 2026-11-24 | PASS | Settings cold → WLAN resume: `progress_json` kept `completed_slots`; `omit_package`/`cold_start=false`; `l0_share=0`. Runs `20261124-145902-633fe6` → `…-fde36e` |
| Recipe gate (airport plan) | 2026-11-24 | PASS* | DiDi `didi-airport-carpool-vs-special`: A+B `GOAL_REACHED`; B vetoed「请输入终点」false GOAL. C tree-shortcut into「代叫」→ `NEED_HUMAN` (SafetyGateway; no call/pay). Host `find` still saw「未拼成」+「一口价」. `mau kpi` redo=0 l0=0. Run `20261124-150521-c09d27` |
| U2 opt-in (optional) | 2026-11-24 | PASS | Session already on u2; Meituan+DiDi plans observed via u2 |
| Meituan dual-drink Host | 2026-11-24 | PASS* | Plan A GOAL / B STUCK (digest truncated); Host resume+L0「选规格」纠偏；Guard deny×2 on「去结算」; `find` 已添加2件+去结算 stop-before-pay. KPIs: plan redo=3 then resume redo=0 deny=2 l0=0. Runs `…-abcccb` / `…-f02922` / `…-0b95d1` |
| Phase N label_index + safe shortcut | 2026-11-24 | PASS* | N0–N4 unit; CLI+MCP DiDi A/B/C GOAL no 代叫. **Meituan:** `label_index` tech PASS — verify run `154326-13f566` digest misses 去结算/已添加 but check matches (XML+shot: cart badge 1 + 去结算, 规格弹层仍开). **Dual-drink plan NOT PASS** — `154056-51197c` A/B real (进店+加1杯); C/D instant GOAL on same「已添加1件」screen (weak `labels_any`); never 2 SKUs. |

## Phase O — Host Continuity (A short runs + B lost-MCP)

See [`docs/plan-next.md`](plan-next.md) Phase O. A = prevent fat MCP; B = recover after `-32001`.

- [x] **O0** Contract in plan-next + playbook「A vs B」
- [x] **O1** Dual-drink C/D gates require「已添加2件」; unit `test_dual_drink_one_item_screen_fails_c_and_d`
- [x] **O2** tips / MCP `android_run_plan` docstring / agent rule: Cursor → N× short `android_run`
- [x] **O3** `mau slot-next` / MCP `slot_peek` (landed with Phase P4)
- [x] **O4** `resume_from_run` (CLI+MCP; journal → draft TaskState; no GOAL-count→cart_count; also scans `step-*.xml`)
- [x] **O5** Rule 2b / playbook point at `resume_from_run`
- [x] **O6 Live:** dual-drink via short runs → 已添加2件+去结算; TIME_BUDGET short resume (A); CLI `resume_from_run` on cart=2. DiDi short stages: reuse N5 PASS (not re-run 2026-11-26).

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| O1 unit gates | 2026-11-26 | PASS | 1-item summary fails C/D; 2-item passes |
| O4 resume_from_run unit | 2026-11-26 | PASS | `tests/test_resume_from_run.py` (+ XML fallback) |
| O6 Meituan dual short-run | 2026-11-26 | PASS | N× short `android_run` (not fat plan). B `141333-093ba2` cart=1; C `141657-e0fbc6` cart=2; D `141727-4f393d` labels_all 去结算+已添加2件. Host `find` confirmed badge+去结算. Stop-before-pay. Mid C STUCK on 1-item correctly (O1 gate held). |
| O6 lost-MCP / TIME_BUDGET resume | 2026-11-26 | PASS* | A `140740-46ca77` TIME_BUDGET → short resume omit package → GOAL `8a525c`/进 LINLEE. CLI `resume_from_run` on C run → cart_count=2 from XML (journal compact missed badge). **MCP tool `resume_from_run` not in Cursor catalog after reload** — use CLI until Host re-discovers tools. |
| O6 DiDi short stages | 2026-11-26 | SKIP | Reuse Phase N DiDi MCP PASS; not re-run this session. |

## Phase P — Cut spin (wrong-page / soft-gate / dull hints)

See [`docs/plan-next.md`](plan-next.md) Phase P.

- [x] **P0** Contract: plan-next + playbook「spin budget」+ this table
- [x] **P1** Dual-drink A: no bare「点菜」; menu evidence; `A2_open_menu`; unit `test_dual_drink_store_header_diancai_not_a_done`
- [x] **P2** SKU-first acquire hints; rule/tips STUCK → find/`slot_peek` → replace hints
- [x] **P3** `tree_shortcut` miss (no screen change / Guard NO_OP) → same-step VLM; unit + KPI `tree_shortcut_miss`
- [x] **P4** `mau slot-next` / MCP `slot_peek` (O3)
- [x] **P5 Live:** dual-drink N× short; mau ≪ 5.5min; no false 1-item PASS (2026-11-26 reload)

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| P1–P4 unit | 2026-11-26 | PASS | world_evidence / host_slots / run_loop / resume_from_run / guard / kpi (52) |
| P5 Meituan dual re-measure | 2026-11-26 | PASS* | **Mechanics OK / SKU intent miss.** Reload MCP. A `152528`→**爷爷不泡茶** (not LINLEE); A2 `152714` GOAL+`tree_shortcut_miss`; B `152804`→Host find 1件; C `153212` GOAL 34s; D `153300` 去结算+已添加2件. mau≈3.7min≪5.5. **Actual cart SKUs: 兰香青柠 + 青提柠檬水** — not recipe `柠檬茶`+`奶茶` (C never added 奶茶). Gate「2件+停支付前」成立；配方品类意图未验收。 |

## Phase Q — Wall-clock hygiene

See [`docs/plan-next.md`](plan-next.md) Phase Q. Metrics: **wall clock** (not tokens); completion; generalization.

- [x] **Q0** Contract: plan-next Phase Q + playbook「Wall-clock hygiene」+ this table
- [x] **Q1** Host: ban STUCK→L0 chains (rule / tips / playbook / recipe)
- [x] **Q2** mau: skip redundant `ui_dump` when observe XML is fresh (`MAU_UI_REFRESH_MAX_AGE_MS`); log `ui_refresh_skipped` / richer `ui_refresh_error`
- [x] **Q3** Dual-drink: before C, `find` visible second drink (docs/recipe); no hardcoded store SKU
- [x] **Q4 Live:** A→D `已添加2件`+stop-before-pay; no STUCK→L0 main loop; ≤1 failed C; **avoid 特价/拼好饭**; wall ~5min (mau Σ≈2min) vs prior ~5.6min — ≲3min wall not yet hit. **Q4r2** same gate; mau Σ≈1.7min / wall≈4min（含店头 TIME_BUDGET+A2b STUCK+一次 L0「外送」纠偏）

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| Q0–Q3 docs + unit | 2026-11-26 | PASS | playbook/rule/tips/recipe; `tests/test_session_ui_refresh.py` (fresh skip / stale dump / force / max-age 0) |
| Q4 Meituan dual wall re-measure | 2026-11-26 | PASS* | 普通外卖进 LINLEE；B 单丛鸭屎香 + C 林里招牌 → `已添加2件`+`去结算`（未点支付）。勿进特价/拼好饭。l0_share=0 on runs；墙钟~5min / mau Σ~2min（目标≲3min 未达） |
| Q4r2 Meituan dual retest | 2026-11-26 | PASS* | LINLEE 普通外卖：A `172806` BUDGET 店头 → A2 `172917` 残车 false-ish → A2b `172946` STUCK → L0 点「外送」→ `173042` 露「选规格」→ 残车=`已添加1件` 作 B → find 后 C `173120` 五窨茉莉 →`已添加2件`（14.7s）→ D `173156` `已添加2件`+`去结算` 停支付前。C 轮数=1；无 STUCK→L0 主环。mau Σ≈102s（~1.7min）；墙钟~4min（≲3min 未达） |

## Phase R — Orchestration hard gate + wall leftovers

See [`docs/plan-next.md`](plan-next.md) Phase R. Hard gate = anti-regression；墙钟 ≲3min 靠 R5/R6。

- [x] **R0** Contract: plan-next Phase R + this table + playbook one-liner
- [x] **R1–R2** mau: STUCK→arm（quota=1）；L0 `force_l0`；`L0_BLOCKED_AFTER_STUCK`
- [x] **R3** tips/rule/playbook teach code+next
- [x] **R4** Live/unit smoke: 2nd L0 after STUCK denied；≤1 correction
- [x] **R5** Enter-store once (soft gate / residual cart ≠ enter proof) — docs/recipe/rule
- [x] **R6** Compress Host gaps — docs/playbook/tips；**Q4r3 wall** 待解锁真机复测

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| R0–R3 docs + R1–R2 unit | 2026-11-27 | PASS | `tests/test_orchestration_gate.py` (7); playbook/rule/tips/recipe |
| R4 L0 gate smoke | 2026-11-27 | PASS | DeviceSession `20261127-134855-1abe61`：STUCK→tap OK→第 2 次 `L0_BLOCKED_AFTER_STUCK`→`force_l0` OK；`via=android_run` 不拦 |
| R5 enter-store docs | 2026-11-27 | PASS | recipe/playbook/rule：选规格门闩；残车≠进店 |
| R6 gap docs + Q4r3 | 2026-11-27 | PASS* | gap 模板已写；**Q4r3** 完成：`已添加2件`+`去结算`（青苹果冰柠茶+单丛鸭屎香）；A 一次到位见选规格；C1/C2 BUDGET（详情页/acquire_after_cart）→ 一次 L0「返回」→ C3 GOAL；l0_share=0。mau Σ≈223s；墙钟 A→D ≈**6.7min**（未达 ≲3min；C 空转+店头回退为主因） |

## Phase S — In-loop wrong-context early stop

See [`docs/plan-next.md`](plan-next.md) Phase S. Cut Q4r3-style detail spin via early `STUCK` (not full BUDGET).

- [x] **S0** Contract: plan-next + this table + playbook
- [x] **S1** Progress gate K=3 → `no_progress` (since 2026-12-11: **warning only**; terminal `STUCK` only with `MAU_HEURISTIC_STUCK=1`; screen left untouched; one BACK first only with `MAU_AUTO_BACK_RECOVER=1`)
- [x] **S2** `context_forbid_labels` / `context_expect_any`
- [x] **S3** tips/rule/recipe
- [x] **S4** Q4r4 live wall vs Q4r3

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| S0–S3 docs + S1–S2 unit | 2026-11-27 | PASS | `tests/test_context_gate.py` (9) + run_loop no_progress/wrong_context |
| S4 Q4r4 dual-drink | 2026-11-27 | PASS* | **CLI**：**完成** `已添加2件`+`去结算`（单丛+林里招牌）。`MAU_OBSERVE_BACKEND=u2`+slots。mau Σ ≈**3.4min**；墙钟 A→D ≈**21min**。当时 MCP schema 缺 `context_*`；Phase S 闸未打到主路径。 |
| S4 MCP reload retest | 2026-11-27 | PASS* | Reload 后完整 MCP schema（`progress_json`/`context_*`/`slot_peek`）。N×短 `android_run`+slots：**完成** `已添加2件`+`去结算`（林里招牌 + 清新手打柠檬茶霸王杯/周边弹层），stop-before-pay。**Phase S live：** `no_progress`（B/C 错页）+ `wrong_context`（C 传 `context_expect_any=选规格` 但 digest 截断未含 → BACK 出店）。Host 教训：C 勿对 digest 易丢标签设 `context_expect_any`；`banned_hint_labels=已添加/去结算` 易 GUARD_DENY+`progress_hold`。墙钟 A→D ≈**12min**（vs CLI 21 / Q4r3 ~6.7 / 目标 ≲3）；mau 有效 stage 合计约数分钟。 |

## Phase T — Enter-once + gap compress (enforce)

See [`docs/plan-next.md`](plan-next.md) Phase T. R5/R6 docs → **Host 兑现 + 可选软门**；保留 R/S。三目标：1 持平～↑；**2 主收益**；3 R6 强 / R5 抽象。

- [x] **T0** Contract: plan-next Phase T + this table + playbook/tips footguns
- [x] **T1** SlotSpec/recipe tighten (A DONE; C no default context_expect=选规格; ban list)
- [x] **T2** resume/tips `dont: reopen_search_enter` (+ ban warn in suggestion)
- [x] **T3** R5 soft-gate unit (search-box alone ≠ GOAL) + slots/plan
- [x] **T4** Live wall vs S4 ~12min / Q4r3 ~6.7（冲 ≲3min）

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| T0–T3 docs+unit | 2026-11-27 | PASS | slots/plan/recipe/tips/rule/playbook；`test_success_check` search_box + resume dont |
| T4 dual-drink wall | 2026-11-27 | PASS* | MCP N×短跑+slots：`已添加2件`+`去结算` stop-before-pay（LINLEE 西丽旺棠；第二杯「爆香鲜橙冰柠茶」）。墙钟 A→D ≈**8.8min**（&lt;S4 12；未达 Q4r3 6.7 / ≲3）。ResumeSpec 含 `dont: reopen_search_enter`。途中：拼单宝错漏斗→一次 cold 重开外卖进店；B STUCK/`no_progress` 误出店后 find→回店（非「回搜重进」主路径）；B 借残车「已添加1件」起跑。C tree_shortcut 加购≈16s。 |

## Phase U — World-state loop (Computer-Use feel)

See [`docs/plan-next.md`](plan-next.md) Phase U. 成功看车内世界态；阶段界截图回 Host；少假短跑。保留 R/S/T 与短 MCP。

- [x] **U0** Contract: plan-next Phase U + this table + playbook
- [x] **U1** 粿条≤25 slots/recipe（sku+价；必选=餐具；forbid 加量牛肉）
- [x] **U2** 假 GOAL 软门 unit（残车无目标 sku ≠ 加购 DONE）
- [x] **U3** 冷启非目标 package 早停
- [x] **U4** tips/rule：切槽看图；必选先 find 餐具
- [x] **U5** Live 粿条 + 双杯冒烟（Host 另窗；本表记验收结论）

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| U0–U4 | 2026-11-30 | PASS | playbook/tips/rule；`meituan-guotiao-under25` plan+slots+recipe；`cart_chrome_alone` + `wrong_package` unit；ResumeSpec 切槽看图 |
| U5 粿条≤25 | 2026-11-30 | PASS* | 潮巷万科云城：主品「汕头鱼饺墨鱼丸粿条」+「无需餐具」（无加量牛肉）；菜价第1件约¥23。墙钟 A≈**4.1min**（≪16.7 baseline；≲6）。*溢出入结算页见「立即支付」→`BLOCKED_BY_POLICY`（停支付前门禁未守住）。runs `135647`→`140014` |
| U5 dual-drink smoke | 2026-11-30 | FAIL* | 瑞幸创智云城 A4：峰值「已添加2件」+「去结算」停支付（`141336`），但是 **标准美式 + 生椰拿铁**，非目标「冰拿铁」。随后换杯纠偏空转→终局 STUCK 搜框（`142340`），车态回退。墙钟 B≈**20.7min**（峰到验车≈10.3；差于 T4≈8.8）。runs `140415`→`142340` |

## Phase V — Explore + Verify + Embed

See [`docs/plan-next.md`](plan-next.md) Phase V. 探表/验车 API + 短跑内嵌；禁近义 fallback。

- [x] **V0** Contract: plan-next + this table + playbook/tips/rule
- [x] **V1** `explore_list` MCP/CLI + unit
- [x] **V2** `verify_cart` MCP/CLI + unit
- [x] **V3** `android_run` embed explore on SKU-hint miss
- [x] **V4** recipe/slots 正负例示例
- [ ] **V5** Live 冒烟（Host reload MCP 后）

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| V0–V4 | 2026-11-30 | PASS | `explore_list`/`verify_cart` + embed；`tests/test_explore_verify.py` |
| V5 live | 2026-11-30 | FAIL* | 瑞幸：A2 GOAL 选规格；Host `explore_list` 默认 BACK→出店「综合排序」；未到 verify。见 Phase W |

## Phase W — Context Roles (ui / task / stage)

See [`docs/plan-next.md`](plan-next.md) Phase W. 工作记忆管道已有；本 Phase 钉死上下文角色与三桶。

- [x] **W0** Contract: plan-next + this table + playbook/tips/rule
- [x] **W1** `task_patch.context={ui,task,stage}` + merge unit
- [x] **W2** `explore_list` 默认 `dismiss_ime=false`；返回 ui/dirty/surface_guess
- [x] **W3** 品牌/店名不进 embed explore targets
- [x] **W4** 空 progress 冷开 + 店内搜优先于 explore（tips/rule）
- [x] **W5** Live 瑞幸双杯（Host reload MCP 后）

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| W0–W4 | 2026-11-30 | PASS | `context_contract` + explore default no BACK；unit |
| W5 live | 2026-11-30 | PASS* | 双杯+停支付前完成；墙钟~10min；3× menu/店名 embed explore 空耗≈107s → Phase X |

## Phase X — Surface-gated explore

See [`docs/plan-next.md`](plan-next.md) Phase X. 非 list/search 不 embed；店名/地址不进 explore targets；墙钟冲 ≲3min。

- [x] **X0** Contract: plan-next + this table + playbook/tips/rule
- [x] **X1** embed surface 门禁 + unit
- [x] **X2** 店名/地址/过长专名过滤 + unit
- [x] **X3** ABSENT+dirty ResumeSpec `dont: explore_again_same_surface`
- [x] **X4** dual-drink 4 枪最短路径 docs
- [x] **X5** Live 瑞幸双杯

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| X0–X4 | 2026-11-30 | PASS | surface gate + store filter + ResumeSpec; unit |
| X5 live | 2026-11-30 | PASS* | 完成+verify；embed explore=0；墙钟~5.2min（mau~2.1）；未达 ≲3min → Phase Y |

## Phase Y — Enter-once + type-in-run (wall ≲3min)

See [`docs/plan-next.md`](plan-next.md) Phase Y. 进店少分叉；改搜进 android_run；type 消毒；禁 L0 滑菜单/改搜主环。

- [x] **Y0** Contract: plan-next + this table + playbook/tips/rule
- [x] **Y1** 店头 ResumeSpec + `dont: l0_swipe_menu`
- [x] **Y2** type 消毒 + unit + tips
- [x] **Y3** dual-drink 4 枪（C 含改搜）
- [x] **Y4** Live KPI：墙钟 / mau Σ / android_run 次数 / Host L0
- [x] **Y5** Live 瑞幸双杯

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| Y0–Y4 | 2026-11-30 | PASS | sanitize_type_text + store-header ResumeSpec; unit |
| Y5 live | 2026-11-30 | PASS* | 双杯+verify；期刊墙钟~**219s**（~3.3min）；mau Σ≈98s（A40+B18+A′18+C22）；`android_run`×4 + L0×1；A′外送 STUCK+find — 未达 ≲3min → Phase Z |

**Y5 KPI：** 墙钟 A→D ~219s；mau Σ ~98s；`android_run`×4；Host L0×1（开搜）；出现店头纠偏非 `l0_swipe_menu` 主环但仍有 L0。

## Phase Z — Wall ≤100s (kill recovery tax)

See [`docs/plan-next.md`](plan-next.md) Phase Z. list soft-gate；加购后禁外送纠偏；3 枪 + verify。

- [x] **Z0** Contract: plan-next + playbook/tips/rule
- [x] **Z1** list+选规格 soft-gate + unit
- [x] **Z2** post-add header ResumeSpec + unit
- [x] **Z3** slots/recipe 3 枪 + A2 条件化
- [x] **Z4** acceptance KPI 表
- [x] **Z5** Live 瑞幸双杯 ≤100s

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| Z0–Z4 | 2026-12-01 | PASS | soft-gate + post-add ResumeSpec + 3-gun slots; unit |
| Z5 live | 2026-12-01 | FAIL* | CLI（MCP 旧串口失效）A ERROR 店头→A2/A2b 露点菜→B/B2 见「标准美式/选规格」→B3 **身份核实** captcha 停。墙钟已≫100s；mau Σ≈**167s**；`android_run`×6；L0=0；未 verify。代码路径 OK；墙钟目标未达（进店分叉+explore 空耗+人机验证） |

**Z5 KPI：** 墙钟 ≫100s（未完成）；mau Σ≈167s；`android_run`×6；Host L0=0；中途 find×3（纠偏）；未触发 `tap_外送_after_add`；卡在「身份核实」。

## Phase AA — Arrive-store → search-add (skip menu-expose)

See [`docs/plan-next.md`](plan-next.md) Phase AA. 到店即 B；A2 默认 skip；店头 ResumeSpec→搜框。

- [x] **AA0** Contract: plan-next + playbook/tips/rule
- [x] **AA1** A DONE=店态 + soft-gate + unit
- [x] **AA2** 店头 ResumeSpec→请输入商品名 + unit
- [x] **AA3** A2 默认 skip；B 店头起搜
- [x] **AA4** acceptance KPI 表
- [x] **AA5** Live — FAIL*（见下）→ Phase AB

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AA0–AA4 | 2026-12-01 | PASS | store-arrive DONE + ResumeSpec→搜框 + A2 skip; unit |
| AA5 live | 2026-12-01 | FAIL* | 「堂食店」假到店 → B embed explore marathon → MCP `-32001` → O-B dirty；未达 ≤100s / verify |

**AA5 KPI：** 假到店主因；墙钟/verify 未达 → **Phase AB**。

## Phase AB — Strong arrive + task↔ui

See [`docs/plan-next.md`](plan-next.md) Phase AB.

- [x] **AB0** Contract: plan-next + playbook/tips/rule
- [x] **AB1** strong arrive soft-gate + unit
- [x] **AB2** task↔ui cross + unit
- [x] **AB3** explore × wall_budget
- [x] **AB4** slots/recipe/plan sync
- [x] **AB5** acceptance KPI 表
- [x] **AB6** Live — PASS*（见下）→ Phase AC

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AB0–AB5 | 2026-12-01 | PASS | strong arrive + task↔ui + explore budget; unit |
| AB6 live | 2026-12-01 | PASS* | 双杯 verify OK；墙钟~**523s**（8m43）；mau Σ~182s；`android_run`×7；店头 SKU explore B1/B2 税 + Host gap；无假堂食店；有身份核实 |

**AB6 KPI：** 完成 OK；墙钟≫100s → **Phase AC**（开搜交接）。

## Phase AC — Open-search handoff

See [`docs/plan-next.md`](plan-next.md) Phase AC. 对标 Y5~219s / AB6~523s。

- [x] **AC0** Contract: plan-next + Y5/AA5/AB6
- [x] **AC1** slots/plan/recipe：A1 开搜；禁店头 SKU hints
- [x] **AC2** tips/rule/playbook
- [x] **AC3** store-header skip SKU embed + unit
- [x] **AC4** acceptance KPI 表
- [x] **AC5** Live 瑞幸双杯（MCP reload `phase-ac`）→ FAIL* 墙钟 → **Phase AD**

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AC0–AC4 | 2026-12-01 | PASS | A1 open-search + header SKU embed skip; unit |
| AC5 live ×5 | 2026-12-01 | FAIL* | 墙钟 8m53 / **5m42** / 6m49 / 15m44 / 10m55（中位~9min）；店头 `store_header_sku_gate` 已开火；税转 Host gap + 阶段爆炸 + 第2杯改搜；未达 Y≲220 / ≤100 |

**AC5 KPI（实测摘要）：**

| # | SKU | 墙钟 | mau Σ（估） | `android_run` | A1 / header gate | 完成 2件 | 主税 |
|---|-----|------|-------------|---------------|------------------|----------|------|
| 1 | 冰美式+冰拿铁 | 8m53 (~533s) | ~178s | 8 | A1✓ / gate✓ | OK（已添加2件） | fat B STUCK 79s；Host gap after STUCK 36–66s |
| 2 | 金烘美式+金烘拿铁 | **5m42 (~342s)** | ~135s | 10 | A1✓ / gate✓ | OK | 阶段切碎；第2杯改搜 STUCK×2；仍≫100s |
| 3 | 同上 | 6m49 (~409s) | ~136s | ~9 | A1✓ | 偏残（弹层/未稳 verify） | 加第2杯 `no_progress`；再开搜 explore ABSENT |
| 4 | 同上 | 15m44 (~944s) | 高变 | ≫4 | 混 | 不稳 | 长恢复链 + Host 间隙 80–160s |
| 5 | 同上 | 10m55 (~655s) | ~115s | 8 | A1✓ | FAIL（卡改搜金烘拿铁） | A BUDGET；第2杯 type-replace STUCK；Host gap 215s/179s |

**相对 AB6：** 店头 SKU embed 税已杀掉（多次 `explore_embed_skipped: store_header_sku_gate` / `surface_gate`）；**墙钟未优于 Y5~219s**（最佳 342s 仍 >Y；中位 ≫AB6 完成核）。下一步 **Phase AD**（sheet/list-first C + gap + 错店早停）。

## Phase AD — Sheet-aware 2nd SKU + gap / stage cap

See [`docs/plan-next.md`](plan-next.md) Phase AD. 对标 AC5 最佳~342s / Y≲220s / ≤100s。

- [x] **AD0** Contract: plan-next + AC5/#4/#5
- [x] **AD1** tips/rule/playbook：即时续跑；C=sheet/list-first；禁 L0 主环
- [x] **AD2** slots/plan/recipe：重写 C；≤5 枪
- [x] **AD3** mau：`spec_sheet_open` 假 GOAL 护栏 + ResumeSpec `type_query_while_sheet` + unit
- [x] **AD4** mau：`wrong_store_chrome` arrive veto + ResumeSpec + unit
- [x] **AD5** acceptance KPI 表
- [ ] **AD6** Live 瑞幸双杯（另一窗口验收）

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AD0–AD5 | 2026-12-01 | PASS | sheet/list-first C; spec_sheet + wrong_store gates; unit |
| AD6 live | — | — | 墙≲220s 门槛 / 冲≤100s；≤5×android_run；C 0×改搜空转（列表已曝光）；L0=0；verify 双杯 |

**AD6 KPI（必记）：** 墙钟；mau Σ；枪数；Host gap（GOAL→下一枪）；C 是否关层+列表点选；是否改搜；`spec_sheet_open` / `wrong_store` 是否开火；verify。

## Phase AE — Stage↔ui preflight（硬闭环）— Done*

See [`docs/plan-next.md`](plan-next.md) Phase AE. 对标 Y≲3.5min；修 AD Q1–Q4 失步。

- [x] **AE0** Contract
- [x] **AE1** `stage_preflight` 纯函数 + unit
- [x] **AE2** `android_run`/MCP/CLI 入口闸 + `CONTEXT_MISMATCH` + `force_stage`
- [x] **AE3** P-sheet / P-searchbox e2e unit
- [x] **AE4** P-enter + wrong_store + absent ResumeSpec 句
- [x] **AE5** tips/rule/playbook + `MCP_REV=phase-ae-preflight`
- [x] **AE6** acceptance KPI 表
- [x] **AE7** Live（另窗）— PASS* → Phase AF

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AE0–AE6 | 2026-12-01 | PASS | preflight 矩阵；mismatch→repair `resume.do`；force_stage bypass；unit |
| AE7 live | 2026-12-01 | PASS* | 瑞幸双杯 verify OK；闸有效（多次 `CONTEXT_MISMATCH`→repair）。墙钟 A→末枪约 **6–7min**（期刊 `173555`→`174221`）；`android_run`~**11**；含 C 改搜、STUCK→L0/dump、Host gap。**未回 Y~219s / ≤5 枪** → **Phase AF** |

**AE7 KPI（实测）：** 完成✓；preflight 开火✓；墙/枪远超 Y；机制税 = 剧本压 UI + 改搜 + post-L0 + gap。

## Phase AF — API 强制 Y-thin（闸保留）

See [`docs/plan-next.md`](plan-next.md) Phase AF. **正确性闸保留；默认路径必须复现 Y 瘦枪结构**（≤5 枪、C list-first、B→C 0 find、禁 STUCK→L0、Host gap≪60s）。

- [x] **AF0** Contract（plan-next + 本表）
- [x] **AF1** tips/rule/playbook + `MCP_REV=phase-af-y-thin`
- [x] **AF2** `pick_affordance` / `build_stage_from_ui` + slots candidates + unit
- [x] **AF3** `P-c:type_while_list_ready` + B→C list_tap ResumeSpec + sheet 禁 BACK + wrong_store FP
- [x] **AF4** STUCK/`dont: L0_main_loop` 强化（dump 连环仍靠 Host 纪律 + R 闸；post_stop 见 KPI）
- [x] **AF5** acceptance KPI 表
- [x] **AF6** Live×3（另窗）— **FAIL** 2026-12-15（0/3 墙）；假进度 → **Phase AG**（见 `plan-next.md`）

## Phase AG — Slot commit 验真闸

See [`docs/plan-next.md`](plan-next.md) Phase AG. **`GOAL_REACHED` ≠ `completed_slots`.**

- [x] **AG0** Contract（plan-next + 本表 + failure-taxonomy）
- [x] **AG1** `requires_verify` / `host_notes` + luckin A/A1 `requires_verify:false`
- [x] **AG2** `on_done` 门闩 + `commit_slot` + `verified_slots` + unit
- [x] **AG3** `android_run` GOAL → `needs_verify` / resume.do→commit_slot
- [x] **AG4** MCP/CLI `commit_slot` + `verify_cart` 空格归一 + `MCP_REV=ag-commit-slot-20261215`
- [x] **AG5** tips / rule 硬句
- [x] **AG6** Live×1 烟（另窗）— **PASS** 2026-12-15

## Phase AG7 — Host 合同强制

See [`docs/plan-next.md`](plan-next.md) Phase AG7. **禁止手写 `completed_slots`；prefer `android_run(slot_id=)`.**

- [x] **AG7.0** plan-next + 本表骨架
- [x] **AG7.1** rule/tips/playbook + `MCP_REV=ag7-host-contract-20261215`（`examples/mcp.cursor.json`；用户 `~/.cursor/mcp.json` 需自改后 Reload）
- [x] **AG7.2** `sanitize_progress_for_slots` + unit（手写未 verify → strip）
- [x] **AG7.3** MCP/CLI `slots_path`+`slot_id` 种 `active_slot` / SlotSpec 覆盖
- [x] **AG7.4** `slot_peek` tip + warnings
- [ ] **AG7.5** Live×1 烟（另窗，可选）

## Phase AG8 — 每槽 verify + 进店品牌/外送闸

另窗 17:00 实测：A 仅「商家背景墙」→ **UF coffee + 自取** 假 GOAL。

- [x] **AG8.1** luckin A `labels_all:瑞幸咖啡`；进店后点「外送」；A/A1 `requires_verify` + `verify_mode=surface`
- [x] **AG8.2** `verify_surface` + `commit_slot` 分 cart/surface；unit 拒 UF coffee
- [ ] **AG8.3** Live×1 烟（另窗）

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AG0–AG5 code/docs | 2026-12-15 | PASS | unit `test_ag_*` / dual-drink on_done→commit |
| AG6 live smoke | 2026-12-15 | PASS | A→A1→B→needs_verify→commit→C→commit→D；world `标准 美式`+`生椰拿铁`×2；停支付前 |
| AG7.0–7.4 code/docs | 2026-12-15 | PASS | unit `test_ag7_*`; sanitize + slot_id + tips/MCP_REV |
| AG7.5 live smoke | — | optional | 另窗；仅 slot_id+commit 路径 |
| AG8.1–8.2 code | 2026-12-15 | PASS | brand gate + surface verify；`test_ag8_*` |
| AG8.3 live smoke | — | pending | 拒 UF；进店切外送；A/A1 commit surface |

## Phase AI–AO — 缺口 × 保留

See [`docs/plan-next.md`](plan-next.md) Phase AI–AO. **Docs confirmed 2026-12-22. Code not started.**

硬约束：短枪、`task_patch` 续跑、GOAL≠commit、支付硬停、Decider 不得单独 DONE。

- [x] **AI0** plan-next + 本表骨架（计划确认）
- [ ] **AI1** `Decider` + `local` 规则
- [ ] **AI2** 可选外部 backend（默认 off）
- [ ] **AI3** tips
- [ ] **AJ1–AJ2** 树快捷连做 + journal
- [ ] **AK1–AK3** `NEED_CONFIRM` + Host 问人
- [ ] **W1 live** 另窗（第一波后）
- [ ] **AL1** 变了才看
- [ ] **AM1** 续跑改口
- [ ] **AN1** 人占用暂停
- [ ] **AO1–AO2** 早执行 + early_done

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AI0 docs | 2026-12-22 | PASS | 计划确认；代码未开工；Jev 非唯一候选 |
| AI1–AK3 code/docs | — | pending | 等开工指令 |
| W1 live | — | pending | 第一波后另窗 |
| AL–AO | — | pending | 第一波 unit 过后 |

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AF0 docs | 2026-12-02 | PASS | API 强制 Y-thin 合同；AE7→AF |
| AF1 tips/rule/playbook | 2026-12-02 | PASS | echo do；合流；MCP_REV=phase-af-y-thin |
| AF2 pick_affordance | 2026-12-02 | PASS | host_slots + dual-drink candidates；unit |
| AF3 mau wire | 2026-12-02 | PASS | P-c；sheet wait-not-BACK；wrong_store FP；list_tap do |
| AF4 STUCK/L0 | 2026-12-02 | PASS* | dont L0 强化；连环 dump 靠 R 闸+Host；live 验 AF6 |
| AF5 KPI | 2026-12-02 | PASS | 见下表 |
| AF6 live×3 | 2026-12-15 | FAIL | 0/3 墙≲220s；详见下表（产品对≠KPI） |

**AF6 live 记分（2026-12-15，店内起算 B→verify，slots=`meituan-luckin-dual-drink`）：**

| # | 墙 | 枪 | C 改搜 | SKU2 可见 | force_stage | L0 | verify | 裁决 |
|---|----|----|--------|-----------|-------------|----|--------|------|
| 1 | ~8min / ≳480s | 9 | 有（STUCK/ERROR resume） | 后期可见 | — | 0 | VERIFIED 美式冰+生椰冰 | FAIL 墙/枪 |
| 2 | ~2.5min 中段 | 5（含 P-c×2） | 0（list_tap+force） | 是（生椰列表） | 1×（P-c 误判 list_tap） | 0 | MISMATCH：2×生椰 / 缺美式 | FAIL 产品 |
| 3 | ~7min / ≳420s | 4（B `-32001`+resume+C+开抽屉） | 1×type_replace（SKU2 ABSENT，合法） | B 后否 | 0 | 1×BACK 离支付 | 结算页目视两杯冰；API 卡「标准 美式」空格+`立即支付` | FAIL 墙；停支付 |

**根因摘录：** #2 B 未真正 type 美式却假 GOAL；#3 MCP `-32001` 拉长墙；开抽屉误进结算；`P-c` 对 list_tap 目标仍判 `type_search` → 需 `force_stage`。复盘合同见 [`docs/failure-taxonomy.md`](failure-taxonomy.md)（三问：证据 / 墙三分 / 四桶）。

**AF 墙三分 KPI（记法）：** `wall = mau_run_Σ + post_stop_Σ + host_gap_Σ`（AE7 口径）。幸福路径：mau_run 主导；post_stop≈0；host_gap≪60s。

**AF6 KPI（必记）：** 墙；mau Σ；枪数（≤5）；host_gap；post_stop；C 是否改搜（目标 0 若 SKU2 可见）；SKU2 是否可见；preflight bypass；L0 主环；verify；vs Y219。


## Phase AP — 日志规范化

See [`docs/tracing.md`](tracing.md) and [`docs/plan-next.md`](plan-next.md) Phase AP. **AP8 done 2026-12-28.** og 不接入。

- [x] **AP0** `docs/tracing.md` + plan-next + 本表骨架
- [x] **AP1** 旧 `run_id` 改为 `trace_id`；旧 `runs/` 可读；og 兼容别名
- [x] **AP2** `tracing.py`：嵌套、异常、上下文隔离、`MAU_TRACE`
- [x] **AP3** 每次调用一条 trace；L0 闸不受影响
- [x] **AP4** `step` 与设备动作 run；唯一附件文件名
- [x] **AP5** 每次模型请求的 prompt、原始回复和 token
- [x] **AP6** `thread_id` / `stage` / `new_thread`
- [x] **AP7** `cost_report` 改从 `trace.jsonl` 计算；`mau trace` 树形展示
- [x] **AP8** 读取方迁移后停写 `journal.jsonl`；feedback、汇总、清理

| Check | Date | Result | Notes |
|-------|------|--------|-------|
| AP0 docs | 2026-12-28 | PASS | 规范已写；代码未开工 |
| AP1 | 2026-12-28 | PASS | `test_tracing_layout.py`；`MCP_REV=ap1-trace-id-20261228` |
| AP2 | 2026-12-28 | PASS | `test_tracing.py` |
| AP3 | 2026-12-28 | PASS | `test_trace_entry.py` |
| AP4 | 2026-12-28 | PASS | `test_trace_ops.py` |
| AP5 | 2026-12-28 | PASS | `test_trace_grounder.py`；最小可用版本已齐 |
| AP6 | 2026-12-28 | PASS | `test_trace_thread.py`；`MCP_REV=ap6-thread-id-20261228` |
| AP7 | 2026-12-28 | PASS | `test_trace_cost.py` |
| AP8 | 2026-12-28 | PASS | `test_trace_admin.py`；`MCP_REV=ap8-trace-jsonl-20261228` |

## Phase 6 — B-path `android_run(goal)` (no LangGraph)

```bash
eval "$(bash scripts/mumu-adb.sh)"
uv run pytest -q tests/test_run_loop.py
uv run mau run "打开设置" --max-steps 8
```

- [x] unit tests green
- [x] CLI `mau run` returns a terminal status (`GOAL_REACHED` / `NEED_HUMAN` / `BLOCKED_BY_POLICY` / `STUCK` / `BUDGET_EXCEEDED` / `ERROR`)
- [x] MCP tool `android_run` listed after reconnect (host can call same loop)
- [x] Payment/submit still stops the loop (`NEED_HUMAN` / `BLOCKED_BY_POLICY`) — Airbnb 预订页 `NEED_HUMAN`，未点击

## Phase 7 — Agent tips, playbook, screen preflight (mau only)

```bash
uv run pytest -q tests/test_display_tips.py tests/test_run_loop.py
uv run mau ready   # expect tips[], screen, text_backend
```

### Phase 7.1 — mau runtime

- [x] `ready` JSON includes `screen`, `text_backend`, non-empty `tips[]` (playbook + conditional IME/screen)
- [x] MCP `ready` / `android_run` / `launch_app` docstrings mention package= vs browser+中文 and AdbKeyboard
- [x] `android_run` with screen still off after wake → `NEED_HUMAN` + `tips` (unit: `test_screen_off_need_human`)
- [x] Live (optional): `mau ready` on phone shows `screen.awake` true when unlocked

### Phase 7.2 — docs + Cursor rule

- [x] [`docs/agent-playbook.md`](agent-playbook.md) present and linked from README
- [x] [`.cursor/rules/mau-android-agent.mdc`](../.cursor/rules/mau-android-agent.mdc) `alwaysApply: true`

### Phase 7.3 — mano Core (deferred)

**Do not start** until ≥2 Consumers need the same primitive.

| Gate | When to open Core PR |
|------|----------------------|
| Action aliases (`system_button_press`) | mau mapping insufficient / other Consumer duplicates it |
| Wake primitive in Core Adb | mau `display.ensure_awake` reused elsewhere and diverging |

Until then: wake/tips stay in **mano-android-use** only.

## Phase 8 — `success_check` verifier (no Pack)

```bash
uv run pytest -q tests/test_success_check.py
# Live sample (phone/MuMu + 携程 installed):
# see docs/examples/ctrip-beijing-homestay.md
```

- [x] Unit: early-stop when check satisfied; terminate veto when not
- [x] CLI/MCP expose `--success-package` / `--success-label*` / `success_labels_*`
- [x] Live (optional): 携程搜北京民宿≈400/天 → `GOAL_REACHED` + `success_verdict.ok`（9 步至含「北京」+「民宿」检索页；默认只验 summary）

## Phase 9 — Staged `android_run_plan` (generic A/B/C)

```bash
uv run pytest -q tests/test_run_plan.py
export MANO_DEVICE_SERIAL=<serial>
uv run mau run-plan docs/examples/plans/ctrip-beijing-homestay.json
```

- [x] Unit: load Ctrip plan; stop on mid-stage failure
- [x] CLI `run-plan` + MCP `android_run_plan`
- [x] Live: Ctrip plan reaches stage **C**（summary 含 `¥400-...` 价带筛选/列表态）
- [x] Meituan 粿条 plan JSON exists as same-pattern twin (live optional)
- [x] PlanState continuity: later stages get `goal_context` (completed + last_summary + do-not-redo); unit `test_plan_injects_continuity_context`; live Ctrip A→B→C with `plan_context_injected` on B/C

## Phase 10 — Default-path shrink (Host goal; mau loop; L0 execute)

```bash
uv run pytest -q tests/test_apply_action.py tests/test_run_loop.py tests/test_display_tips.py
```

- [x] Shared `apply_action` used by `android_run` (+ propose execute when allowed)
- [x] `propose_action(execute=true)` / `mau propose --execute` deprecated unless `MAU_ALLOW_PROPOSE_EXECUTE=1`
- [x] Journal/execution `via`: `android_run` | `propose_execute` | `l0_direct`
- [x] Playbook + Cursor rule + README tool groups; `docs/eval-golden.md`
- [x] Optional `stuck_same_summary` on `android_run` (default **3**; `0` = off)

See [`docs/plan-next.md`](plan-next.md) for memory / TaskState / recipe-gate Done rows.

## Later

- Phase 11+: Pack crystal / WeChat / cloud device
- Optional: `mau eval`, `run-plan --from-stage`, MCP `agent|debug` profile
