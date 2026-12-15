# Recipe: 美团外卖加购（GoalCard / plan）

Host TaskState for「点饮品/粿条进购物车、停支付前」— mau 不写死美团状态机；差异只在 plan
数据。配对：[`../examples/plans/meituan-lemon-tea-cart.json`](../examples/plans/meituan-lemon-tea-cart.json)、
[`../examples/plans/meituan-dual-drink-cart.json`](../examples/plans/meituan-dual-drink-cart.json)、
[`../examples/plans/meituan-guotiao-under25-cart.json`](../examples/plans/meituan-guotiao-under25-cart.json)。

## DONE 证据（M4 / Phase U 世界态门禁）

**记忆管接着干；门禁管算不算干完。** 假 GOAL 常来自「搜页/菜单只见品名」或「残车 chrome」。

| 规则 | 生产要求 |
|------|----------|
| 终态 stage | **`labels_all` 含世界态**：单杯 `去结算`+`已添加`；**双杯**必须 `去结算`+`已添加2件`；**粿条** `去结算`+`粿条`（+ 件数/已添加） |
| 品名 | 用 **`labels_any`/`labels_all`** 表达目标 SKU（柠檬茶 / 粿条…）；禁止单独 `labels_any:已添加\|去结算` |
| 加购 stage | 单杯/第一杯看 `已添加1件`（或 SKU+chrome）；第二杯必须 `已添加2件`；**不要**用菜单「到手约」或裸「已添加」/`去结算` OR 当 DONE（mau `cart_chrome_alone` 软门） |
| 打开购物车弹层 | 「打开购物车」类 stage 只能用弹层自己的标记 **`labels_all: 已加购商品`**（弹层还有「清空」）。**不要**用 `已添加1件`/`已添加1份`：店铺页底部条也显示这些字，弹层没开也会判 GOAL（2026-12-04 实测假阳性） |
| 反例 | 搜索列表仅「柠檬茶」→ 不得 GOAL；残车「已添加」但车内是「加量牛肉」→ 不得 GOAL 粿条槽 |
| hints | **禁止**把 `已添加` / `去结算` / `马上抢` / `支付` 放进 `tree_hints` |
| 多 SKU | 每段 **替换** hints；完成后 Host 写 `world.sku_keys` + Guard bans |
| 价带 | Host/人眼分 stage（粿条 `price_ceil_cny=25`）；**不做** mau UNSAT 硬门禁 |
| 切槽 | 每段 GOAL/STUCK 后 **打开** `evidence_refs.screenshot` 再 `completed_slots` |
| 必选品 | 「未点必选品」→ `find` 餐具/无需餐具；**禁止**把「加量牛肉」当必选 |
| 探表 (V) | 言「没有」前 `explore_list(targets, forbid)`；`ABSENT` **禁止**改买近义 |
| 验车 (V) | 终态 `verify_cart(sku_keys, forbid, min_count)`；宽族名「拿铁」不够 |

mau 会从「已添加N件」类 a11y **建议** `progress.world.cart_count`（见
`world_evidence`）；`sku_keys` 仍由 Host 在 stage 成功后写入。

## Stages（单杯）

1. **A_enter_store** — 外卖搜索进店；DONE = **`选规格`**（明确菜单列表+规格按钮亦可）。**不要**裸「点菜」；**不要**仅凭残车 / 单独「请输入商品名」搜框判进店（Phase R5/T）。
2. **B_add_*** — hints **SKU-first** → 选规格 → 加入购物车；`labels_any: [已添加1件, …]` 或 SKU+chrome（**禁止**裸 `已添加|去结算`）
3. **C_verify_*** — 空 hints；`labels_all: [去结算, 已添加]` + 品名 `labels_any`

## Stages（粿条≤25，Phase U）

可选 **A0_clear_foreign_cart** → A 进店（选规格）→ A2 露菜单 → **B_add_guotiao**（`已添加1件` + `labels_all:粿条`；hints 禁加量牛肉）→ **C_required_utensil**（餐具/无需餐具；禁把加量牛肉当必选）→ **D_verify**（`去结算`+`粿条`；Host 看图确认到手菜价≤25；`forbid:加量牛肉`）。

Slots：[`../examples/slots/meituan-guotiao-under25.slots.json`](../examples/slots/meituan-guotiao-under25.slots.json)。墙钟目标 ≲6min（对标 2026-11-30 残车假 GOAL ≈16.7min）。

## Phase V 示例（瑞幸双杯针，泛化写法）

加第二杯前：

```text
explore_list(targets=全冰经典拿铁,标准拿铁, forbid=生椰拿铁, max_swipes=5)
```

验车（停支付前）：

```text
verify_cart(sku_keys=标准美式,全冰经典拿铁, forbid=生椰拿铁, min_count=2)
```

`ABSENT_AFTER_EXPLORE` / `MISMATCH` → 换查询或人确认；**不要**把生椰写进 goal fallback。

**Phase W：** 进店后找 SKU **优先店内搜 `android_run`**（见 U5 `140653` 路径）；`explore_list` 仅用于断言 ABSENT（默认不 BACK）。若返回 `ui.dirty` / `surface_guess=list|home`（综合排序/起送），先回店内再探——勿当店内无货。进店 hints 里的品牌名（瑞幸）**不会**触发 embed explore。续跑务必带 `progress_json`（`task` 桶）。

**Phase AF Y-thin（API 强制；闸保留；冲 ≲220s 再 ≤100s，≤5 枪）：**

