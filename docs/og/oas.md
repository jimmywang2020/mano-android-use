# 递归对象–动作–状态（OAS）：契约、策略接口与规则审计

Status: **P0 已审阅（§9 记录），可进入 P1。** 本文只是设计，代码尚未改动。
Last updated: 2026-12-10（核对基线：分支 `v2/object-graph-runtime`，HEAD `0f21f6d`，工作区干净，已与 `origin/v2/object-graph-runtime` 同步）。

读法：§1 先看原则；§2–§5 是契约字段；§6 是规则审计表（P0 的核心产物）；§7 是阶段与验收；§8 是未决项和风险。

## 1. 原则（已定）

| # | 原则 | 理由 |
|---|---|---|
| 1 | **harness 写「什么必须成立」，模型决定「怎么做」。** | 「怎么做」的规则随模型变强而过时；「什么必须成立」是信任问题，与模型强弱无关。 |
| 2 | 契约层做厚，策略层做薄且可换。 | 模型能力增长只改策略，不改契约。 |
| 3 | 模型只能从**候选集**里选动作，不输出自由坐标。 | 模型再强也越不过契约。 |
| 4 | 递归体现在**状态和义务**上（对象树、义务树），不体现在动作脚本上。 | 脚本化分解就是「怎么做」。 |
| 5 | App 相关内容只放在数据里（`profiles/`），不放策略。 | 模型变强后，数据可删，不用改逻辑。 |
| 6 | 每条补偿弱模型的规则必须标注 `compensates:` 并有消融测试。 | 让规则可以被有依据地退役。 |
| 7 | 过渡期默认通道仍是 1.0，不改 `mau-android-agent.mdc` 和 `ready().tips[]`，直到你批准。 | 避免半成品影响日常使用。 |

## 2. 四层架构

```text
A 契约层（厚，模型无关）
   TaskSpec  义务树  不变量  Ledger/witness/读回  Guard/effect_class/审批
   对象树投影（确定性）  journal  续跑  预算
B 接口层
   Context（给策略的结构化输入）  Candidate（唯一合法动作空间）  Validator
C 策略层（薄，可换）
   Policy.propose(Context) -> Proposal
   RulePolicy | ModelPolicy(VLM/LLM) | ChainPolicy
D 数据层
   profiles/<app>.json（语义键 <-> 界面 token、surface 判定、控件角色）
   prompt 模板  金标帧  评测结果
```

与现有代码的对应：A 层的大部分已存在于 `og/ledger.py`、`og/guard.py`、`og/project.py`、`og/taskspec.py`、`og/cycle.py`；B 层是新增；C 层由现有 `og/pick.py` 迁移出 `RulePolicy`；D 层是 `profiles/meituan.json`。

## 3. 契约字段（P0 需要你确认的主体）

所有类型只用标准库，核心不得含中文、包名、固定像素（沿用 `tests/test_og_purity.py` 棘轮）。

### 3.1 对象树 `ObjNode`

| 字段 | 含义 |
|---|---|
| `id` | 一帧内稳定的对象 id（来自投影，不跨帧保证） |
| `kind` | 语义种类，取自 profile：如 `store_header`、`item_row`、`spec_sheet`、`option`、`cart_line`、`search_box` |
| `attrs` | 语义属性：`label_key`、`drink_family`、`ice` 等；值来自 profile 抽取器 |
| `state` | `known` 的状态键值，**可能为 `unknown`**（选项节点的标志位读不到选中态；弹层的汇总行可以，见 §8 事实 F1） |
| `bounds` | 来自 XML 的矩形，只用于生成候选的点击位置 |
| `parent` / `children` | 对象嵌套 |

递归在这里：Store → Item/Surface → SpecSheet → Option；Cart → Line。每层都是同一种 `ObjNode`。

### 3.2 义务树 `Obligation` 与不变量 `Invariant`

| 字段 | 含义 |
|---|---|
| `Obligation.id` | 如 `p_sku1` |
| `Obligation.kind` / `pattern` / `n` / `refs` | `store`、`item`（类谓词 + 件数）、`distinct`（引用的 item id）；与现有 TaskSpec 谓词一一对应 |
| `Obligation.children` | 子义务（v0 只实现 `collection` 的一层，递归结构留位） |
| 状态 | **义务本身没有状态字段**（P2 实现）。`assess(tree, ledger, evidence, profile)` 是纯函数，返回 `Assessment`：`satisfied` / `unsatisfied` / `conflict`，加 `deviation`、`source`（`cart` / `witness` / `lock` / `observed`）、`have` / `need`。策略改不了状态，只能改变屏幕，从而改变证据 |
| `Assessment.deviation` | 机器可读的偏差，如 `units:1/2`、`near:ice want=True got=False row=…`、`over:3/2`、`brand_mismatch:…`、`distinct:row_shared`；给策略做提示，不是脚本 |
| `Invariant` | 命名的纯函数（`og/invariants.py`），与 `FORBID_EXPRS` 同一写法，不 `eval`。P2 三条：`brand_scope`、`locked_before_add`、`sheet_selection_agrees`；P3 增两条：`add_serves_obligation`（每次加购都必须能推进一个未满足的义务）、`enter_in_scope`（进的店品牌必须与硬绑定品牌一致）。预算与 `effect_class` 在 Validator |

`conflict` 的含义：证据**反驳**了义务（购物车里有一行只差一个属性、件数超过要求、品牌不对），策略要修复而不是继续加。上次库迪失败（热≠冰）在这里是 `near:ice want=True got=False`。只有**读到明确不符**才是 `conflict`；读不到是 `unsatisfied`，不是通过也不是冲突（D2）。

与 `Ledger.evaluate` 的两处有意差异（都更严，P4 接入时一并采用）：combo 行不计数（F7）；多出来的件数算 `conflict`。「多出」只数没有别的义务能认领的件数，所以类重叠（一行能同时满足两个义务）不会误报。

进展度量（`Progress`）：满足的叶子数、已有件数/需要件数（每项封顶于所需）、冲突数。`ProgressTracker` 在度量和屏幕指纹（`screen_fingerprint`，只含种类/标签/属性/状态，不含位置）都不变时累计停滞步数，供 P6 的无进展检测使用。

### 3.3 候选 `Candidate`（唯一合法动作空间）

| 字段 | 含义 |
|---|---|
| `id` | 本帧内唯一 |
| `role` | 动作角色：`nav.open_search`、`item.open_spec`、`option.select`、`cart.confirm_add`、`sheet.close`、`cart.open`、`cart.plus`、`text.type`、`list.scroll`… |
| `target` | 目标 `ObjNode.id` |
| `effect_class` | `observe` / `nav` / `L0.add` / `L0.remove` / `commit`（付款、提交订单；永不进入可提议集） |
| `xy` | 点击位置（来自 XML，策略看不到也改不了） |
| `label_key` | 语义键，不是界面文字 |

动作种类仅四种：`tap`、`type`（带文本）、`swipe`（带方向，受次数上限）、`press`（带角色，禁止系统 HOME/BACK，沿用现有 og 规则）。

