# 支付执行（L1 transactional）开启清单

Status: **未开始**。v2.0 首版不执行支付，只做到「停在支付前」（`HANDOFF`）。
Last updated: 2026-12-02。
相关文档：[taskspec.md](taskspec.md)（第 2、2.2a、2.2b、9、10 节）。

这份文档记录的是：v2.0 首版为什么停在支付前、将来开启支付要改哪些地方、以及开启前必须满足的条件。后续有人接手时，先读这一份。

---

## 1. 当前决定（已定）

| 决定 | 内容 |
|---|---|
| 美团「立即支付」的等级 | **L1 transactional**。下单和付款在同一个按钮上，附着在业务承诺（这笔订单）上。 |
| v2.0 首版行为 | 任务走到结算页后**不点击**，返回终态 `HANDOFF`，由用户自己点击。 |
| 首版 L1 执行范围 | 只做「叫车」（不含付款）和「停在支付前」。 |
| `transfer` | **暂不开放**。不是永久禁止。validator 拒绝启用，没有执行分支。 |
| `in_app_purchase` | **暂不开放**。同上。 |
| L4 独立资金移动 | v2.0 不开放。只包括转账、红包、收款码、打赏、内购、会员、充值等没有业务承诺的资金流动。 |
| 审批粒度 | 每次只对**一笔**支付有效（`single_use: true`）。不做 24 小时批量授权。 |

### 为什么这样定（参考的产品）