1. **A 进店固定「外卖顶栏搜品牌」**（`pick_affordance`：`waimai_channel` → `brand_topbar_search` → `enter_store`）  
   - 进外卖后 **只**点顶栏「请输入商家或商品名称」type 品牌/品类 → 店列「起送」→ 点「品牌(…店)」。  
   - **禁止**金刚分类、特价饮品、运营大卡、拼单、feed 瓷砖碰运气。  
   - DONE = **强到店**：「请输入商品名」或「商家背景墙」+「外送/自取」（**禁止**「选规格」/「堂食店」；便利店/超市 ≠ 目标店）。**不要** A2。  
   - 瑞幸针：[`../examples/slots/meituan-luckin-dual-drink.slots.json`](../examples/slots/meituan-luckin-dual-drink.slots.json)。  
2. **A1** 店头点顶栏「搜索」直到「请输入商品名」— hints **只有** `搜索`（已见搜框则 skip）。  
3. **B** type-in-run 第一杯 → `已添加1件`  
4. **C** `pick_affordance`：**关弹层 → list_tap**；仅 `sku2_absent` 才 `type_replace`（脏框先清再输）→ `已添加2件`；B→C **0×find**；禁 L0；同 done_when ≤2 枪  
5. **D** 一次 `verify_cart` → 停支付前  

每枪：读 `context.ui` → `host_slots.pick_affordance` → `build_stage_from_ui`；mismatch/`GOAL` 后 **结构 echo `resume.do`**。mau：`P-c:type_while_list_ready` 仅当 **目标 SKU 已在列表**（上一杯行的「选规格」不够）才软拒改搜；弹层开时不变屏 **不 BACK**；`dont: L0_main_loop`。验车须开抽屉读两行。Host gap ≪60s；禁止阶段名提纲，须 slot/候选原文。

## Stages（双杯）

**主路径：** A 到店 → A1 开搜 → B 第一杯 → C 第二杯 → D verify。  
**A2_open_menu**：**搜索加购默认 skip**（仅 browse / 搜框不可达且 B STUCK×2 例外）。

**到店 → 开搜 → 加购（Phase AC）：** A 固定外卖**顶栏**搜品牌再进店（非金刚/特价饮品）。A `done_when` = `请输入商品名` **或** `商家背景墙+(外送|自取)`。店内开搜入口是店头顶栏「搜索」，不是运营大卡文案。**不要**为 A 要求菜单「选规格」；**不要**把列表「堂食店」当到店；**不要**在店头对 SKU 做 explore。

**进 C 前（Phase AD / Q3）：**

1. 若 UI 仍有「份量/杯型/已选规格」→ **先关层**（勿点去结算），不要改搜。  
2. 列表已露出第2杯 → C hints = `$SKU2,选规格,加入购物车`（ban 上一杯 SKU）。  
3. 仅画面/`find` **ABSENT** 才允许一枪 type-replace，再 add。  
4. **一次** `android_run` 打到 `已添加2件`；禁止搜→STUCK→再搜循环；禁 L0。  
5. **禁止**把某店具体品名写死进 slots 伤泛化。

**C 加购 context（Phase S/T）：** **默认不要**传 `context_expect_any=选规格`（digest 截断易误 `wrong_context`→BACK 出店）。可选仅 `context_forbid_labels=商品评价,本店推荐`。Cart 无进展 K=3 → `STUCK no_progress`。恢复：`find` → **店内**换 SKU hints → 短 resume；**禁止**默认回搜索再进店（`dont: reopen_search_enter`）。

**B→C progress：** `forbid_when_done.banned_hint_labels` **不要**写「已添加/去结算」（易 GUARD_DENY + `progress_hold`）；只 ban「马上抢」或已加 SKU 名。

**Cursor：** 用 [`../examples/slots/meituan-dual-drink.slots.json`](../examples/slots/meituan-dual-drink.slots.json) **N×短 `android_run`**（Phase O-A）；STUCK/`TIME_BUDGET` 后 **`find`/`slot_peek` → 换 hint → 短跑**，**不要** L0 连点（Phase Q1/R）。若返回 `L0_BLOCKED_AFTER_STUCK`：跟 `next`，或 `force_l0=true` 单次纠偏。不要一次 MCP `android_run_plan` 扛全程。丢包走 Phase O-B，件数以「已添加N件」为准。

**压缩编排 gap（Phase R6/T/Z）：** 收到 `task_patch`/`continue_hint` 后**立刻**填下一短跑；B→C 默认 0×find；禁止同 dull-hint 再开一轮空转。墙钟目标 **≤100s**（对标 Y5 ~219s；旧 ≲3min 为宽松上界）。

## Host SlotSpec（推荐）

用同一套 `next_slot` / `on_done` 驱动编排（与滴滴 SlotSpec API 相同）：

- 双杯：[`../examples/slots/meituan-dual-drink.slots.json`](../examples/slots/meituan-dual-drink.slots.json)
- 粿条≤25：[`../examples/slots/meituan-guotiao-under25.slots.json`](../examples/slots/meituan-guotiao-under25.slots.json)

见 [`../examples/slots/README.md`](../examples/slots/README.md)。

## Host `progress_json` 示例（B 完成后）

```json
{
  "completed_slots": ["A_enter_store", "B_add_single_cup"],
  "world": { "cart_count": 1, "sku_keys": ["鸭屎香柠檬茶"] },
  "policy": {
    "banned_hint_labels": ["马上抢"]
  },
  "cart_seen": true
}
```

（第二杯：**不要** ban「已添加/去结算」；不要对全局 `open_spec` 一刀切。靠 `world.sku_keys` + Guard
对**已在车** target NO_OP，并为新 SKU 换 goal/hints。）

## 对照夹具

松 OR / 神抢手「马上抢」路径不算本 recipe 生产真相；支付页停靠 SafetyGateway。