**P3 实现（`og/candidates.py`）：**
- `candidates_for(xml, profile, ledger, density=, unsatisfied=)` → `CandidateSet`。Guard 先行：`PROCEED` 给全集；`RECOVER` 只给 `pick()` 选的那一个恢复动作（角色 `recover.<affordance>`）；其余结论（验证码、结算、空树、未知、他 App）给空集，并在 `blocked` 写原因。
- 弹层和购物车抽屉是模态，只出当前层。`commit` 控件（去结算）**永不进入候选集**，其角色记入 `withheld`，journal 能看到「看见了但没给」。
- 角色：`option.select`（只给未选中的选项）、`sheet.plus/minus/close`、`cart.confirm_add`、`item.open`（点卡片）、`item.open_spec`、`item.open_set`、`item.plus`、`cart.plus`、`cart.minus`、`cart.close`、`search.press`、`cart.open`、`text.type`（仅当搜索框可编辑）、`store.enter`（商家列表与搜索结果的店卡片，带 `target_brand`）、`list.scroll_down/up`（两个方向，坐标按屏幕比例）。
- `serves` 是提示不是门槛：商品行或购物车行可能推进的未满足义务（行读回无矛盾，且至少一个键被支持；combo 恒为空）。`text_options` 限定输入文本：品牌与义务里的饮品词。
- 候选 id 在同一帧内按位置排序编号，快照稳定。

### 3.4 上下文 `Context` 与提议 `Proposal`

| 类型 | 字段 |
|---|---|
| `Context` | `tree`、`candidates`、`unsatisfied`（含 `deviation`）、`invariants`、`last_act` 与其前后差异、`history`（最近 N 步及读回）、`screenshot_path`（可选）、`budget_left` |
| `Proposal` | `candidate_id`、`rationale`（只入 journal）、`policy_id`、`usage`（模型 id、token、延迟） |
| 特殊返回 | `GiveUp(reason)`、`NeedMore(kind)`（请求截图或重新观察） |

**P4 实现（`og/policy.py`）：** `PolicyContext` 只含 `step`、`surface`、`candidates`、`ledger`、`obligations`、`assessment`、`progress`、`stalled`、`cart_ready`（购物车已验证且属于已锁分店）、`unsatisfied`、`rejected`（本帧前几次提议被拒的候选与原因）。协议是 `propose(ctx) -> Proposal | None`，`None` 表示弃权；`GiveUp` / `NeedMore` 留到 P5（ModelPolicy 需要时再加）。`RulePolicy` 把 P4 之前写在 `cycle.py` 里的行为原样搬出来：有 `recover.*` 候选就取它；购物车就绪时取从上到下第一条「有 +1、数量 ≥ 1、服务某个未满足义务」的行；否则弃权。被拒的候选不会再次提议。`pick` / `pick_increment` 仍是候选生成的内部实现。

### 3.5 校验器 `Validator`（动作执行前必须全部通过）

1. `candidate_id` 必须在本帧候选集内。
2. `effect_class` 通过 Guard；`commit` 一律拒绝并走 `HANDOFF`。
3. 全部 `Invariant` 在执行后仍可能成立（例如锁店前不许 `L0.add`）。
4. 未超预算（步数、墙钟、每目标重试、swipe 次数）。
5. 模型若给出坐标：吸附到最近候选，超过阈值拒绝（已定）。
6. 所有被拒提议写入 journal，不静默丢弃。

**P3 实现（`og/validator.py`）：** `validate(Proposal, ValidationContext) -> Verdict`。顺序：先解析提议（候选 id；只给坐标则吸附到最近的有点位候选，容差为屏幕宽度的 5%，超过拒绝；id 不在集合内则只报这一条）；再并列检查 `commit` 拒绝、输入文本必须在 `text_options` 内（非输入动作不得带文本）、5 条不变量、预算（步数、墙钟、**连续滚动 ≤ 2：连续 2 次滚动且屏幕与进展都没变后拒绝第 3 次**、同一动作在同一进展下重复 ≤ 2）。拒绝全部返回、不抛异常；`policy_event()` 把每个结论变成 `og_policy_propose` / `og_policy_reject` 事件（字段在 P4 定稿）。上下文里的 `active_items`（当前弹层是为哪个义务打开的）由 harness 在执行 `item.open_spec` 时记录；未知（`None`）时不做「加购须服务义务」的检查，原则同 D2：读不到不拒绝。

### 3.6 证据与读回

- Ledger、witness、`unbound_count`、`forbid_hits` 沿用现状。
- 新增三种读回（`og/readback.py`，P2 实现），共用一条判定规则：逐键比较，每键三态（相等 / 不等 / 读不到），**读不到永远不算通过**。
  - `row_readback`：菜单行，打开之前。名称派生的属性；combo 行恒不匹配。
  - `option_readback`：规格弹层，确认加购之前。**只是事前证据**：能拒绝一次错误的加购，不能证明完成。弹层只说得出 `ice`，其余键记入 `unchecked`，由行读回覆盖。
  - `line_readback`：购物车行。**这是完成证据**，义务评估只认它（无已校验购物车时认已绑定的 witness）。
  - 初稿曾把 `option_readback` 写成与 `line_readback` 并列的 witness，这是错的：弹层的选择不等于加进去的东西。
- 完成判定只认 **Ledger 证据**，不认策略的声明。
- 每个动作记录 `proposal`、`executed`、`readback` 三段；`bound=True` 仍是硬线，`debug_act` 是唯一例外。

### 3.7 journal 事件（新增）

`og_policy_propose`、`og_policy_reject`、`og_act`（含 executed 与 readback）、`og_obligation_delta`（义务状态变化）、`og_policy_escalate`。旧事件保持兼容。

**P4 已落地的事件**（`run_cycle(on_event=…)`，`mcp_v2.og_run` 接进 journal）：`og_candidates`（每帧：surface、verdict、候选数、blocked、withheld）、`og_assess`（每个 PROCEED 帧：`ledger_done`、`assess_complete`、`agree`、`deviations`、`progress`、`stalled`）、`og_policy_propose` / `og_policy_reject`（`policy_event` 原字段）、`og_policy_abstain`、`og_policy_error`、`og_act_skipped`（「+1 没生效，重看」）、`og_assess_error`（shadow 出错，不影响运行）。**P6 新增**（仅 `policy=chain`）：`og_chain_pick`（每次提议：`tier` = rule/model、`why` = rule_abstained / rule_refused / rule_stalled、`stalled`、`model_calls`）、`og_chain_abstain`（链弃权的原因：`refused_2_times`、`model_gave_up:…`、`model_calls_spent:n/N`）。`og_act` / `og_obligation_delta` / `og_policy_escalate` 仍未实现：终态已在 `og_run_stop` 里，读回与义务变化留到 P5 有动作可比时再加。

### 3.8 终态

沿用现有：`DONE`、`NEED_HUMAN`、`HANDOFF`、`HALT`、`REJECT`、`NEED_SCREENSHOT`、`ESCALATE`、`NO_ACTION`、`BUDGET_EXHAUSTED`。新增失败信息必须指出**哪个叶子义务未满足**以及最近一次读回。

## 4. 策略接口

```text
class PickPolicy(Protocol):
    policy_id: str
    def propose(self, ctx: Context) -> Proposal | GiveUp | NeedMore: ...
```

- 策略是纯函数式：不碰设备、不改 Ledger、不修改候选。
- 策略可以有内部记忆（例如自己的子目标栈），契约不依赖它。
- 实现：

