# 半页操作合同（mau 复盘）

挂了或墙爆，只答三问；基线表只记这三栏。其余（OAS、相位、多臂）是放大镜，不另开流程。

## 两分（先分清再归因）

| | **必须成立** | **怎么做** |
|--|--------------|------------|
| 是什么 | 契约、success 针、验车、停支付 | 拆枪、hints、VLM、改搜、force |
| 谁写 | mau 闸 / Host 合同 | Host 编排 / Grounder |
| 假完成 | 无抽屉/`verify` 证据 → 不算过 | `GOAL_REACHED` 字符串不够 |

## 三问

**1. 成了没有、凭什么信？**  
开购物车抽屉（或等价行列表）→ `verify_cart` / 截图两行 SKU（含冰/热）。  
禁：裸「已添加N件」、列表 chrome、未看图的 success。见支付/`立即支付` → 停（BACK），标停支付。

**2. 时间/步数花在哪？**  
记：`wall`、枪数、`mau_run_Σ` / `host_gap_Σ` / `post_stop_Σ`（墙三分）；可选一句 `cost_report.narrative`。  
幸福路径：≤5 枪、墙≲220s、host_gap≪60s、mau 主导。

**3. 下一刀砍谁？（主因四选一）**

| 桶 | 何时 | 下次动谁 |
|----|------|----------|
| **device** | dump/ADB/串口/屏/IME；`-32001` 且 `trace.jsonl` 可续 | Reload / resolve-serial / 醒屏 / IME |
| **model** | 点错、规格错、误开结算、同屏空转 | 收 hints/goal；看图纠 |
| **policy** | 闸误判、内置早停、针过严/过宽（须改 mau） | 改 preflight/success/verify；或合法 `force_stage`×1 |
| **host** | 不 echo `resume.do`、可见仍改搜、L0 主环、大 gap、success 设松、假 GOAL 当产品过 | 纪律：echo do、list-first、短枪、开抽屉验 |

**归因硬规则：** 主因 = **最小修复面**（改 Host 纪律能消 → host；必须改 mau → policy；必须换点选/提示 → model）。  
假 GOAL：先问 success 谁写的。`-32001`：有 `resume_from_trace` 可续 → device；无视 resume 冷启 → host。单主因；次因可注。

## 填表一行（复制）

```text
trace_id=…  status=…  证据=verify|抽屉|截图|停支付
wall=…s  枪=…  mauΣ=…  gap=…  post=…
主因=device|model|policy|host  次因=…  下次=…
```

挂了 → 答 1→2→3 填一行。过了 → 只更新问 2 的数；问 3 空。

**槽位进度（Phase AG）：** `GOAL_REACHED` ≠ `completed_slots`。加购槽须 `needs_verify` → `commit_slot`/`verify_cart` VERIFIED 后才写入；见 `docs/plan-next.md` Phase AG。