- **Meta Muse**：购买、付款、转账前都要用户批准，批准卡片显示总价。下单和付款是一次批准。[Meta 帮助中心](https://www.meta.com/help/superintelligence/1436362127544482/)
- **Grok Bot**：购买前显示商户、商品、总价并要求批准，但存进 Vault 的卡可以直接结账，不逐笔批准；批量支付可以有 24 小时整体批准。我们不采用后两点。[Grok 审批文档](https://docs.x.ai/grok-bot/approvals-security-and-privacy)、[Vault 文档](https://docs.x.ai/grok-bot/vault)
- **豆包手机助手**：点外卖、打车可以由 agent 完成，付款环节交还用户；转账由用户手动完成；2026-10-21 起主动限制银行、支付类 App。[第一财经实测](https://www.yicai.com/news/103366765.html)、[EastFrontier](https://eastfrontier.com/2026/10/22/bytedances-doubao-phone-agent-blocks-itself-from-banking-and-payment-apps/)

我们的 v2.0 首版取豆包的「停在支付前」，开启执行时取 Muse 的「一笔一审批、显示总价」。

---

## 2. 当前代码的位置（v2.0 首版的基线）

| 位置 | 现状 | 开启支付时的处理 |
|---|---|---|
| `src/mano_android_use/og/project.py:334` | `checkout = has("立即支付") or has("去支付") or has("确认付款") or has("提交订单")` | 保留检测，但要标注这是 `side_effect.commit` + `carries_payment`，不是单纯的「checkout 页」 |
| `src/mano_android_use/og/project.py:346-347` | 设置 `surface = "checkout"` | 新增 `checkout_snapshot` 读金额、商户、商品、支付方式 |
| `src/mano_android_use/og/project.py:327-332` | `captcha` 只覆盖身份核验和滑块 | 新增 `payment_auth` surface（支付密码、指纹、人脸、验证码） |
| `src/mano_android_use/og/guard.py:57-58` | `checkout` → `VERDICT_HALT` | v2.0 首版改为 `HANDOFF`；开启后改为 `PAUSED_FOR_APPROVAL` |
| `src/mano_android_use/og/cycle.py:9, 107-108` | `HALT` 结束循环 | 新增 `HANDOFF` 终态；开启后新增 `PAUSED_FOR_APPROVAL` 分支 |
| `src/mano_android_use/safety.py:15-21` | 1.0 的闸门，拒绝含「立即支付」「确认付款」「提交订单」「去支付」的 tap | **保留**。v2 有独立闸门，不能靠删除它来开支付 |
| `src/mano_android_use/tree.py:304-310` | 1.0 的 tree 快捷点击过滤了这些词 | **保留** |
| `src/mano_android_use/stage_preflight.py:196, 363, 383, 415` | 1.0 的 `forbid_labels` 包含「立即支付」「确认支付」 | **保留** |
| `src/mano_android_use/host_slots.py:25` | 1.0 的 `DEFAULT_BANNED_HINTS_ON_ACQUIRE_DONE` 包含「支付」「提交订单」 | **保留** |

**注意**：1.0 的 MCP 路径会主动拒绝这些词，这是既有的安全防线。v2 的执行路径是独立的，开启支付不影响 1.0 路径，也不应该修改 1.0 的这些规则。

---

## 3. 开启支付的改动清单

按依赖顺序排列。每一项写明了目标文件和验收条件。

### 第一批：只读与校验（可以先做，不改变行为）

**1. 新增 profile**
- 目标：`profiles/meituan.json`（已存在，重构第 2b 步已建）。这里只需增加「立即支付」的 `side_effect.commit` 与 `carries_payment` 映射。
- 内容：「立即支付」affordance 映射为 `side_effect.commit` + `carries_payment: true`；`payment_capability: "transactional"`。
- 验收：profile 能被 validator 加载；`og/` 核心代码里不出现「立即支付」等字面量（由 `tests/test_og_purity.py` 检查）。

**2. 结算快照 extractor**
- 目标：`og/project.py` 新增 `checkout_snapshot`。
- 字段：`amount_cny`（应付金额）、`merchant`、`items`、`payment_method`（默认支付方式）、`address`、`time`（预约时间，如有）。
- 验收：用 `runs/` 里现有的结算页 XML 做回放测试；字段缺失时返回 `None` 而不是猜测。
- 已知风险：金额在 XML 里的位置可能因 App 版本变化，需要多份样本。

**3. TaskSpec 校验**
- 目标：validator 检查 `payment_capability == "transactional"` 且 `levels_allowed` 含 `L1`；`transfer` 与 `in_app_purchase` 的 `payment_capability` 或 `levels_allowed` 含 L4 时拒绝启动。
- 验收：对应的单元测试。

### 第二批：审批链路（需要新增状态，但默认关闭）

**4. 审批对象与存储**
- 目标：`approval` 对象，字段：`request_id`、`level`、`action_class`、`decision`（`pending` / `approved` / `denied` / `expired`）、`payload_sha256`、`payload_snapshot`、`decided_at`、`expires_at`、`single_use`。
- 落盘：`runs/<id>/task_spec.json` 的 `approval` 字段，以及 `runs/<id>/approvals/<request_id>.json`。
- **关键约束**：`decision` 只能由用户的审批通道写入。模型和 Host 不能写 `approved`。
- 验收：Host 或模型尝试直接写 `approved` 时被拒绝；过期后不能再执行；同一个 `request_id` 不能用两次。

**5. 审批通道（最大的未决问题）**
- 目标：让用户在 App 外的界面点「同意 / 拒绝」，并把结果写入 `approval.decision`。
- 未决：通道形式（MCP 工具 / 本地 CLI 确认 / 手机通知）、以及如何保证只有用户能触发。
- 验收：通道的写入来源可以审计；模型无法伪造。
- **这一项没有设计，开启支付前必须先定**。

**6. `PAUSED_FOR_APPROVAL` 状态**
- 目标：`og/cycle.py` 遇到 L1 动作时（即「立即支付」）不直接点击，而是生成 `approval`（`decision: pending`）并暂停。
- 用户同意后：进入第 7 步的重验。拒绝：`HALT(denied)`，不重试。
- 验收：未审批时不会调用 `device.tap`；拒绝后不执行。

**7. 点击前重验（TOCTOU 防护）**
- 目标：点「立即支付」前，重新读取结算页，重算 `payload_sha256`。
- 规则：金额、商户、商品、支付方式任何一项变化 → 作废本次审批，重新生成卡片，**不执行**。过期 → `expired`，不执行。
- 验收：构造「审批后金额变化」的回放样本，确认不点击。

### 第三批：支付认证与读回（开启执行前必须完成）

**8. 支付认证拦截**
- 目标：新增 `payment_auth` surface，覆盖支付密码、指纹、人脸、短信验证码、银行卡验证。
- 规则：命中即 `NEED_HUMAN`，不输入、不绕过。这一条与审批无关，即使审批已同意也不变。
- 验收：用支付认证页面的 XML 样本（需要收集）测试。
- 已知风险：目前没有这些页面的样本，需要用户在真机上采集。

**9. 点击后读回**
- 目标：点击后确认进入订单详情或支付结果页；记录订单号或失败原因。
- 规则：读回失败时（如停在未知页面），返回 `NEED_HUMAN`，不重试点击。
- 验收：成功和失败两种结果都有样本。

### 第四批：灰度与测试

**10. 测试**
- 覆盖：哈希一致性、TOCTOU 变化后作废、支付认证拦截、审批过期、拒绝后不执行、单次使用、审批不能由模型写入。
- 真机测试：只用小额订单（例如 1 元以内的商品，如果 App 允许），且用户在场确认每一步。

**11. 灰度开关**
- 目标：配置项（如 `MAU_OG_ENABLE_L1_TRANSACTIONAL=0`），默认关闭。
- 规则：关闭时行为与 v2.0 首版一样（`HANDOFF`）。开启需要显式设置，并记录在 run 的 `task_spec.json` 里。

---

## 4. 开启的前置条件（全部满足才能打开灰度开关）

- [ ] 第一批 1–3 项完成，测试通过
- [ ] 第二批 4–7 项完成，测试通过
- [ ] 第三批 8、9 项完成，支付认证页面样本已采集
- [ ] 审批通道（第 5 项）设计已经评审
- [ ] 真机小额测试通过，且用户在场确认
- [ ] 1.0 的安全闸门（第 2 节）保持不变

---

## 5. 开启 `transfer` / `in_app_purchase` 的额外条件

这两类不在本文档的开启范围内，需要单独的设计文档。前置条件见 [taskspec.md](taskspec.md) 第 10.1 节，至少包括：

- 单次金额上限、每日累计上限
- 收款人或商品名称的读回核对
- 冷静期（审批后至少 N 秒才执行）
- 审批卡片展示完整收款信息
- `transfer` 额外建议独立的确认通道（不在 Agent 界面内完成）

---

## 6. 未决问题

| # | 问题 | 为什么重要 |
|---|---|---|
| 1 | 审批通道的形式（第 3 节第 5 项） | 没有它就无法做 L1 执行，是最大的阻塞项 |
| 2 | 金额、商户等字段的 XML 位置是否稳定 | 决定 extractor 的可靠性和 TOCTOU 的准确性 |
| 3 | 支付认证页面的样本从哪里来 | 没有样本就无法验证第 8 项 |
| 4 | 叫车后自动扣款（免密）是否要在审批卡片里展示 | 这笔扣款发生在 run 之外，用户需要知情 |
| 5 | `in_app_purchase` 的使用场景是什么 | 没有场景就不值得设计 |

---

## 7. 相关的代码状态快照（2026-12-02）

- `og/` 下已有：`ledger.py`、`project.py`、`guard.py`、`pick.py`、`cycle.py`。
- `og/guard.py` 的 `checkout` 仍返回 `VERDICT_HALT`，尚未改为 `HANDOFF`。
- `profiles/meituan.json` 已存在；没有 `profiles/didi.json`，没有 `apps/` 目录，没有审批通道，没有 `payment_auth` surface。
- 未提交的改动：M2（`og/guard.py`、`og/pick.py`、`og/cycle.py`、`tests/test_og_cycle.py`、`og/ledger.py`），以及 `docs/og/` 下的文档。