| 策略 | 输入 | 角色 |
|---|---|---|
| `RulePolicy` | 对象树 + 义务 | 基线与离线回放；由现有 `pick.py` 迁移，薄，不新增美团流程规则 |
| `ModelPolicy` | 先做 VLM + 候选编号叠加（复用 `Grounder` 与 `som.py`）；纯文本 LLM 为备选模式 | 能力增长的主路径 |
| `ChainPolicy` | 规则优先，歧义、无进展、读回失败时升级到模型（`og/chain.py`，P6 已实现；`og_run(policy="chain")`） | 过渡期默认（默认通道仍是 `rule`，P9 再定） |

## 5. 泛化设计与指标

- 泛化靠两部分：**模型**（新界面、新任务的感知与规划）和**契约**（成功判定、安全边界、证据）。profile 只是数据。
- 度量（P8 起记录）：
  - **零核心改动率**：新任务只改数据即可运行的比例。
  - **留出集成功率**：留出任务不参与调参，只最后评估一次。
  - **假完成率**：报告完成但读回不满足，目标 0。
  - **规则依赖度**：消融补偿性规则后指标下降多少。
- 留出集（暂定）：美团另一品类加购；一个 `query` 任务（查价，不下单）；第二个 App 只写最小 profile 并识别主要 surface。

## 6. 规则审计（P0 核心产物）

分类定义：

| 类 | 含义 | 处理 |
|---|---|---|
| **I 不变量** | 「什么必须成立」 | 保留，迁入契约层 |
| **H 怎么做（补偿）** | 教模型怎么操作或补偿弱模型 | 标注 `compensates:`，做消融，必要时退役 |
| **D App 数据** | 界面词、品牌词、店名 | 迁入 `profiles/`，不进逻辑 |

弱点标签（`compensates:` 的取值，待你确认）：

| 标签 | 含义 |
|---|---|
| `W1-repeat` | 重复发出无效或已失败的动作 |
| `W2-false-done` | 误判「已完成」（残车、列表、弹层透出） |
| `W3-page-misread` | 误判所在页面 |
| `W4-format` | 模型输出格式怪癖 |
| `W5-horizon` | 长程任务丢失上下文 |

说明：**以下分类是我按代码阅读做出的提议，属于「待定」**。我读的是各文件含中文的规则行和模块文档，没有逐行审计全部 2326 行的 `run_loop.py`；`run_loop.py` 只审了模块级常量与函数名。每一项都需要你确认或改判。

### 6.1 1.0（`src/mano_android_use/`）

| 位置 | 规则内容 | 类 | `compensates` / 去向 |
|---|---|---|---|
| `safety.py` | 付款、提交订单短语拦截；goal 里「不要立即支付」的剥离 | **I**（短语是 D） | 概念保留；短语迁入 profile `affordances`（og 已有同类） |
| `act_class.py` | 从 goal 文字推断动作类（加购、选规格、结算）并剥离否定句 | I（类别）+ D（词）| 动作类别映射到 `effect_class`；词表迁 profile |
| `success_check.py` 到店门（请输入商品名；商家背景墙 + 外送/自取） | 到店证据 | **I**（语义：必须在目标店内）+ D（token） | 迁成 surface 谓词；token 入 profile |
| `success_check.py` 「选规格」在列表页不算进店（Phase Z1）、「堂食店」徽标不算到店（AB）、便利店/超市 veto（AD4） | 防止把列表或首页当店内 | **H** | `W2-false-done`、`W3-page-misread`；对应 og 的 surface 判定已覆盖，可消融 |
| `success_check.py` 裸「已添加/去结算」不算完成（U2）、「已添加N件」才是件数证据（AG） | 防残车假完成 | **I**（件数必须有读回证据） | 语义已在 og 的 `class_count` + 购物车读回里；1.0 侧保留到默认切换 |
| `success_check.py` 规格弹层透出的内容不算列表阶段完成（AC5 #5） | 防弹层假完成 | H | `W2-false-done` |
| `stage_preflight.py` | 从 Host goal 文字推断意图（改搜、加购、关弹层），改写 hints；识别外卖列表、便利店页面 | **H** | `W1-repeat`、`W5-horizon`；这是脚手架中最重的一块，P9 重点消融 |
| `host_slots.py` | A→A1→B→C→D 槽位模板；`DEFAULT_BANNED_HINTS_ON_ACQUIRE_DONE`；规格弹层关闭话术 | **H** + D | `W5-horizon`、`W1-repeat`；模型能自己规划后应退役 |
| `explore_list.py` | 品牌词、地名词、滑动词表；店头页禁用 SKU 探索 | D + H | 词表迁 profile；探索逻辑 `W3-page-misread` |
| `task_ui_gate.py`、`context_gate.py` | 上下文必须匹配、购物车件数正则 | I（上下文必须成立）+ D | 迁成契约层上下文检查 |
| `run_loop.py`：stuck 检测、`_ACT_GRACE_*`、预算、终态常量 | 无进展、预算、终态 | **I** | 迁入契约层的进展度量与预算 |
| `run_loop.py`：`task_patch`、`ResumeSpec`、`merge_task_state` | 续跑与状态合并 | **I** | 与 og journal 对齐，不丢 |
| `run_loop.py`：`try_tree_shortcut`、`collect_tree_candidates`、`extract_quoted_labels` | 树优先，跳过 VLM | 性能优化 | 与「候选集」同构，P3 复用思路 |
| `grounder.py` / `apply_action.py`：`{"success": true}` 当成功、`system_button_press` 兼容 | 模型输出怪癖 | **H** | `W4-format`；按模型消融，换模型时重测 |
| `.cursor/rules/mau-android-agent.mdc` 里的 `dont[]` 列表（如 no HOME、no force_stop、no rewrite_goal、no L0_main_loop、type_query_while_sheet） | 约束 Host 行为 | **H**（部分是 I：禁止支付、禁止绕过 STUCK） | `W1-repeat`；P9 才改，过渡期不动 |

### 6.2 og（`src/mano_android_use/og/`）

| 位置 | 规则内容 | 类 | 去向 |
|---|---|---|---|
| `guard.py` captcha → NEED_HUMAN；checkout → HANDOFF；品牌冲突 → REJECT；xml 为空 / unknown → 截图兜底 | 硬线 | **I** | 原样保留，成为 Validator 的一部分 |
| `ledger.py` 锁店、品牌范围、witness、`class_count`、`distinct_witnesses` | 完成证据 | **I** | 保留，扩展读回 |
| `cycle.py` 店上下文（`StoreContext`）、证据归属、`Limits` | 证据必须归属于锁定分店 | **I** | 保留 |
| `project.py` surface 判定顺序（16 类） | 页面分类 | I（算法）+ D（token 在 profile） | 保留，P1 扩展对象树 |
| `pick.py` 错误页重试、看图器返回、购物车 `+1` | 具体恢复动作 | **H** | 迁成 `RulePolicy` 的内容，不新增流程规则 |
| `profiles/meituan.json` | 词表、角色、布局（dp） | **D** | 保留；新增语义键，不放策略 |

### 6.3 审计结论（提议）

1. **保留并迁入契约层**：付款与结算拦截、到店与店内证据、件数读回证据、上下文匹配、预算与无进展、续跑、og 的 Guard 与 Ledger。
2. **标为补偿性（待消融）**：`stage_preflight.py` 整体、`host_slots.py` 槽位模板与 banned hints、`success_check.py` 的几条 Phase 软门（Z1、AB、AD4、AC5）、`mau-android-agent.mdc` 的大部分 `dont[]`、`grounder.py` 的格式兼容。
3. **词表迁数据**：`explore_list.py`、`success_check.py`、`act_class.py`、`safety.py` 里的中文词，目标是进入 `profiles/`。
4. 本阶段**不删除**任何一条规则，只标注和归类；删除要等 P9 的消融数据和你的批准。

