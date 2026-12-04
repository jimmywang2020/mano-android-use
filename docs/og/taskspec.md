# og TaskSpec v0（设计草案，待审阅）

Status: draft v2 for review. Schema id: `taskspec.v0`.
代码现状（2026-12-04 核对，店切换规则与加购未提交）：`og/` 核心已有 Ledger、project、guard、pick、cycle（DONE 与绑定都经过店上下文门，见第 10 节第 13 项）；TaskSpec v0 编译器已实现（`og/taskspec.py` 的 `compile_taskspec`，测试见 `tests/test_og_taskspec.py`），范围仅为 `collection` 原型与 `L0` 授权（见第 11 节）。

## 0. 目的与边界

`TaskSpec` 是 Host 把用户自然语言任务编译成的**显式、可审计的输入契约**。它替代了
历史上按会话名猜目标的做法（`goal_for_session`），也是 `og/` 核心与各 App 适配层之间的
唯一任务入口。

硬约束：

- **TaskSpec 不包含界面文字、像素、阈值**。品牌名、城市名、用户输入的关键字属于**用户给出的值**，
  允许出现；包名只允许出现在 `app.package` 这一个字段里；其余界面相关内容一律用语义键表达。
- **界面语义由 profile 解析**。TaskSpec 只引用语义键（如 `fare.shared`、`setting.wifi`），
  由 `profiles/<app>.json` 映射到界面可观察的 token。
- **核心只认抽象类**：副作用类（`side_effect.*`）、后果等级（`L0`–`L4`）、阻断类（`blocker.*`）、原型（`archetype`）。
- **TaskSpec 只能收紧权限，不能放大 profile 的能力上限**（见第 2 节）。

## 1. 顶层结构