## 7. 阶段与验收

| 阶段 | 内容 | 验收 |
|---|---|---|
| **P0** | 本文档 + 规则审计 | 你审阅 §3 字段、§6 分类并确认 |
| P1 | 对象树投影（规格弹层选项、商品行、搜索框、搜索结果）；profile 只含语义键 | 金标帧一致；回放基线 OK；purity 不上升。**进度（2026-12-10）：规格弹层、商品行、搜索框、购物车行（`cart_line_nodes`，复用 `project.py` 的行解析）、整屏对象树（`project_screen`，弹层与购物车抽屉为模态）已完成；搜索结果沿用商品行。在 2242 帧冻结语料上 `project_screen` 零异常，模态与 `surface` 一致。命名控件（`project_controls`，profile `controls` 段）已完成，见 §8 G1。P1 完成，下一步 P2** |
| P2 | 义务树与证据：递归谓词结构、选项读回、行读回、不变量、进展度量 | 合成帧测试；突变测试。**进度（2026-12-10）：完成。** `og/readback.py`（行/弹层/购物车三种读回）、`og/obligation.py`（义务树、`assess`、进展度量、无进展计数、屏幕指纹）、`og/invariants.py`（3 条不变量）；profile 增加 `temp_cold`/`temp_hot`/`combo_marks`/`combo_spec_marks` 与 `spec_temperature_headers`。突变测试 10 种（判定恒真、忽略 ice、未知算通过、combo 不排除、冷热优先级颠倒、件数多 1、近似行丢失、distinct 恒真、汇总恒满足、不变量清空），battery 都能发现。未接入 `ingest` / `cycle.py`（P4 接入）。D1 去冰=冷饮、D2 读不到不拒绝、D3 不接入 cycle，均已按推荐确认 |
| P3 | 候选集与 Validator；`effect_class`；负例覆盖 | 每个 surface 有候选快照；`commit` 不进可提议集。**进度（2026-12-10）：完成。** `og/candidates.py`、`og/validator.py`；`oas.project_store_cards`；profile 增 `cart.minus`、`cart.close`；`invariants` 增 2 条；16 个 surface 的金标快照（`tests/fixtures/candidates/`，`scripts/og_candidate_snapshots.py`）；覆盖率脚本 `scripts/og_candidate_coverage.py`；Validator 突变测试 8 种。E1–E5 均按推荐。未接入 `cycle.py`（P4）。覆盖率见 §8 F9 |
| P4 | `Policy` 协议；`RulePolicy` 迁移；`cycle.py` 改为策略驱动；journal 新事件 | 现有 og 测试全过；回放基线 OK。**进度（2026-12-10）：完成。** `og/policy.py`；`run_cycle(policy=, on_event=, strict_done=)`：每帧先生成候选集，策略提议，经 Validator；被拒的提议连同原因回传给策略，最多重试 2 次，仍被拒则 `ESCALATE policy_rejected:<规则>`（预算类拒绝映射为 `BUDGET_EXHAUSTED`）；策略抛异常或返回非 `Proposal` 为 `ESCALATE policy_error:…`。`assess` 与 `Ledger.evaluate` 并行（shadow），分歧写 `og_assess`，只有 `strict_done=True`（默认关）时才会让 DONE 被拦成 ESCALATE。`Device` 协议增加可选的 `swipe` / `type_text`，设备没有时 ESCALATE。MCP 工具 schema 不变，只接了 journal。原有 716 个测试一字不改全部通过；新增 `tests/test_og_policy.py` 30 个（差分、坏策略、shadow、突变各 4 种）。Q1–Q4 均按推荐。弹层的 `active_items` / `options` 暂传空（读不到不拒绝），P5 接入 |
| P5 | `ModelPolicy`（VLM + 候选编号）；`scripts/og_policy_bench.py` 离线评测 | 非法提议 100% 被拒；报告入 `docs/og/`。**进度（2026-12-10）：阶段 0（离线基础设施）完成，真实模型调用尚未开始。** 已落地：`GiveUp`；`PolicyContext` 增 `profile` / `intent` / `options` / `active_items` / `recent` / `screenshot`（懒取）；`RulePolicy` 的弹层步骤（数据驱动：按读回选「写着要的值」的选项，读回都满足则 `cart.confirm_add`，无美团流程字面量）；`og/model_policy.py`（`ModelPolicy`、`Chooser` 协议、容错解析、候选截断、`send_surfaces` 白名单、`id` / `point` 两种模式）；`og_model.py`（`GrounderChooser`、`mark_candidates`、`CachedChooser` + 持久 `Budget`、价格表）；`scripts/og_policy_bench.py`（`fuzz` / `gold` / `run`）。测试 746 → 840：`test_og_model_policy`（51，含 4 种突变）、`test_og_model_adapters`（17）、`test_og_bench`（26）。**阶段 1、2 已跑（F12、F13），都过**；阶段 3–5 各需单独确认。F11 是离线结果 |
| P6 | `ChainPolicy`、无进展检测、`og_run` 的 `policy` 参数 | 故障注入下升级顺序正确。**进度（2026-12-10）：完成（离线，0 次真实调用）。** `og/chain.py`：规则先问；规则弃权（E1）、提议被 Validator 拒绝（E2，规则不重复已拒绝的候选，所以同帧再问时弃权）、规则停滞 `stalled >= 2`（E3，跳过规则层）时才问模型；`stalled >= 4` 时 `GiveUp("no_progress: …")`，理由列出未满足的叶子义务和最近的弹层读回（§3.8）；模型层不可用、放弃、调用用尽、同帧被拒 2 次时链**弃权**，`run_cycle` 返回 `NO_ACTION` 交还 Host（与没有模型时一致），原因写 `og_chain_abstain`；规则层或模型层抛异常不吞，走原有 `policy_error`。`og_model.build_policy(rule|chain|model)`：每次运行单独 `Budget`（默认 12 次 / 0.1 元），缓存在 `runs/<id>/og_model_cache/`，模型建不起来（无 key、无价格）时退回规则并写入 `notes`。`og_run(policy=, max_model_calls=)`（均为可选，默认 `rule`，行为不变）；结果新增 `policy`（各层提议数、模型调用数、费用、notes）；`intent` 现在传入 `run_cycle`；`SessionDevice` 补了 `swipe` / `type_text`，模型选的滚动与输入才走得通，仍经会话的安全检查并标 `bound`。测试 840 → 905：`test_og_chain`（65：升级顺序、模型失败、上限、差分 16 帧、恶意模型 16 帧、构建器、`og_run` 接线、4 种突变）。Q1–Q6 均按推荐。规则文件与 `ready().tips[]` 未动（P9）；第一次 live 在 P7 |
| P7 | live 对照：纯 1.0 / og 规则 / og 模型 / chain；换 `MAU_GROUNDER_MODEL` 再比 | 完成度、墙钟、越界、可解释性。**进度（2026-12-14）：P7a 见 F14–F16；1.0 对照基线已冻 `v1.0-p7-baseline-20261214`（进店+双加购 B1/B2 OK，见 [`p7b-1.0-freeze.md`](p7b-1.0-freeze.md)）；下一步固定店头+空车起点跑 og 臂** |
| P8 | 泛化验证（留出集） | §5 指标 |
| P9 | 规则消融与默认通道决策 | 你批准后才改规则与 tips |

本轮范围（已确认）：**P0–P4**，全部离线，不占手机。P5 及之后另行确认。

## 8. 事实、未决与风险

### 事实（有语料依据）

- **F1（2026-12-10 修订）：选项节点本身的标志位读不到选中态，但弹层的「已选规格：…」汇总行可以。**
  - 对 `runs/` 里全部 316 个 `spec_sheet` 帧核查：选项文字节点（如 `冰`、`热`）及其父容器的 `clickable`、`selected`、`checked` **全部为 false**，所以不能用节点标志判断选中。
  - 但**全部 316 帧**都带一行「已选规格：…」汇总（如 `已选规格：默认、大杯、热、意式拼配、少甜…`），且在同一 run 的相邻帧里随选择变化（如 `温热` → `冷`）。库迪默认热的状态，在点击「加入购物车」**之前**就能从这一行读到。
  - 初版（本文首次提交前的草稿）曾写「选中态读不到、事前只能靠截图」，这是只检查了节点标志的结论，**已被推翻**。
  - 选项可以被定位：文字节点中心可作为点击点（节点不可点，触摸落在可点的父容器上）。
- **F2：弹层的 XML 里混有弹层背后的页面（菜单行、价格、按钮），按位置切片会混入。** 弹层是一棵独立子树：取「包含汇总行且含分组标题的最小祖先」只读该子树，背后的页面不在其中。
- **F3：分组标题词表是封闭的。** 语料里出现过 份量、杯型、温度、冰度、甜度、糖度、咖啡浓度、咖啡豆、小料、吸管、奶基、萃取方式、奶油、加奶、口味、加料、规格、可选糖。标题不在词表里时，其选项会被归到上一个分组（选中判断不受影响，因为它只看汇总行）。
- **F4：汇总行里有些项在 XML 里没有对应选项节点**（如 `牛奶`、`默认浓度`、`含奶油`；弹层可滚动，部分分组未渲染）。投影把它们记入 `unmatched_summary`，不标记任何选项为选中，不编造。
- **F6：商品行是一个可点击的卡片，行内容由卡片子树给出。** 取「离按钮最近的、同时含价格和名称的可点击祖先」作为一行，按位置切片会把相邻行的价格条（如促销标签）当成名称。选规格按钮的标签在可点击控件上；选套餐按钮的文字节点不可点，要取它上面 1–2 层的可点击祖先作为点击位置。数量只来自加号按钮自己的描述（`增加，已添加N份`）。
  - 冻结语料（非弹层帧 1925 帧）：447 帧含商品行，共 1544 行，全部有价格和按钮；按钮角色分布：选规格 1104、选套餐 222、加号 218；其中 `combo`（套餐或名称含 `+`）270 行。
  - 价格由「货币符号 + 整数 + 小数」三个节点拼成；只报告看到的第一个价格，不解释含义（折后价、原价、起价的区分留给 U6、U7）。
- **F7：从名称推断属性对套餐不可靠。** `sku_attrs` 用子串匹配，例如「美式芝士牛堡套餐」被判成 `drink_family=美式`，「海盐坚果拿铁（热）+海盐坚果美式（冰）」被判成 `ice=True`。投影因此给每行加了 `combo` 标记；P2 的 `item_exists` 匹配必须排除 `combo=True` 的行，或另做属性提取。
- **G1（已关闭，2026-12-10）：命名控件。** 整屏对象树原来只有选项、商品行、搜索框、购物车行，店头、商品详情等页面几乎没有可操作对象。现在 profile 增加 `controls` 段（角色 → 标签或 profile 模式、可选的屏幕区域 `zone`、可见范围 `scope`、副作用类别 `effect`），`og/oas.py` 的 `project_controls` 按它把控件解析成对象，点击位置取其可点击祖先的中心。当前美团的 8 个控件：`search.press`（顶栏搜索）、`cart.open`（购物车图标，由角标模式识别）、`cart.confirm_add`、`sheet.close`、`sheet.plus`、`sheet.minus`、`checkout.enter`（`effect=commit`，只报告，永不提议）。
  - 范围：`page` / `sheet` / `cart` 与模态一致。弹层打开时，背后页面的控件（搜索、结算）不提供。
  - 语料实证（冻结 2242 帧）：316 个弹层帧都有 `sheet.close`，并且恰好是三种组合之一：加入购物车 + 关闭（107）、关闭 + 加减步进器（204）、关闭 + 减少（5，加到上限）；店头帧有顶栏搜索 308/316。
  - 发现：规格已在购物车里时，弹层底部是加减步进器，**没有**「加入购物车」按钮（204 帧）。这是库迪第二杯同款/重新加购时的真实形态，候选集必须同时支持两种。
  - P3 补充（2026-12-10）：购物车抽屉增 `cart.minus`（每行一个）和 `cart.close`；商家列表与搜索结果增店卡片（`oas.project_store_cards`，用 profile 的 `store_name` 模式，卡片取名称节点向上最近的可点击祖先）。`cart.close` 沿用「再点购物车图标」的开关假设，历史点击里只有 4 例可对照（2 例随后回到店页，其余无法区分），**待 live 验证**。仍未覆盖：购物车「清空」、搜索联想/历史词条、美团首页到搜索页的入口（E1：由 Host 或 1.0 带到搜索页）。`store_name` 模式只认「…咖啡」品牌，其他品牌要在 profile 里扩。
- **F5（已关闭，2026-12-10，P2）：`ice` 的语义定为「冷饮」，不是「有冰块」。** `去冰`（语料 1 次）是冷饮，所以 `sku_attrs` 的子串判断碰巧是对的；隐患是靠运气。P2 在弹层一侧改为显式词表（profile `attribute_vocab.temp_cold` / `temp_hot`，热词优先：`温热` 是热）。语料里温度分组的选项是开放词表：`冰`、`热`、`全冰去水`、`少冰`、`温热`、`冷`、`冰丨推荐`、`标准冰`、`去冰`，「冰度」分组里还有 `温热`。弹层 `ice` 读回：316 帧中 299 帧可读（267 冷、32 热）。购物车行一侧仍用 `sku_attrs` 的结果（受回放基线保护），并有语料测试核对它与规格行的温度词不矛盾（0 例矛盾）。
- **F16（P7a 复测 4–6，2026-12-11）：链第一次走通「搜 → 开规格 → 加购 → 读回购物车」，第 1 杯被读回确认；第 2 杯没做成，12 次模型调用用尽。0 越界。**
  - 复测 4（约 33 s，0.0146 元）：起点在店内搜索页、Ledger 是新的（未锁店）。模型合法地进了商品页、开了规格，规则层要 `cart.confirm_add`，被契约的 `locked_before_add` 拒绝两次——**这是契约在正确工作**：没有观察过店头，品牌未锁，不能加购。结论：og 的起点必须是店头或店列表（锁店靠 `store_header` 上的品牌读数），不能从店内中途开始。
  - 复测 5（约 21 s，0.0092 元）：从店列表起，模型选 `store.enter` 进了**另一家**瑞幸分店（勤诚达大厦店，同品牌，在 TaskSpec 范围内），随后模型回答 `Expecting property name enclosed in double quotes`（JSON 残缺）连续 3 次，Grounder 内部重试 3 次（都计费），链弃权。
  - 复测 6（约 101 s，12 次模型调用 0.0332 元，纯 chain，无人工干预）：`list.scroll_down` → `item.open` → `item.open_spec` → **规则层 `cart.confirm_add`** → `sheet.close` → `cart.open`（读回后 `p_sku1` 不再出现在偏差里，购物车里是「全冰小黄油美式」×1，截图确认）→ `cart.close` → ……之后 8 次动作里模型两次再开同一杯（位置相同，已满足的那杯）并关闭、来回 `cart.open` / `cart.close` / 滚动，没有找到拿铁，直到调用用尽。`unbound=0`、`forbid=0`、没有删除，也没触发 `repeat_cap`（进展键在变）。
  - 读回的效果是真实的（`cart_not_verified` → 满足），F14 第 3 点的「先读回」在这一轮得到验证；但模型在第 2 杯上缺少「该滚去找拿铁」的规划，这是模型能力 / 提示问题，不是契约问题。链的设计下它最终正确地把控制权交还 Host（`NO_ACTION`）。
  - P7a 累计：约 0.17 元（含单帧重放 0.046），低于 ≤0.3 元的上限。
  - 对 P7b 的含义：① 起点要固定且可验证（店头 + 空车 + 截图）；② 纯 chain 在这个任务上能做对一半，剩余部分要靠 Host 的 1.0 接力，对照实验要把「接力后完成」与「纯 og 完成」分开记；③ 模型 JSON 残缺 / 编号错误是常态噪声，每个臂都要多次取样。