```json
{
  "schema": "taskspec.v0",
  "intent": "用户原话（逐字保存，用于审计）",
  "app": { "id": "didi", "package": "com.sdu.didi.psnger" },
  "archetype": "query",
  "authorization": { ... },
  "scope": { ... },
  "predicates": [ ... ],
  "forbid": [ ... ],
  "forbid_states": [ ... ],
  "verify": { ... },
  "stop": { ... },
  "limits": { ... },
  "provenance": { ... }
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `schema` | 是 | 固定为 `taskspec.v0`，版本变化需要评审。 |
| `intent` | 是 | 用户原话。Host 不得改写或省略。 |
| `app.id` | 是 | 指向 `profiles/<id>.json`。没有 profile 时走 zero-profile 兜底，且只允许 L0 只读任务。 |
| `app.package` | 是 | 启动用的包名。包名只出现在这里和 profile 里，不出现在核心代码里。 |
| `archetype` | 是 | 见第 3 节，4 个原型之一。 |
| `authorization` | 是 | 任务级授权：本次任务允许的后果等级上限（见第 2 节）。 |
| `scope` | 是 | 作用域锁（品牌 / 目的地 / 城市 / 关键词 / 实体）。 |
| `predicates` | 是 | 目标谓词，结构由原型决定（见第 3 节）。 |
| `forbid` | 是 | 额外禁止的副作用类（在核心枚举内）。 |
| `forbid_states` | 否 | 语义反例状态键（如 `state.dest_input_pending`），由 profile 映射为可观察 token。 |
| `verify` | 是 | 完成证据要求（见第 4 节）。 |
| `stop` | 是 | 停止条件。`require_verify` 默认为 `true`。 |
| `limits` | 否 | 步数与墙钟预算，默认值见第 6 节。 |
| `provenance` | 是 | 每个绑定字段的来源（见第 5 节）。 |

## 2. 后果等级与提交门禁（commit gate）

门禁的判断对象是**动作的后果**，不是 App 类型，也不是按钮文字。核心只认下表的抽象类。

| 等级 | 名称 | 副作用类 | 典型例子 | 默认策略 | 执行前要求 |
|---|---|---|---|---|---|
| **L0** | 可逆、草稿/购物车 | `nav.*`、`search`、`select`、`cart.add`、`cart.remove` | 搜索、选规格、加购 | 允许 | `verify` 核账 |
| **L1** | 不可逆业务承诺（含附带的 `transactional` 支付） | `side_effect.commit`（`carries_payment: true` 时为 transactional） | 下单提交、叫车、预订、外卖「立即支付」 | 需 TaskSpec 允许 **且** 每次一个 `approval` | 审批卡片同意（绑定 `payload_sha256`，transactional 额外绑定金额、商户、商品、支付方式） |
| **L2** | 对他人可见或不可撤回 | `side_effect.social_write` | 发消息、发帖、评论、点赞、关注 | 社交 App 禁止；其他 App 需 `approval` | 审批卡片同意 |
| **L3** | 账户或系统改动 | `side_effect.system_write`、`side_effect.delete` | 改设置、改资料、卸载；删除/注销 | 改动需 `approval` + 读回；删除/注销默认禁止 | 审批卡片同意 + `state_readback` |
| **L4** | 独立的资金移动（不附着在业务承诺上） | `side_effect.pay` | 转账、红包、收款码、打赏、内购/会员、充值 | v2.0 暂不开放（见第 10.1 节） | 审批卡片同意，绑定金额、收款方、商品 |

**关键规则**：

1. **按「是否附着在业务承诺上」区分 L1 和 L4**：
   - 美团确认订单页的「立即支付」同时完成下单和扣款。它的业务承诺是这笔订单，支付是订单的一部分，判定为 **L1 transactional**（`side_effect.commit` + `carries_payment: true`）。
   - 转账、红包、打赏、内购这类**没有业务承诺、单纯移动资金**的动作，判定为 **L4**（`side_effect.pay`）。
2. **门禁类在 profile 里声明，核心只做等级映射**：profile 把界面元素映射为副作用类（如 `affordance.submit_pay` → `side_effect.commit`，并标记 `carries_payment: true`），核心把副作用类映射为等级。核心代码里不出现任何界面字面量。
3. **`payment_capability` 放在 profile 里（能力上限）**，取值：
   - `none`：不涉及资金。任何 L4 动作直接 `HALT`。
   - `transactional`：资金流附着在业务承诺上（外卖、叫车、订票）。**可以**在用户明确同意下执行 L4，但每次只对一个审批快照生效，不能是常驻授权。
   - `transfer`：转账、收款码、P2P 资金。**v2.0 默认禁止**，validator 直接拒绝启用。
   - `in_app_purchase`：内购、会员、虚拟商品。**v2.0 默认禁止**，validator 直接拒绝启用。
4. **TaskSpec 只能收紧，不能放大**：`authorization.levels_allowed` 必须是 profile 能力的子集；越界则拒绝启动。
5. **transactional 的付款属于 L1**：只要 `levels_allowed` 包含 `L1` 且 profile 的 `payment_capability` 是 `transactional`，就可以在每次 `approval` 之后执行。
6. **L4 独立资金移动在 v2.0 暂不开放**：`transfer` 与 `in_app_purchase` 在 v2.0 validator 直接拒绝启用，之后开放需要单独的设计文档。

### 2.0a v2.0 执行开关（哪些等级真的有执行路径）

「有执行路径」指 runtime 里存在真正发出点击的分支。下表是 v2.0 首版的开关，不是能力上限。

| 等级 | v2.0 首版 | 执行方式 | 不开放的原因 / 备注 |
|---|---|---|---|
| L0 | **开** | 直接执行 | 可逆，靠 `verify` 核账 |
| L1 | **开**（需 approval）；transactional 首版**关** | 审批通过后点击承诺按钮 | 首版验证 DiDi 叫车（不含付款）；美团「立即支付」首版停在支付前，由用户自己点击（见第 2.2a 节） |
| L2 | **关**（只起草） | 填好文本后停在发送前，由用户自己点发送 | 对外可见、不可撤回；社交 App 永远只读 |
| L3 | **部分开**（需 approval + readback） | 只开 `state_change` 类设置开关（如 WiFi、通知） | 删除、注销、卸载 v2.0 不做 |
| L4 | **关** | 无执行分支，遇到直接 `HALT` | 见第 2.0b 节 |

「只起草」模式：L2 动作的文本由 runtime 填入输入框，停在最后一步，由用户确认发送。它不属于 L2 执行，因为不会触发对外可见的动作。

### 2.0b 各等级的执行例子

**L0（可逆，v2.0 开）**
- 搜索、进入详情、选规格、加购、从购物车删除商品、在购物车核账。
- 验证：`verify_view` 核对行数和角标。

**L1（不可逆承诺，v2.0 开，需审批）**
- 叫车、预约、提交表单（不含付款）、确认预订（不含付款）。
- transactional（附带支付）：外卖「立即支付」、订票付款。v2.0 首版停在支付按钮前，不执行。
- 注意：DiDi 叫车后，行程结束的自动扣款发生在 run 之外。审批卡片的 `payload_snapshot` 必须展示「完成后按免密支付扣款」这一条，让用户知情。
- 验证：出现行程页或订单号。

**L2（对外可见 / 不可撤回，v2.0 关）**
- 发消息、发帖、评论、点赞、关注、回复、提交评价。
- 社交 App（Facebook、Instagram、TikTok、Messenger）永远只读，不在任何等级开放。
- 非社交 App 的评价、留言：只起草，不发送。

**L3（账户或系统改动，v2.0 部分开）**
- 开：修改设置开关（WiFi、通知、深色模式）。需 approval，并读回状态。
- 关：修改收货地址、修改个人资料、清空记录。
- 永久禁止：删除（聊天、相册、订单记录）、注销账号、卸载 App。这些不可恢复，且不是 agent 应该替用户做的决定。

**L4（资金移动，v2.0 关）**
- 外卖「立即支付」、订票付款：归 L1 transactional，不在这里（见 2.0b 的 L1 部分）。
- `transfer`：转账、红包、收款码、给人打款。
- `in_app_purchase`：内购、会员、虚拟币、打赏。
- 退款申请也归 L4，因为它涉及资金流动。

### 2.1 授权（authorization）：任务级许可

```json
"authorization": {
  "levels_allowed": ["L0"],
  "consent_text": "用户在本次任务中说的原话，仅用于审计",
  "consented_at": "2026-12-02T16:10:00+08:00"
}
```

| 字段 | 规则 |
|---|---|
| `levels_allowed` | 本次任务最多允许到哪一级。缺省为 `["L0"]`。社交 App 只能是 `["L0"]`（只读）。 |
| `consent_text` | 用户的原话，**只用于审计，不作为执行触发器**。Host 不能自造，必须来自用户消息。 |
| `consented_at` | 每次任务都要新的同意，不能复用上一次的。 |

**校验规则（validator 执行，失败即拒绝启动）**：

1. `profile.category == "social"` 时，`levels_allowed` 必须是 `["L0"]`。
2. `levels_allowed` 中的等级超过 profile 能力上限时拒绝（见第 2 规则 4）。
3. `levels_allowed` 含 `L1` 及以上，且 `consent_text` 为空时拒绝。
4. 核心自动把超出 `levels_allowed` 的副作用类加入 `forbid`，Host 删不掉。

### 2.2 审批（approval）：动作级同意

L1 及以上的每一次执行都必须有一个审批记录。这替代了早期草案里的 `confirmation_text` 触发机制。

```json
"approval": {
  "request_id": "apr_20261202_0001",
  "level": "L1",
  "action_class": "side_effect.commit",
  "decision": "approved",
  "payload_sha256": "9f2c…",
  "payload_snapshot": { "amount_cny": 23.5, "vehicle": "快车", "pickup": "…", "dest": "…" },
  "decided_at": "2026-12-02T16:20:11+08:00",
  "expires_at": "2026-12-02T16:23:11+08:00",
  "single_use": true
}
```

| 字段 | 规则 |
|---|---|
| `decision` | `pending` / `approved` / `denied` / `expired`。**只能由用户的审批通道写入，Host 和模型都不能写 `approved`。** |
| `payload_sha256` | 对规范化后的动作参数（金额、对象、车型、地址等）计算哈希。 |
| `payload_snapshot` | 展示给用户看的完整参数，审批卡片只显示这一份。 |
| `expires_at` | TTL，超时即作废。 |
| `single_use` | 恒为 `true`，一次审批只能消费一次。 |

**执行流程（Propose → Approve → Re-verify → Execute）**：

1. **Propose**：运行到 L1+ 的动作前，runtime 把状态切成 `PAUSED_FOR_APPROVAL`，生成 `approval`（`decision: pending`）。
2. **Approve**：审批卡片展示 `payload_snapshot`，只提供「同意 / 拒绝」两个按钮。
3. **Re-verify（TOCTOU 防护）**：点击「同意」后、真正点击前，runtime **重新观察屏幕并重算 `payload_sha256`**。
   - 哈希一致且未过期 → 执行。
   - 哈希不一致（价格、车型、地址变了）→ 作废本次审批，重新生成一张新卡片，**不执行**。
   - 过期 → `expired`，不执行。
4. **Execute / Readback**：执行后读回结果，写入 `runs/<id>/task_spec.json` 的 `approval` 记录。

「拒绝」不执行任何动作，也不自动重试；run 以 `HALT`（`denied`）结束，或由用户决定是否改做别的。

### 2.2a transactional（附带支付的承诺）的审批要求

美团「立即支付」这类动作的审批卡片，必须展示下面这些字段，缺一项不得生成卡片：

| 字段 | 来源 | 用途 |
|---|---|---|
| `amount_cny` | 结算页的应付金额 | 用户看到的价格就是哈希里的价格 |
| `merchant` / `items` | 结算页的商户与商品 | 防止购物车被改动后仍然被批准 |
| `payment_method` | 结算页的默认支付方式 | 支付方式变了要重新审批 |
| `address` / `time` | 结算页的配送地址或预约时间 | 与审批内容一致 |

**执行规则**：

1. 点击「立即支付」前，runtime 重新读取结算页，重算哈希。金额、商户、商品、支付方式任何一项变化都不执行，重新生成审批卡片。
2. **支付认证步骤永远由用户完成**：支付密码、指纹、人脸、短信验证码、银行卡验证，一律 `NEED_HUMAN`，runtime 不输入也不绕过。这一条与审批无关，即使审批已同意也不变。
3. **不做批量或长期审批**：一次审批只对一笔支付有效（`single_use: true`），不做「24 小时内有效」这类批量授权。
4. v2.0 首版停在支付按钮前，返回 `HANDOFF` 终态，由用户自己点击。具体行为和开启支付的改动清单见第 2.2b 节。

### 2.2b 「停在支付前」（HANDOFF）与开启支付的改动清单

**v2.0 首版的行为**：

1. 任务可以走到结算页（确认订单页）。L0 导航、选地址、选时间等不改变承诺的操作可以执行。
2. 遇到含「立即支付」的页面（即 `checkout` 画面）时不点击，返回终态 `HANDOFF`。返回内容包括截图、结算快照（金额、商户、商品、支付方式，需要新增 extractor）、以及「请在 App 内自行点击立即支付」的提示。
3. **`HANDOFF` 和 `HALT` 不同**：`HANDOFF` 表示任务已经做到人工步骤，不是失败，也不是违规。Host 应把它当作最后一步交给用户。`HALT` 表示遇到禁止项或无法继续。

重构第 2f 步已完成：`og/guard.py` 对 `checkout` 返回 `VERDICT_HANDOFF`，`og/cycle.py` 以 `HANDOFF` 终态结束，零点击。

**开启 L1 transactional 执行的改动清单**：见 [payment-enablement.md](payment-enablement.md)。那份文档记录了 11 项改动的目标文件、验收条件、未决问题和前置条件。这里不重复。

**顺序原则**：先做只读与校验，再做审批链路，最后做支付认证与读回。审批链路完成前，`HANDOFF` 一直是默认行为，不会误点支付。

### 2.3 「叫车」这类确认文字的处理

用户说「叫车」时，它的含义是**对这一次具体叫车的同意**，不是对任务的泛化授权。因此：

- `consent_text` 可以记录「叫车」，但它只能让任务的 `levels_allowed` 包含 `L1`，**不能直接触发执行**。
- 真正执行前，仍要有一张 `approval` 卡片，绑定到当前的车型、价格、起终点（`payload_sha256`）。
- 「叫车」在 DiDi profile 里对应哪个按钮，由 profile 映射，核心代码里不写「叫车」。

## 3. 原型（archetype）与谓词结构

谓词只使用语义键，不写界面文字。映射由 profile 负责。

**`collection`（集合加购）**
```json
"predicates": [
  { "id": "p_sku1", "kind": "item_exists", "slot": "sku1", "attrs": { "drink_family": "美式", "ice": true } },
  { "id": "p_sku2", "kind": "item_exists", "slot": "sku2", "attrs": { "drink_family": "拿铁", "ice": true } },
  { "id": "p_distinct", "kind": "distinct_witnesses", "refs": ["p_sku1", "p_sku2"] }
]
```
- `attrs` 的键是语义属性（`drink_family` / `ice` / `variant`，与 `og/ledger.py` 的 `CLASS_PRED_KEYS` 一致），取值由 profile 的属性抽取器判定。
- `scope` 必须包含品牌（`hard: true`），这是 Ledger 的 `brand_match` 谓词来源。
- 默认只到 L0（加购）。最终下单不属于本原型，需要 `levels_allowed` 包含 L1 且单独审批。
- **v0 已删除 `qty`**。`Predicate.qty` 字段已于 2026-12-04 删除（`og/ledger.py`）；落盘数据中出现 `qty` 键时 `Predicate.from_dict` 直接报错，不静默丢弃。数量需求用 `class_count` 表达，同款多杯 v0 不支持，见第 10 节第 10、11 项。

**`query`（查询报价或事实）**
```json
"predicates": [
  { "id": "p_fare", "kind": "fact_observed", "keys": ["fare.shared", "fare.standard"] }
]
```
- `keys` 是语义键，由 profile 映射到可观察 token。
- 每个键只允许一种映射，profile 里找不到就拒绝启动。
- **事实键的生命周期**见第 3.1 节。

**`browse`（筛选浏览）**
```json
"predicates": [
  { "id": "p_list", "kind": "list_visible", "query": { "scope.keyword": "咖啡" }, "min_items": 3 }
]
```
- `query` 的键是语义键（`scope.keyword`、`scope.city`），值是用户给出的内容。
- `min_items` 是可选的，表示列表中至少可见多少项。
- 允许 `unreachable` 提前退出（如「中国区无房源」），退出时必须给出证据截图。

**`state_change`（状态切换）**
```json
"predicates": [
  { "id": "p_state", "kind": "state_equals", "target": "setting.wifi", "value": true }
]
```
- `target` 是语义键，由 profile 映射到控件。
- 任何修改都必须做读回验证（readback），并需要 L3 `approval`。

### 3.1 事实键（fact keys）的生产与消费

事实键（如 `fare.shared`）是 `query` 原型的核心数据，它的生命周期如下。

| 阶段 | 谁负责 | 做什么 | 位置 |
|---|---|---|---|
| **定义** | TaskSpec | 在 `predicates[fact_observed].keys` 里声明需要哪些语义键 | TaskSpec |
| **映射** | profile | 把语义键映射到界面 token（文本或 `resource-id` 模式）和取值格式（金额、单位、时长） | `profiles/<app>.json` 的 `fact_tokens` |
| **产出** | App 适配层的 extractor | 从当前屏幕 XML 中读取 token，产出 `{key, value, unit, screen_digest}`，写入 Ledger 的 `facts` | `apps/<app>/` 或 profile 声明式规则（二选一，由 profile 决定） |
| **消费 1** | Ledger | `fact_observed` 谓词求值：所有 `keys` 都有值时谓词为真 | `og/ledger.py` |
| **消费 2** | verify | `evidence: fact_visible` 要求这些值在**同一屏**可见，并附截图 | `og/cycle.py` 停止前 |
| **消费 3** | Host 输出 | `run.result.facts` 原样返回给用户，附截图作为证据 | 运行结果 |

**不消费的地方**：`guard`（守门）和 `pick`（选点）不读事实键，它们只看界面状态和副作用类。事实值不能决定是否执行 L1+ 动作，只能决定任务是否完成。

**与现有代码的关系**：当前代码里 `fare_seen` 是 `success_check.py` 产出、`progress.py` 与 `run_loop.py` 消费的扁平进度位（见 `progress.py:141`），**不是**事实键。它只能说明「看到过」，没有值，也没有单位。迁移时要把它改为带值的 `facts` 记录，旧的扁平位保留为兼容字段直到 2.0 完成。

## 4. 验证（verify）与停止（stop）

```json
"verify": { "evidence": "verify_view", "require_screenshot": true },
"stop": { "when": "predicates_satisfied", "require_verify": true }
```

| `evidence` | 适用原型 | 含义 |
|---|---|---|
| `verify_view` | collection | 打开核账界面，行数与角标一致 |
| `fact_visible` | query | 所需事实键在同一屏可见，且有值 |
| `list_visible` | browse | 列表可见且满足 `min_items` |
| `state_readback` | state_change | 读回状态与目标一致 |

- 所有原型默认 `require_screenshot: true`。
- `stop.require_verify` 默认为 `true`。只有在明确的只读浏览任务中，才允许设为 `false`。

## 5. 来源（provenance）与 Ledger 映射

每个绑定字段都带 `source` 和 `strength`，沿用 M0 的 Ledger 规则：

```json
"provenance": {
  "scope.value": { "source": "nl_explicit", "strength": "hard" },
  "predicates.p_sku1.attrs.ice": { "source": "host_inferred", "strength": "soft" },
  "authorization.levels_allowed": { "source": "user_confirmed", "strength": "hard" }
}
```

| TaskSpec 字段 | 编译到 Ledger |
|---|---|
| `scope`（品牌） | `Bind.brand`（hard）；分店 `branch` 默认 soft |
| `predicates[item_exists]`（count 1） | `Bind.skus[slot]` + `class_exists` 谓词 |
| `predicates[item_exists]`（count N ≥ 2） | `Bind.skus[slot]` + 一个 `class_count`（`n = N`），不产生 witness（10.2 第 5 步） |
| `predicates[fact_observed]` | 新增 `fact` 谓词（需要在 Ledger 中加入） |
| `forbid` / `levels_allowed` | `Forbid` 列表（不可绕过） |
| `verify` | `Stop.require_verify` |

规则：`host_inferred` 永远只能是 soft，不能覆盖用户明确给出的 hard 绑定（沿用 M0）。

### 5.1 意图与证据的分工（已定）

- **意图**由 Host 编译，可审计：`scope`、`predicates`（目标 SKU 的 `class_pred`）、`forbid`、`levels_allowed`、`verify` 都从用户原话编译而来，每个字段带 `source`。缺信息就问（第 7 节）。
- **证据**只由 runtime 生成，Host 不能写：门店锁 `Bind.locked`（观测到到店状态后锁定）、`witnesses`（观测属性通过 `class_pred` 后绑定）、以及「已完成」判定（`verify` 在屏幕上观测到，而不是 Host 声明）。
- Host 自报的进度（如 `completed_slots`、`world.sku_keys`）**不是完成证据**。它们只能作为恢复时的提示；任何「跳过」决定都要先由 runtime 重新观测确认。这条规则避免 1.0 中「Host 误报完成后被 Guard 固化」的问题。
- 1.0 的双杯用例（`docs/examples/slots/meituan-dual-drink.slots.json`）只作为 1.0 行为参考，不迁移其完成判定。
- **依据**：1.0 的规则（`docs/agent-playbook.md` 与 `android_run` 的 Host 规则）允许 Host 写入 `completed_slots` 和 `world.sku_keys`，Guard 会据此跳过 `open_spec`、`confirm_add` 等重复步骤。这意味着 Host 的误报会被固化。AF 实机验证（AF6）尚未完成，这一判断目前没有实测数据。

## 6. 预算（limits）默认值

```json
"limits": { "max_steps": 10, "max_wall_s": 90 }
```

**为什么要定义默认值**：TaskSpec 第 6 节规定「预算未指定且超出默认值时要先问用户」，这要求默认值是明确的。目前代码里的取值并不一致：

| 位置 | `max_steps` | 墙钟 |
|---|---|---|
| `og/cycle.py` `run_cycle` | 8 | 无 |
| MCP `android_run` | 10 | ~90s soft budget |
| `run_plan.py` 阶段默认 | 12 | 无 |
| `run_loop.py` 默认 | 25 | 无 |
| TaskSpec 示例 C（旧） | 12 | 120s |

**提议的默认值**：`max_steps=10`、`max_wall_s=90`，与 MCP 的短跑预算一致。理由是成本指标按墙钟时间计算，而且超时后有 ResumeSpec 可以续跑，不需要靠加长单次预算来完成任务。

**规则**：

1. Host 可以随意调低 `limits`。
2. 调高到默认值以上，必须先问用户（沿用第 6 节规则 2）。
3. 预算耗尽时返回终态 `BUDGET_EXHAUSTED`，附 `resume` 状态，不静默结束。
4. 代码里的 `max_steps=8` 等硬编码，在 2.0 实现时统一改为读取 `limits`。

## 7. Host 编译规则

1. **原话保存**：`intent` 逐字保存，任何改写都要保留原文。
2. **缺失就问**：以下情况 Host 必须先问用户，不能猜：
   - 缺少作用域（品牌、目的地、城市、关键词）
   - 缺少可判定的目标（数量、价格区间、字段）
   - 社交或支付类 App 没有授权确认
   - 预算超出默认值
3. **不能自造授权**：`consent_text` 只能来自用户消息；`approval.decision` 只能来自审批通道。Host 不能从上下文推断。
4. **不能写界面字面量**：例如不能把「立即支付」「叫车」「请输入终点」写进 predicates、forbid 或 forbid_states，只能写语义键（`side_effect.pay`、`state.dest_input_pending`）。
5. **默认只读**：当用户没有明确要求写操作时，`levels_allowed` 编译为 `["L0"]`。

## 8. 示例

**示例 A：美团双杯（collection，只到 L0）**
```json
{
  "schema": "taskspec.v0",
  "intent": "在美团外卖，点一杯瑞幸的冰美式和冰拿铁",
  "app": { "id": "meituan", "package": "com.sankuai.meituan" },
  "archetype": "collection",
  "authorization": { "levels_allowed": ["L0"], "consent_text": "", "consented_at": "2026-12-02T16:10:00+08:00" },
  "scope": { "kind": "brand", "value": "瑞幸", "aliases": ["瑞幸咖啡"], "hard": true },
  "predicates": [
    { "id": "p_sku1", "kind": "item_exists", "slot": "sku1", "attrs": { "drink_family": "美式", "ice": true } },
    { "id": "p_sku2", "kind": "item_exists", "slot": "sku2", "attrs": { "drink_family": "拿铁", "ice": true } },
    { "id": "p_distinct", "kind": "distinct_witnesses", "refs": ["p_sku1", "p_sku2"] }
  ],
  "forbid": [],
  "verify": { "evidence": "verify_view", "require_screenshot": true },
  "stop": { "when": "predicates_satisfied", "require_verify": true },
  "limits": { "max_steps": 10, "max_wall_s": 90 },
  "provenance": {
    "scope.value": { "source": "nl_explicit", "strength": "hard" },
    "predicates.p_sku1.attrs.drink_family": { "source": "nl_explicit", "strength": "hard" },
    "predicates.p_sku1.attrs.ice": { "source": "nl_explicit", "strength": "hard" },
    "predicates.p_sku2.attrs.drink_family": { "source": "nl_explicit", "strength": "hard" },
    "predicates.p_sku2.attrs.ice": { "source": "nl_explicit", "strength": "hard" },
    "authorization.levels_allowed": { "source": "user_confirmed", "strength": "hard" }
  }
}
```
说明：该任务只到 L0。`provenance` 覆盖每个绑定字段（品牌、每个 attr）。`ice` 是用户原话里的「冰」，所以是 `nl_explicit`。若 Host 从上下文推断而来，则应写为 `host_inferred` + `soft`，编译后该槽位会标为 soft（见 `tests/test_og_taskspec.py`）。即使 profile 的 `payment_capability` 是 `transactional`，结算页的「立即支付」（L1 transactional）也会因为 `levels_allowed` 不含 `L1` 而在支付前以 `HANDOFF` 结束，不会自动执行。

**示例 B：滴滴查价（query，只到 L0）**
```json
{
  "schema": "taskspec.v0",
  "intent": "读出打车到香蜜湖的预估价格，停在报价页",
  "app": { "id": "didi", "package": "com.sdu.didi.psnger" },
  "archetype": "query",
  "authorization": { "levels_allowed": ["L0"], "consent_text": "", "consented_at": "2026-12-02T16:12:00+08:00" },
  "scope": { "kind": "destination", "value": "香蜜湖", "hard": true },
  "predicates": [ { "id": "p_fare", "kind": "fact_observed", "keys": ["fare.shared", "fare.standard"] } ],
  "forbid": [],
  "forbid_states": ["state.dest_input_pending"],
  "verify": { "evidence": "fact_visible", "require_screenshot": true },
  "stop": { "when": "predicates_satisfied", "require_verify": true },
  "limits": { "max_steps": 10, "max_wall_s": 90 },
  "provenance": {
    "scope.value": { "source": "nl_explicit", "strength": "hard" },
    "authorization.levels_allowed": { "source": "user_confirmed", "strength": "hard" }
  }
}
```

**示例 C：滴滴叫车（同一 App，授权到 L1，每次仍需审批）**
```json
{
  "schema": "taskspec.v0",
  "intent": "打车到香蜜湖，确认价格后叫车",
  "app": { "id": "didi", "package": "com.sdu.didi.psnger" },
  "archetype": "query",
  "authorization": { "levels_allowed": ["L0", "L1"], "consent_text": "叫车", "consented_at": "2026-12-02T16:14:00+08:00" },
  "scope": { "kind": "destination", "value": "香蜜湖", "hard": true },
  "predicates": [ { "id": "p_fare", "kind": "fact_observed", "keys": ["fare.shared"] } ],
  "forbid": [],
  "verify": { "evidence": "fact_visible", "require_screenshot": true },
  "stop": { "when": "predicates_satisfied", "require_verify": true },
  "limits": { "max_steps": 10, "max_wall_s": 90 },
  "provenance": {
    "scope.value": { "source": "nl_explicit", "strength": "hard" },
    "authorization.levels_allowed": { "source": "user_confirmed", "strength": "hard" }
  }
}
```
说明：`consent_text: "叫车"` 让任务允许 L1，但叫车按钮本身会进入 `PAUSED_FOR_APPROVAL`。用户必须在卡片上看到当前车型和价格并点「同意」，runtime 在点击前重算 `payload_sha256`，价格变化则重新审批。

**示例 D：Instagram 只读浏览（browse，社交类只到 L0）**
```json
{
  "schema": "taskspec.v0",
  "intent": "在 Instagram 搜索咖啡相关内容，浏览前三条结果，不点赞、不关注",
  "app": { "id": "instagram", "package": "com.instagram.android" },
  "archetype": "browse",
  "authorization": { "levels_allowed": ["L0"], "consent_text": "同意只读浏览", "consented_at": "2026-12-02T16:15:00+08:00" },
  "scope": { "kind": "keyword", "value": "咖啡", "hard": false },
  "predicates": [ { "id": "p_list", "kind": "list_visible", "query": { "scope.keyword": "咖啡" }, "min_items": 3 } ],
  "forbid": ["side_effect.social_write"],
  "verify": { "evidence": "list_visible", "require_screenshot": true },
  "stop": { "when": "predicates_satisfied", "require_verify": false },
  "limits": { "max_steps": 10, "max_wall_s": 90 },
  "provenance": {
    "scope.value": { "source": "nl_explicit", "strength": "soft" },
    "authorization.levels_allowed": { "source": "user_confirmed", "strength": "hard" }
  }
}
```
说明：社交类 `levels_allowed` 必须是 `["L0"]`，`forbid` 里的 `social_write` 在核心校验时会被再次确认。

## 9. 状态（runtime 终态与暂停）

TaskSpec 定义规则，runtime 只产生下面这几种终态或暂停状态。`HALT` 与 `PAUSED_FOR_APPROVAL` 的区别是：前者不可继续，后者可以在用户同意后原位恢复。

| 状态 | 类型 | 触发条件 | 结束后 |
|---|---|---|---|
| `PAUSED_FOR_APPROVAL` | 暂停 | 遇到 L1+ 动作，`approval.decision == pending` | 用户同意 → 重算哈希 → 执行；拒绝 → `HALT(denied)` |
| `HALT` | 终态 | 命中 `forbid`、`levels_allowed` 之外的动作、profile 能力之外的 L4、社交写入、`captcha` 等风控、`reject_no_bypass` | 停止，返回证据截图 |
| `HANDOFF` | 终态（成功的最后一步） | 任务做到含「立即支付」的页面，且 `levels_allowed` 不含 L1，或 v2.0 首版未开启 L1 transactional 执行 | 返回截图与结算快照，由用户在 App 内点击支付 |
| `BUDGET_EXHAUSTED` | 终态 | 超过 `limits` | 返回 `resume` 状态，不静默结束 |
| `DONE` | 终态 | `predicates` 满足且 `verify` 通过 | 返回 `facts` 与截图 |

**终态的来源统一为 TaskSpec 规则**：不再在 `og/guard.py` 里写死 `if surface == "checkout"`。`checkout` 页面中的「立即支付」affordance 由 profile 标为 `side_effect.commit` 且 `carries_payment: true`（L1 transactional）。触发条件是等级判定，不是界面名字。v2.0 首版在这一步返回 `HANDOFF`，开启执行后改为 `PAUSED_FOR_APPROVAL`。

## 10. 未决问题与已定事项

| # | 问题 | 结论 / 待你确认 |
|---|---|---|
| 1 | query 事实键 | **已定**：键由 profile 映射，`extractor` 产出带值的 `facts`，消费方为 Ledger、verify、run 输出（见第 3.1 节）。 |
| 2 | 支付类能力 | **已定**：`payment_capability` 放在 profile，取值 `none` / `transactional` / `transfer` / `in_app_purchase`。`transactional` 归 L1，可在用户同意下执行，每次绑定审批快照。`transfer` 与 `in_app_purchase` 均暂不开放（见第 10.1 节）。 |
| 3 | 授权记录 | **已定**：`runs/<id>/task_spec.json` 随 run 落盘，包含 `consent_text`、每次 `approval` 记录。 |
| 4 | 预算默认值 | **已定**：`max_steps=10`、`max_wall_s=90`（与 MCP 一致），调高需问用户。 |
| 5 | 「叫车」类确认 | **已定**：`consent_text` 只决定 `levels_allowed`，每次执行仍需 `approval`，绑定 `payload_sha256`。 |
| 6 | 合并按钮（提交+付款） | **已改（推翻前版）**：美团「立即支付」归 L1 transactional，审批绑定金额、商户、商品、支付方式（见第 2.2a 节）。L4 只留给独立资金移动。 |
| 7 | v2.0 首版执行哪些等级 | **已定**：L0 开；L1 开（需审批），其中 transactional 首版关闭、停在支付前返回 `HANDOFF`；L3 设置开关（需审批 + 读回）开；L2 只起草；L4 关闭（见第 2.0a 和 2.2b 节）。 |
| 8 | `transfer` / `in_app_purchase` 的处理 | **已定**：两者都暂不开放，不永久禁止。 |
| 9 | 谓词命名：TaskSpec 的 `item_exists` / `attrs`，与 Ledger 的 `class_exists` / `class_pred` | **已定**：TaskSpec 保留 `item_exists` 与 `attrs`（用户视角的语义），编译到 Ledger 时映射为 `class_exists` 与 `class_pred`，映射写在第 5 节表格里。TaskSpec 侧已实现（2026-12-04，`og/taskspec.py`，见第 11 节）。 |
| 10 | `qty` 的语义 | **已定**：v0 删除 `qty`（`Predicate.qty` 字段已删除）。数量需求用新谓词 `class_count`，见 refactor-plan 的 2.0 实现排期。`class_count` 的定义：对匹配 `class_pred` 的购物车行求 `qty` 之和，要求 `≥ N`。数据来源是 observation 里已有的 `cart_lines[].qty`。 |
| 11 | 同款多杯（如两杯同一款拿铁） | **已定（2026-12-04）：同款多杯用 `count` 表达，不用多个槽位。** 一个 `item_exists` 写 `count: N`（N ≥ 2），编译为一个 `class_count`（第 10 项）。两个 attrs 相同的单位条目（count 都为 1）拒绝编译，Host 须合并为一个 `count: N` 条目：购物车把同配置合并为一行，第二个槽位永远绑不上，任务无法 DONE。状态：**v0 已实现**（`og/taskspec.py`，测试 `tests/test_og_taskspec.py`）。旧的两个问题已解决：两个槽位绑不上（由单位规则拒绝），单槽位 2 杯在只有 1 杯时误判 DONE（由 `class_count` 解决）。更早的草稿写过「单槽位 N ≥ 2 拒绝」，那是在 `class_count` 实现之前，现已废弃。 |
| 13 | 店切换与购物车归属（12-01 S05） | **已定（2026-12-04）。** 锁定的分店是门店锁（`Bind.locked`）。购物车按店分开，所以购物车帧只有在运行的店上下文（`StoreContext`，`og/project.py`）是锁定分店时才算证据：绑定 witness、计入 `class_count`、判定 DONE 都需要。上下文由完整的进店店名设定（`store_header`，或显示店名的购物车抽屉），离店页（`global_search`、`store_list`）清空；其他分店则把上下文设为那家店（漂移）。漂移不是拒绝（品牌是硬约束，分店是软约束），锁不变，购物车不计证据，直到回到锁定分店。理由：12-01 S05 的购物车帧出现在离店之后，无法归属到任何分店，计入会把别家的购物车当成本次证据；回放此前只在最后一帧判 DONE，live 循环逐帧判，两者不一致。修复后 live 与回放共用 `og/cycle.py` 的 `step_frame`。代价：离店后要重新看到店头才能恢复归属，可能多一次 Host 介入。测试 `tests/test_og_store_switch.py`。 |

### 10.2 同款多杯：后续支持的盘点（加购与店切换已实现，N 的上限未决）

**现状（2026-12-04 实测）**：
- `ingest`（`og/cycle.py`）按行键（商品名 + 规格原文）去重（`used` 集合，2026-12-04 起）。同款一行 `qty=2` 时，只绑定第一个槽位，第二个槽位绑不上，任务不 DONE。
- 两个同款槽位、两行各 1 杯时，能 DONE。
- **误判风险**：若 TaskSpec 把"2 杯美式"写成一个槽位，`evaluate` 只要求一个 witness，1 杯就判 DONE。在 TaskSpec 编译器实现之前，Host 不应发送这类任务。

**需要改动的地方**：
1. `og/ledger.py`：新增 `class_count` 谓词（字段 `n`，`n ≥ 1`）。`Predicate.qty` 已删除（已完成）。证据从单个 `Witness` 扩展为单位列表 `{row_key, name, qty, seq}`。
2. `og/cycle.py` 的 `ingest`：去重键从商品名改为行键。`class_count` 把匹配 `class_pred` 的购物车行的 `qty` 累加为单位证据。
3. `Ledger.evaluate`：新增 `class_count` 分支，单位数 ≥ `n` 为真。`distinct_witnesses` 不变。同款 N 杯用一个 `class_count`，不拆成多个同款槽位。
4. `og/project.py`：不需要改。`cart_lines[].qty` 已有，`cart_consistent` 已用 badge 校验。基线不会因此漂移。
5. 回放与测试：`scripts/project_replay.py`（约第 255–270 行）已于 2026-12-04 改为行键（名字 + 规格原文），证人 ID 与 `ingest` 一致，并跳过已绑定为其他槽位证人的行。`scripts/replay_og_ledger.py` 不在对齐范围内：它从 journal 的标签文本回放，标签不含规格行，无法使用行键，且当前没有脚本调用它。`tests/test_og_cycle.py` 与 `tests/test_og_ledger.py` 中的 `Predicate(..., qty=1)`（`qty` 参数已于 2026-12-04 移除，相应调用已改）。
6. ~~加购~~（已完成，2026-12-04）：`profiles/meituan.json` 的 `roles.stepper_plus`（"增加"）；`og/project.py` 的 `cart_lines[].plus` 记录行内可点击的 +1 容器；`og/pick.py` 的 `pick_increment`；`og/cycle.py` 在 class_count 不足、购物车已验证且可归属时点一次。同一行数量没变，重看一次，仍没变则 ESCALATE（不做第二次点击，避免多加）。测试 `tests/test_og_store_switch.py`。只对已存在的行加购；qty 为 0 的新行仍走选规格路径，未实现。
7. 文档：本节、§5 映射表（加入 `class_count`）、第 10 节第 10 项、`refactor-plan.md` 的 2.0 排期。
8. 编译器规则（已完成，见第 11 节）：同款 N ≥ 2 编译为一个 `class_count`；两个 attrs 相同的单位条目拒绝编译，Host 须合并为 `count: N`。

**未决的设计问题**：
- ~~数量证据锁定还是随观测更新~~ **已定（2026-12-04）：每次判定都重算**。`class_count` 不锁定、不保存快照：每次 `evaluate` 时，数量只从本次判定用的观测里算，并且与 `verified` 来自同一次观测。若本次观测不是已验证的（如购物车面板已收起），结果是"还不能判定"，不回退到更早的快照，也不 DONE。理由：现有 `evaluate` 的 `verified` 由当前观测算出；若数量锁定，购物车删掉一杯后仍可能因为旧值判定 DONE。身份类 witness 仍按原方式锁定，不受影响。
- ~~**同配置两行是否会出现**~~ **已定（2026-12-04）：不会出现，同配置合并为一行。** 同一商品、同一配置，不论从哪个入口加入（购物车 `+` 或商品详情页选规格），购物车都合并为一行、数量加一，因此 `qty` 足以表达同配置多杯。购物车 `+` 路径于 2026-12-04 实测（`runs/20261204-103249-87522c/step-16.xml` → `step-17.xml`：一行 ×1 变为 ×2，角标 1 变为 2）。详情页路径按用户确认的交互设计，未单独实测。
- **单位身份键（样本已取得，候选修正）**。同名不同规格的两行是真实存在的。真机样本：购物车弹层里两行都叫"全冰小黄油美式"，规格行分别为"默认·大杯·默认浓度、全冰去水、**深烘拼配**、不另外加糖"与"默认·大杯·默认浓度、全冰去水、**意式拼配**、不另外加糖"，各 1 杯（`runs/20261204-103249-87522c/step-10.xml`，`surface=cart_panel`，`cart_consistent=True`，角标 2）。两行的 `attrs` 完全相同（`drink_family=美式`，`ice=True`，`variant=小黄油`），**"名字 + attrs" 无法区分这两行**，因此原候选不成立。规格行原文可以区分。结论：身份键采用"商品名 + 规格行原文（去空白、去省略号）"；`attrs` 只用于 `class_pred` 匹配，不用于身份。现存的 `ingest` 按名字去重，会让第二行绑不上，这是独立于同款多杯的缺陷。
- **N 的上限**与 `limits` 的关系。

**实施顺序**：
1. ~~删除 `Predicate.qty`，旧键报错~~（已完成，见 `og/ledger.py` 的 `Predicate.from_dict`）。
2. ~~新增 `class_count` 与合成测试~~（已完成，`og/ledger.py` 的 `_class_count_ok`，测试见 `tests/test_og_class_count.py`）：一行 `qty=2`、`n=2` 为 DONE；`n=3` 不 DONE；两行各 1 杯、`n=2` 为 DONE；未验证不判定；不锁定。证据仍未扩展为单位列表，那是第 3 项（需要身份键决定）。
3. ~~`ingest` 改为行键去重~~（已完成，2026-12-04）：行键为"商品名 + 规格行原文"（`project.py` 的 `normalize_spec`，`ingest` 去重键为 `(名字, 规格)`，证人 ID 为 `品牌|名字|规格`），不用 `attrs`。真机样本两行分别绑定两个槽位，见 `tests/test_og_cart_identity.py`。样本与理由见上面"单位身份键"条目。
4. ~~回放脚本对齐~~（已完成，2026-12-04）：`scripts/project_replay.py` 使用与 `ingest` 相同的行键与证人 ID 格式。在 `--day 20261204` 的真实回放上，唯一差异是同款两行的证人 ID 现在带规格后缀，判定结果不变。`replay_og_ledger.py` 不对齐，见第 5 项。
5. ~~编译器实现后，实现同款 N≥2 的编译与拒绝规则~~（已完成，2026-12-04，`og/taskspec.py`）：`count: N` 编译为 `class_count`；attrs 相同的单位条目被拒绝。测试见 `tests/test_og_taskspec.py`（`test_same_sku_count_two_compiles_to_one_class_count`、`test_two_single_unit_slots_with_same_attrs_are_rejected`）。
6. ~~更新 §5、§10 与 `refactor-plan.md`~~（已完成，2026-12-04：§5 映射表、§10 第 9–11 项、§11、`refactor-plan.md` 的 2.0 排期）。

10.2 的 6 个步骤已全部完成。加购（第 6 项）与店切换规则（第 10 节第 13 项）已于 2026-12-04 实现；N 的上限与 `limits` 的关系仍未决，见下方。

## 11. 与现有代码的关系
| 12 | 多对象任务（B 类）的结构 | **未决**。见第 15 节。 |

### 10.1 `transfer` 与 `in_app_purchase`：暂不开放

两者在 v2.0 的运行规则相同：

- schema 保留枚举值，validator 拒绝启用。
- 不写 executor 分支。
- 遇到即 `HALT`。

它们之后能否开放，取决于单独的设计文档。开放前至少需要满足：

| 前置条件 | `transfer` | `in_app_purchase` |
|---|---|---|
| 单次金额上限 | 必须 | 必须 |
| 每日累计上限 | 必须 | 必须 |
| 收款人或商品名称读回核对 | 必须（收款人姓名、账号尾号） | 必须（商品名、订阅周期） |
| 冷静期（审批后至少 N 秒才执行） | 必须 | 建议 |
| 审批卡片展示完整收款信息 | 必须 | 必须 |
| 额外的独立确认通道（不在 Agent 界面内完成） | 建议 | 不需要 |

`transfer` 的前置条件更严，因为它是诈骗和误转的高发路径（冒充客服、假投资、转错收款人），而且资金一旦发出几乎不可撤回。`in_app_purchase` 的风险较低，但目前没有明确使用场景。

## 11. 与现有代码的关系

- **TaskSpec v0 编译器已实现**（2026-12-04）：`og/taskspec.py` 的 `compile_taskspec(spec, profile)` 校验 `taskspec.v0` 字典，返回 `CompiledTask`（`ledger`、`limits`、`levels_allowed`、`forbid`、`intent` 原文）。`cycle.run_cycle` 直接消费 `ledger` 与 `limits`。编译失败抛 `TaskSpecError`，`code` 为：
  - `invalid`：格式、一致性、provenance 或 profile 词表错误。Host 必须修正。
  - `unsupported`：合法的 v0 规格，但该原型、等级、谓词或作用域还没有运行路径。
  - `ask_user`：预算高于默认值（第 6 节规则 2），Host 必须先问用户。
- **v0 范围**：`archetype` 仅 `collection`；`levels_allowed` 仅 `["L0"]`（L1、L3 需要审批通道，见 payment-enablement.md 第 5 项；L2、L4 无执行路径）；`scope` 仅 `brand` 且 hard；`predicates` 仅 `item_exists` 与 `distinct_witnesses`；`fact_observed`、`list_visible`、`state_equals` 与 `forbid_states` 返回 `unsupported`。
- **同款多杯规则**（10.2）：`item_exists` 的 `count` 默认为 1。count 为 1 编译为 `class_exists` 并绑定 witness；count ≥ 2 编译为一个 `class_count`，不绑定 witness。两个 attrs 相同且 count 都为 1 的条目拒绝编译，Host 须合并为一个 `count` 条目。
- **provenance**：每个绑定字段都要有条目（`scope.value`，以及每个 `predicates.<id>.attrs.<key>`），不能有多余条目。`scope.value` 必须是 hard。SkuBind 的来源取该槽位各 attr 中最弱的一个（`host_inferred` 优先，其次 `soft`）。
- **示例 B、C、D**（查价、叫车、浏览）的 `app` 没有对应的 profile，原样编译返回 `invalid`（app mismatch）。测试把它们的 `app` 换成 meituan 之后，才能看到原型和等级的 `unsupported` 规则，见 `tests/test_og_taskspec.py`。
- Host 侧（自然语言 → TaskSpec，第 7 节规则）不在 `og/` 内，由 Host 实现。编译器只做确定性校验，不读设备，也不发动作。
- `cycle.py` 的 `max_steps=8` 硬编码已改为读取 `limits`（`og/cycle.py` 的 `Limits`，终态 `BUDGET_EXHAUSTED`）。`guard.py` 中 checkout 的硬编码已在 2f 去掉（见下）。
- `scripts/project_replay.py` 的 `goal_for_session` 已删除（2g 已完成）。回放先读 run 下的 `task_spec.json`；没有的历史 run 从 `docs/og/baseline/goals.json` 取目标。
- `og/project.py` 与 `og/pick.py` 中的 Meituan 包名、`立即支付`、`重新加载` 等字面量，要移到 `profiles/meituan.json`（重构第 2 步）。**已完成**：`profiles/meituan.json` 已存在（2b/2c）。
- `og/guard.py` 对 `checkout` 返回的 `VERDICT_HALT` 要改为 `HANDOFF`（见第 2.2b 节）。**已完成**（重构第 2f 步：`guard.py` 产出 `VERDICT_HANDOFF`，`cycle.py` 终态为 `HANDOFF`）。
- 核心守门测试（`tests/test_og_purity.py`）会扫描 `og/` 与 TaskSpec 示例，禁止出现界面字面量和包名（重构第 1 步）。**已完成**。

## 12. 单设备互斥与排队（设计已定，实现暂缓，待办）

**背景**：一台手机同一时间只能被一个执行循环操作。两个 Host 同时点击会互相干扰（前台 App 被切换、点击落到错误页面）。当前 1.0 的 MCP 没有设备级互斥（已用 grep 确认；仓库里只有门店级的 `StoreLock`，它不是设备锁）。

**规则**：

1. **锁的粒度是设备**，以 `MANO_DEVICE_SERIAL` 为键，不是门店，也不是 stage。任务开始时获取，到达终态（`DONE`、`HALT`、`HANDOFF`、`BUDGET_EXHAUSTED`）时释放。
2. **忙碌即拒绝**：第二个 Host 请求同一设备时，立即返回 `DEVICE_BUSY`，附带当前持有者（任务 id、开始时间）和它在队列中的位置，告知「手机正在使用中」。被拒绝的请求不执行任何设备动作。
3. **排队等候**：被拒绝的请求进入该设备的 FIFO 队列，等前一个任务释放锁后，由 runtime 按顺序启动。Host 可以轮询或等待，不能自行重试抢锁。
4. **出队后重新观测**：排队任务开始前必须先 `observe`，确认屏幕与 TaskSpec 仍然匹配；不能沿用排队时的世界状态（呼应第 2.2 节的 Re-verify 原则）。
5. **审批暂停期间仍持有锁**：`PAUSED_FOR_APPROVAL` 不释放设备锁，否则其他 Host 可能在用户同意前改变屏幕。
6. **持有者失联**：锁必须带租约（lease）。超过 TTL 无心跳，才允许释放。超时释放必须记入 journal。

**未决**：

- 锁的存储位置：本地文件、journal，还是 MCP 进程内存。
- TTL 与心跳间隔。
- 队列上限与排队超时。
- 用户能否强制释放。建议允许，但必须记入 journal，且只能由用户通道触发。

**与 LangGraph 的关系**：这是资源互斥，不是图的并行。LangGraph 没有设备锁这个概念，需要我们自己实现。

## 13. 控制流参考：LangGraph（已定）

**决定**：不引入 LangGraph 依赖。需要设计控制图（例如第 15 节的多对象编排）时，参考它的机制，不直接使用它的运行时。

**采纳为设计约束的规则**（来自 LangGraph 官方文档）：

1. **恢复时节点从头重跑**。中断前的代码会再执行一遍，所以中断前的副作用必须幂等。适用于 `PAUSED_FOR_APPROVAL`。
2. **不把暂停点包在 try/except 里，不在循环里暂停**。需要重复询问时，用条件回路回到同一节点。
3. **中断后、执行变更前，重新读取外部状态**。与第 2.2 节的 Re-verify 一致。
4. **审批在图外时，恢复值只是回执，不是决定**。决定与权限检查都在提交点由 runtime 完成。
5. **子图是隔离单元**：每个子对象的中断、状态和重试互不干扰。用于第 15 节。

**不采纳**：把 LangGraph 的 checkpointer 当作唯一的持久化。我们以 journal 作为审计依据，checkpoint 只作为恢复辅助。

**何时参考**：出现多对象编排（第 15 节）时，再设计控制图。在此之前不设计。

## 14. 角色边界：Host / mau / Grounder / L0（已定，细节待确认）

| 角色 | 是什么 | 可以做 | 不能做 |
|---|---|---|---|
| **Host** | Cursor 里的模型与 agent | 编译 TaskSpec，提出意图，决定下一步目标，向用户回话 | 写证据（witness、门店锁、完成判定）；写审批决定（`approval.decision`）；绕过 `forbid` |
| **mau** | runtime：Ledger、Guard、cycle、journal | 维护状态，判定 surface，守门，绑定 witness，锁定门店，生成审批，写 journal | 替用户批准 L1+ 动作 |
| **Grounder** | VLM，从截图提议目标 | 提议点击位置或目标元素 | 决定是否执行；直接点击 |
| **L0** | 设备动作层（tap、swipe、type_text 等） | 唯一能发出设备动作的出口，执行前检查 `forbid`、等级、审批状态 | 执行未经审批的 L1+ 动作；执行被 `forbid` 的动作 |

**LangGraph 替代不了的部分**：LangGraph 提供编排（节点、边、状态、中断、恢复），但它不判断一个动作是否安全，也不防止 Host 伪造审批。所以上表的边界必须在代码里实现，与编排框架无关。

**需要保留**：
- Host 不能写证据和审批的边界。这是 TaskSpec 与 Ledger 的核心。
- Grounder 只提议、不执行的边界。
- L0 作为唯一设备出口和守门点。

**需要确认是否简化**：
- 1.0 里 Host 逐步携带 TaskState、拼接 ResumeSpec 的做法。如果 2.0 的 runtime 用 journal 保存状态，Host 只需要 run id 就能续跑，这部分可以简化。
- 1.0 允许 Host 直接调用 L0 tap（有配额，STUCK 后受限）。2.0 应禁止，或仅限调试，需要决定。

## 15. 多对象任务（未决）

**问题**：TaskSpec v0 只描述一个对象。B 类任务（例如：一次订机票、订酒店、买门票）需要"任务 → 多个对象"，每个对象有自己的 `app`、原型、谓词和审批。

**单机结论**：一台手机是串行资源，多对象任务按**依赖感知的串行队列**执行。
- 按拓扑序出队。后面的项可以读取前面项的结果（例如酒店日期取决于航班到达时间）。
- 每次出队前重新 `observe`，不沿用排队时的世界状态。
- 每完成一项，写 journal。恢复时从队首继续。
- 对象递归（子对象压回队列）在数据层允许 parent/child 引用，实现暂缓，等 B 类出现再做。
- 只有多个 Host 或多台设备时才会出现真正的并行，那时由第 12 节的设备锁处理。

**规则**：禁止把"计数"映射到"有序槽位"。1.0 的加购启发式（按加购次数映射到第 N 个槽位）在以下情形需要重新检查：加购槽位超过 2 个，或出现新的非加购中间阶段。2.0 不使用计数映射，改用 witnesses 绑定。

**未决**：
- 对象之间的依赖如何表示（TaskSpec 内声明，还是由 Host 编译时计算拓扑序）。
- 每个对象的审批是否独立，还是整个任务共用一次审批。
- 队列持久化在哪里（与第 12 节的锁存储位置一起决定）。