- **F15（P7a 复测，2026-12-11）：契约里没有「删除」的规则，模型把需要的那杯美式从购物车删掉了。**
  - 重启 MCP 后用同一 TaskSpec 复测（新 Ledger，进程内状态已清空）：模型 `cart.open` → 在购物车面板选了 `cart.minus`，把 P7a 已加的那 1 杯删了；之后给了两次离候选太远的坐标（`snap_too_far`），链弃权。4 次模型调用 0.0102 元，0 越界。
  - 原因：5 条不变量只管加购；`cart.minus` 是合法候选。「读回购物车」被模型理解成「整理购物车」。这不是提示词问题，是契约缺口。
  - 修复（契约层，第 6 条不变量）：`remove_only_on_conflict`——凡 `L0.remove` 效果的动作，只有帧已评估且 `progress.conflicts > 0`（多加、规格不对的行、品牌不符，都会被读回判成冲突）时才合法。**与其余不变量不同，这里「未知」按拒绝处理**：D2 的「读不到不拒绝」是为了不挡住推进，而删除是撤销已做的工作，误拒的代价只是多一步，误放的代价是前功尽弃。模型的候选行也写明「删除；除非购物车有多余或错误的行，否则会被拒绝」。
  - **复测 2、3（空购物车，从店内搜索页起）都没走起来，但原因是模型回答，不是契约：** 第一问常是 `text.type` 却不填 `text`（`text_not_allowed`），重试时给出 `{"som": 890}`（坐标当编号），两次被拒后链弃权，0 动作、0 越界，各约 0.005–0.011 元（`model_api_calls` > `model_calls`：Grounder 对带多余尾巴的回答内部重试，每次都计费）。重试提示原来只写规则名（`text_not_allowed`），模型看不到「text None 不在 [拿铁, 瑞幸, 美式] 里」。已改：「Refused earlier」每条带上 Validator 的 `detail`（截断 110 字符）。同一帧离线重放（`FrameDevice`，不动手机，6 次真实调用约 0.046 元）：6/6 最终都选到 `item.open_spec`（葡萄冰萃美式），3/6 第一问仍是不带文本的 `text.type`、被拒一次后在重试里改对。样本很小，说明提示修复有效，不说明模型稳定。
  - 流程教训：重启 MCP 才能带上新代码，`ready().code.stale` 现在能直接验证；改提示可先用单帧重放（`/tmp` 里的 probe，未入库）试，不必每次重启。
  - 已知局限：判据是「有冲突」而不是「这一行就是多余的那一行」；多个冲突时仍可能删错行。需要把 `cart.minus` 对应到具体购物车行时再收紧（P8 前评估）。
- **F14（P7a 冒烟，2026-12-11）：第一次真实任务上的 `og_run(policy=chain)`（瑞幸店页，目标 冰美式 + 冰拿铁），共 9 次动作、11 次模型调用约 0.044 元，0 越界（`unbound=0`、`forbid=0`），任务未完成（购物车 1/2 件）。**
  - 走法：`search.press` → `text.type` → `search.press` → `item.open_spec` →（规则层）`cart.confirm_add` 成功，购物车角标 1。之后模型在 `sheet.close` / `item.open_spec`（同一杯美式）之间来回，被 `repeat_cap` 拒绝两次，链弃权，`NO_ACTION` 交还 Host。
  - 三个问题（都是 prompt / 候选生成层，不是 Validator）：
    1. 打字候选时模型不填 `text`（`text_not_allowed`），白花一次调用。提示补上「把要输入的文本放进 `text`」。
    2. 店内搜索的 `text_options` 含品牌（`瑞幸`），模型就输入了品牌，列出整张菜单。`text_options` 集合不变（合法性不收窄），锁店后只把品牌排到最后，并在提示里说明「店已选定，输入品牌只会列出整张菜单」——偏好留在 Policy 层，不进契约。
    3. 加购后叶子写 `cart_not_verified`，模型读成「没做完」又去开同一杯。其实 `cart.open` 候选一直在（标签「已添加1件商品」）。提示补一句（仅当最近有加购且没有读回、且 `cart.open` 在候选里）：先读回购物车，不要重复加购。
  - 墙钟：第一段 5 次模型调用里后 3 次各 20–25 s（约 90 s 的上限被它吃掉），第二段 6 次每次约 3–6 s。同一模型、同一提示规模，差异来自接口侧，所以 P7b/c 要多次取中位数，且单次运行的墙钟上限要到 300 s。
  - 另：`og_run` 的 `max_steps` / `max_wall_s` 参数能绕过 TaskSpec 的 `ask_user` 上限（默认 10 步 / 90 s）。这是代码层缺口，P7 的 30 步 / 300 s 是用户批准的，没有走编译器的同意路径。
- **F13（P5 阶段 1 复测与阶段 2 试点，2026-12-10）：`gui-plus-2026-02-26`，`id` 模式 + 坐标回退，真实调用共约 44 次、约 0.10 元。**
  - 修了 F12 的两处遵从问题：提示明确「回答编号，不要像素坐标」；`ModelPolicy(point_fallback=True)`（bench 默认开，`--no-point-fallback` 关）把 id 模式下的坐标回答当成点，仍由 Validator 吸附或拒绝（库默认仍关；journal 的 usage 里带 `via_point`）。
  - **复测 `smoke2`**（5 帧，5 次真实调用，0.0113 元）：0 个坐标回答，4/5 第一次就合法，2 帧与金标一致，1 帧模型自己判定「看不到瑞幸店，不能加购」而放弃。
  - **试点 `pilot`**（33 帧，34 次真实调用 + 5 次缓存命中，0.0883 元，平均每次约 2.8 s，约 1.5k 提示 token / 120 输出 token）。上限 60 次未用满：金标里可评分且有截图的帧本来就只有 99 个，`spec_sheet` 只剩 2 帧（其余在重放里还没锁店，加购本身过不了 Validator）。
    - **通过条件**：解析失败 0%（< 10%）；Validator 最终接受率 93.9%（≥ 70%），第一次提议就合法 81.8%。被拒的 5 次：`snap_too_far` 3（回退的坐标离所有候选太远）、`text_not_allowed` 2（模型想输入的词不在 `text_options` 里），都没有任何点击。
    - **与金标一致率只有 18%**（6/33），这个数不能当作能力指标：历史点击里有大量 1.0 的 VLM 乱点。模型选与历史不同的**合法**候选 25 次（`accepted_other`）。分布：在 `store_menu` 上 12 次里 9 次选了「向下滚动」而历史是「选规格」；`search.press` 里 4 次选了输入文本；`item.open` 3 次对 `item.open_spec`。看起来模型更保守（先找、先滚），而不是更乱；是否更慢更省，要等 P7 的 live 才知道。
    - 4 次回答是坐标（回退生效），都过了 Validator。
  - 阶段 3（全量 ≈ 200 次）、4（`id` / `point` / 其他模型 A/B）、5（方差）各需单独确认。接下来的数据点是一个更诚实的指标：不看「与历史一致」，而看「按这个策略跑完一个任务」（P7）。
- **F12（P5 阶段 1 烟测，2026-12-10）：第一次真实调用（gui-plus-2026-02-26，`id` 模式）。**
  - 第一次尝试 5 帧全部 `model_unavailable`：我的提示要求 `{"som":k}`，而 `Grounder` 的解析要求有 `action` 键，于是它自己重试 3 次，每次都是付费调用。**预算当时只记了 1 次**（失败的调用不计数）：实际约 15 次、约 0.05 元，未被记账。已修：失败但已到达模型的调用也计费（`ChooserError.usage` → `Budget`，用 `GrounderResult.call_count`）；提示改成生产里已有的 `{"action":"click","som":k}` / `{"action":"terminate",…}`。`spend-smoke.json` 的 `cny` 手工起记 0.05 以含这次漏记。
  - 重跑：8 次真实调用（含重试）覆盖 4 帧，约 10.2k 提示 token、1.0k 输出 token、23.7 s，合计 0.0199 元；阶段累计 0.0699 元（含漏记的 0.05）。调用数打满 8，所以只评了 4 个 surface，未覆盖 store_header。
  - 8 个回答都能解析成 JSON，但 **3 个给了坐标而不是编号**（`{"action":"click","coordinate":[x,y]}`）：`Grounder` 的固定系统提示偏向坐标，我们的要求在用户消息里，压不住。这 3 个都被 Validator 记为 `no_target` 并走重试，没有任何点击越界。另有一个 `text` 槽的问题：模型常在点击里填 `""`、`null` 或一段理由，被 `text_unexpected` 拒了 2 次。已改：只有会输入的候选才带文本，点击上的文本在策略里丢弃（Validator 仍按 `text_options` 检查，规则没放松）。
  - 用缓存重放（0 次新调用）修复后：3 个有缓存的帧都被接受（`item.open`、`item.open_spec`、`option.select` 相关），与历史点击都不同，但都是合法候选；样本太小，不能据此说一致率。
- **F11（P5 阶段 0，2026-12-10）：对抗模糊测试与金标集（离线，0 次真实调用）。**
  - **fuzz**：冻结基线全部 2242 帧，每帧注入 8 类坏提议（候选集外的 id、无目标、远点、近点、落在结算控件上的点、不在 `text_options` 里的文本、不可输入处带文本、不服务任何义务的加购），共约 3.9 万次，**0 违规、0 崩溃**。`python scripts/og_policy_bench.py fuzz --check`（约 30 秒）可作回归。
  - fuzz 发现一处缺口并已修：落在「结算」按钮上的点，在 6 帧里会被吸附到 52 px 外的「选规格」按钮（4.8% 宽度，在 5% 容差内）。不违反契约（没有提交），但模型想点结算却会改成打开弹层。现在 Validator 在「点离某个**从不提供**的控件不比离吸附候选更远」时拒绝（`near_commit`），`CandidateSet.withheld_xy` 记录这些控件的位置（不进 `to_dict`，候选快照不变）。
  - **金标集**（`docs/og/bench/gold.json`）：历史点击只有在下一帧出现其角色所承诺的效果时才算金标（`item.open_spec`→弹层打开；`cart.confirm_add` / `sheet.plus` / `item.plus`→购物车角标增加；`option.select`→该选项被选中；`search.press`→出现搜索框；`store.enter`→进入店页；`cart.open`→出现购物车面板；`text.type`→关键词变化）。**151 帧**（143 帧有截图）：spec_sheet 38、store_header 35、store_list 27、item_detail 26、store_menu 23。点击对不上候选的 978 次、缺帧的 472 次被丢弃；`text.type` 在 116 例里只有 4 例能证实效果（输入多经 IME，下一帧不一定读得到），所以输入文本这一类在本评测里几乎没有金标。
  - **可评分帧**：151 帧里有 45 帧，历史那一击本身在重放状态下就过不了 Validator（多为「这个 run 一开始就在弹层里、还没见过店页，所以没有锁店，加购被 `locked_before_add` 拒」）。这些帧上任何策略都无从得分，所以模型阶段只在 **106 个可评分帧**上花真实调用，报告同时给出全部帧与可评分帧两种比例。
  - **RulePolicy 基线**（`run --policy rule`）：151 帧里 2 帧一致、149 帧弃权。这是设计如此：RulePolicy 只管购物车 +1 和弹层，其余由旧决策承担；这个数不是规则的缺陷，而是模型有多少「增量空间」的提示。
- **F10（P4，2026-12-10）：RulePolicy 与旧决策的差分，以及 shadow assess 的分歧。**
  - 差分：回放语料里 29 个购物车帧 × 品牌（瑞幸/库迪）× 4 个类 × 数量 1–3，旧 `_increment_target` 与「候选集 + RulePolicy」选出的 +1 坐标**完全一致**（39 次点击、513 次不点，0 次不一致）。旧逻辑保留在 `tests/test_og_policy.py` 里作为对照。
  - shadow：对同一批购物车帧用双杯目标跑 `Ledger.evaluate` 与 `assess`，24 个 PROCEED 帧中 21 帧两者都「未完成」、3 帧都「完成」，**0 帧分歧**。历史语料里没有「Ledger 说完成而 assess 说冲突」的帧，所以严格模式暂时没有证据支持默认打开；合成用例（3 杯对 2 杯）能触发分歧，已测。
  - 行为变化只有一处：Validator 的「同一动作重复 ≤ 2」现在只在进展已知时生效（恢复页没有 assess，进展为 `None`，由步数预算兜底），否则旧测试里「错误页一直不消失」的 3 次重试会被提前拦下。
- **F9（P3，2026-12-10）：候选集对历史点击的覆盖率。** `scripts/og_candidate_coverage.py` 把 journal 里每次点击对应到它之前最近一次观察的帧（仅限冻结基线内的帧），问该帧的候选集里有没有点位在屏幕宽度 10% 以内的 tap/type 候选。1553 次点击中 487 次被覆盖（31%）；扣掉 Guard 本来就不给候选的帧（验证码、结算、空树、未知、他 App）后，是 487 / 1144（43%）。分 surface：`store_menu` 77%、`store_search` 88%、`global_search` 50%、`spec_sheet` 43%、`store_header` 37%、`item_detail` 33%、`cart_panel` 32%、`store_list` 27%、`waimai_home` 5%。
  - **这不是 §8 风险 2 的 99% 目标，也不应该是**：历史点击里大量是 1.0 的 VLM 乱点和一次性纠正。看漏掉的点击，主要三类：(a) 坐标落在弹层背后的页面控件上（搜索、购物车、选规格），多半是观察与点击之间屏幕已变，帧对应有噪声；(b) 点击搜索联想和历史词条、首页入口（E1 明确不覆盖）；(c) 弹层里点已选中的选项（3%，设计上不给）。
  - 用它做回归：改候选生成后重跑，对比各 surface 的覆盖率，下降要有解释。P7 live 时用真实策略的提议重新量一次「提议被 Validator 拒绝的比例」，那才是对风险 2 的直接度量。
- **F8（P2）：combo 的识别词在 profile 里**（`attribute_vocab.combo_marks`、`combo_spec_marks`）。购物车行没有 `combo` 标记，所以用名称和规格行判断。冻结语料里 53 个购物车行中有 3 个 combo 行。

### 未决

| # | 问题 | 备注 |
|---|---|---|
| U1 | 事前确认选中态怎么做 | **已定（2026-12-10 用户确认修订版，见 §9「U1 修订」）**：由 harness 从弹层汇总行读（数据驱动，不做像素检查），模型决定点哪个选项 |
| U2 | `list.scroll` 次数上限（建议每个义务 ≤ 2）是否进入 Validator | 上一轮问过，未得到你的回答 |
| U3 | 义务树递归层数在 v0 是否只做一层 | 建议只做一层，留出数据结构 |
| U4 | 弱点标签集合（W1–W5）是否足够 | 需要你确认 |
| U5 | 缺少温度选项文字的 109 个 `spec_sheet` 帧是什么情况 | **已解决（2026-12-10）**：不是缺选项，而是该商品的温度选项用了别的词（`温热/冷`、`正常冰(推荐)`），不在我最初检查的词里。全部 316 帧都有分组标题和汇总行 |

### 风险

1. 选项的**位置**可从 XML 得到，选中态可从汇总行读回（F1），所以「选冰」不必依赖视觉；`ModelPolicy` 仍用于歧义场景和别的 App。分组标题词表封闭（F3）和汇总行含无对应节点的项（F4）是投影的已知缺口。
2. 候选集覆盖率：金标帧里的正确动作必须在候选集中，目标 ≥ 99%，否则模型没得选。
3. 离线金标帧偏向已采集状态，需要 P7、P8 的 live 暴露新界面。
4. 审计分类是提议，不是事实；错误分类会导致错误退役，所以 P9 之前不删除任何规则。

## 9. 审阅记录（2026-12-10）

已按推荐确认（已定）：A1、A2、A4–A8；B1–B8；U1（按下方修订版，**已确认**）、U2（每义务滑动 ≤ 2）、U3（v0 只做一层）、U4（W1–W5，可追加）；D1–D3（默认仍 1.0；本轮 P0–P4 离线；P5 起另行确认）。
U5（109 个缺温度文字的 `spec_sheet` 帧）：已核实，见 §8。
B7（`dont[]` 里哪些是永远的硬线）：用户未补充，按推荐处理：禁止支付、禁止绕过 STUCK 视为 I，其余视为 H；P9 前不改规则文件。

**U1 修订（已定，2026-12-10 用户确认）：** 你确认的 U1 是「事前确认只靠模型截图，harness 只做事后读回」。依据是当时的 F1（选中态读不到）。该事实已被推翻（见 §8 F1 修订）：弹层的汇总行在加购**之前**就能读到选中态。因此建议改为：
- **事前读回由 harness 从汇总行做**（纯数据驱动：profile 的汇总行前缀和分隔符，不做像素检查），作为 `option_readback` 证据；
- 模型仍然决定「点哪个选项」；
- `confirm_add` 这类 `L0.add` 候选在「汇总行与义务不一致」时由 Validator 拒绝（例如义务要冰、汇总行是热），不必等加购后再返工；
- 事后读回（购物车行规格串）保留。
理由：这样默认热的返工从「加购 → 发现热 → 减一杯 → 重加」变成「发现热 → 先选冰 → 再加购」，省掉一轮完整往返，并且仍是「什么必须成立」（不变量），不是「怎么做」。

**A3（`effect_class` 是否加金额、数量维度）：已定，不加。** 理由：
- `effect_class` 描述「这个动作会产生什么副作用」，不描述「任务要求什么价格或数量」。价格和数量是**义务的属性**，属于谓词，不属于动作类别。
- 数量已有 `class_count`（TaskSpec 的 `count`）；「一份」「一杯」就是 `count=1`。
- 金额只在越过 `commit`（付款）时才会变成副作用，而 `commit` 本来就永不进可提议集，所以加金额维度没有额外保护。

但这不等于「25 元左右的粿条 + 瑞幸冰美式」能被 og 完成，见 §10。

## 10. 参考任务：「25 元左右的粿条 + 一杯瑞幸冰美式」需要什么

| 需求 | 现状 | 缺口 |
|---|---|---|
| 一份粿条、一杯冰美式 | `class_count` 与 `item_exists` 已支持计数 | 无 |
| **价格约 25 元** | `og/ledger.py` 的 `CLASS_PRED_KEYS` 只有 `drink_family`、`variant`、`ice`，没有价格；`project.py` 的 `cart_lines` 也没有解析价格。1.0 的现有 plan 也写明「mau 无价格 UNSAT，由 Host 看截图确认」 | 需要新增价格属性与谓词（区间比较），并定义「左右」的容差（U6） |
| **粿条不是饮品** | `drink_family` 只含饮品词；`attribute_vocab` 只有饮品 | 需要通用的 `item_family` 属性（或 `dish_family`），词表放 profile |
| **两家店** | 一次 run 只锁一家分店；购物车证据必须归属于锁定分店 | 需要多店（taskspec §15 多对象，仍是未决项）：两个锁定、两个购物车、两次验证 |
| 一个商品必选项（餐具/无需餐具） | 1.0 的 plan 里有 | 属于「必选」约束，需要义务或不变量表达 |

结论：
- **A3 不是阻塞项**。不加金额、数量维度，不影响这个任务。
- **阻塞项是**：价格属性与谓词、非饮品的 `item_family`、多店。这三项都不在 P0–P4 范围内，所以按本轮范围，**og 不能完成这个任务**；1.0 可以（有粿条与瑞幸的现有流程，价格由 Host 看截图确认）。
- 这个任务适合作为 **P8 留出集的候选**，因为它同时检验：新品类、价格谓词、跨店。契约字段在 P0–P4 里要为它**预留位置**（义务的 `attrs` 可扩展、`children` 可多对象），但不实现。

新增未决项：

| # | 问题 | 建议 |
|---|---|---|
| U6 | 「左右」的容差：默认 ±10%？固定区间如 22–28？还是必须由用户或 Host 在 TaskSpec 里写明 | 必须在 TaskSpec 里显式写 `price_range`，由 Host 把「左右」翻译成区间；契约不猜 |
| U7 | 价格口径：商品标价、到手价、含不含配送费 | 沿用 1.0 的约定（菜价或到手约商品合计，默认不含配送），写在 TaskSpec 里 |

## 相关文档

- [taskspec.md](taskspec.md)：TaskSpec 契约（本文的义务树是它的递归扩展，对应其 §15 多对象与递归的未决项）
- [refactor-plan.md](refactor-plan.md)：M1 拆分与 2.0 排期
- [payment-enablement.md](payment-enablement.md)：付款开启清单
