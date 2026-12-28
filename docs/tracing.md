# mau 日志规范（tracing v2）

本规范定义 1.0 通道的本地追踪格式。落地顺序见 [`plan-next.md`](plan-next.md) Phase AP。

**范围：** 1.0 的 MCP 工具和 CLI 命令。og 2.0（`og_run`、`og_inspect`、`debug_act` 及其脚本）长期挂起，不接入本规范。

## 1. 术语

层级是 **thread → trace → run**。

| 术语 | 含义 | 例子 |
|------|------|------|
| **thread** | 一个用户任务，包含多条 trace | 「点两杯瑞幸」 |
| **trace** | 一次 MCP 或 CLI 调用 | 一次 `android_run`、一次 `verify_cart`、一次单独的 `tap` |
| **run** | trace 里一个有开始和结束的操作，可以嵌套 | 根 `android_run`、`step`、`observe`、`grounder`、`tap` |
| **event** | 某个时刻发生的判断或状态变化，挂在一个 run 上 | `tree_shortcut_miss`、`act_verify_failed` |
| **feedback** | 事后对某条 trace 的评价 | `verify_cart` 的结论 |

```text
thread  t-luckin-01
├─ trace  20261228-181000-a1b2c3   android_run（根 run，chain）
│  └─ step（chain）
│     ├─ observe（tool）
│     ├─ grounder（chain）
│     │  ├─ grounder_call（llm）
│     │  └─ normalize_action（parser）
│     └─ tap（tool）
└─ trace  20261228-181140-d4e5f6   verify_cart（根 run，chain）
```

判断标准：有耗时、有输入输出的操作记成 run；瞬时的判断或状态变化记成 event。

工具名 `android_run`、`android_run_plan` 和 CLI `mau run` 保持不变，这里的 run 是动词。

### 与 LangSmith 的对应

| mau | LangSmith |
|-----|-----------|
| `thread_id` | thread |
| `trace_id` | trace |
| `run_id` / `parent_run_id` | run id / `parent_run_id` |
| `run_type` | `run_type` |
| `start_ms` / `end_ms` | `start_time` / `end_time` |
| `usage.input_tokens` / `usage.output_tokens` | `usage_metadata` |
| `metadata.ls_provider` / `ls_model_name` | 同名 |
| 截图、XML 路径 | attachments |

不使用 `retriever` 和 `prompt` 两种类型。业务事件名和业务终态（`GOAL_REACHED`、`STUCK` 等）保留原名。

LangSmith 导出挂起（2026-12-29）。本机只写 `trace.jsonl`，不上传。

## 2. ID

| ID | 格式 | 唯一范围 |
|----|------|----------|
| `thread_id` | `t-YYYYMMDD-HHMMSS-xxxxxx`；Host 传入时只允许 `[A-Za-z0-9_-]{1,64}` | 全局 |
| `trace_id` | `YYYYMMDD-HHMMSS-xxxxxx`，沿用旧目录编号格式 | 全局 |
| `run_id` | `r-0001` 起递增 | 单条 trace 内 |

`thread_id` 会用作目录名，非法值直接拒绝。

## 3. 记录格式

`trace.jsonl` 每行一个 JSON 对象，UTF-8，中文不转义。每行都带 `schema_version: 2` 和 `kind`。

### 3.1 run

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | int | 固定 `2` |
| `kind` | string | 固定 `"run"` |
| `thread_id` | string | 所属任务 |
| `trace_id` | string | 所属调用 |
| `run_id` | string | 本操作 |
| `parent_run_id` | string \| null | 父操作；根 run 为 `null` |
| `name` | string | 操作名，见第 5 节 |
| `run_type` | string | `chain` / `llm` / `tool` / `parser` |
| `start_ms` | int | 墙上时间，epoch 毫秒 |
| `end_ms` | int | 墙上时间，epoch 毫秒 |
| `duration_ms` | int | 单调时钟测得的耗时 |
| `status` | string | `ok` / `error` / `skipped` |
| `inputs` | object | 输入 |
| `outputs` | object | 输出 |
| `error` | object \| null | `{code, message, source}` |
| `usage` | object \| null | `{input_tokens, output_tokens}`，只写在 `llm` run 上 |
| `metadata` | object | 附加属性 |
| `tags` | string[] | 标签 |

run 在结束时写入，所以子 run 排在父 run 前面。读取方按 `parent_run_id` 重建树，同级按 `start_ms` 和 `run_id` 排序。

### 3.2 event

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | int | 固定 `2` |
| `kind` | string | 固定 `"event"` |
| `thread_id` | string | 所属任务 |
| `trace_id` | string | 所属调用 |
| `run_id` | string | 事件所属的 run |
| `ts_ms` | int | 墙上时间，epoch 毫秒 |
| `event` | string | 事件名 |
| `data` | object | 事件内容 |

### 3.3 feedback

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | int | 固定 `2` |
| `kind` | string | 固定 `"feedback"` |
| `thread_id` | string | 所属任务 |
| `target_trace_id` | string | 被评价的 trace |
| `source_trace_id` | string \| null | 产生评价的 trace，如 `verify_cart` |
| `ts_ms` | int | 评价时间 |
| `key` | string | 如 `verify_cart`、`commit_slot`、`human` |
| `value` | string | 结论，如 `VERIFIED` |
| `comment` | string | 可选说明 |

feedback 写入 `traces/<thread_id>/feedback.jsonl`。

- `verify_cart` 和 `commit_slot` 结束后自动写入，`value` 是这次调用的 `status`。`ERROR` 不写。
- 被评价的是同一 thread 里最近一条已结束的 `android_run` 或 `android_run_plan`；有相同 `stage` 的优先。thread 里还没有这样的 trace 时不写。
- 人工评价用 `mau trace-feedback <trace_id> <value> [--key human] [--comment ...]`。
- `mau trace --thread` 会列出 feedback。

### 3.4 取值

**`run_type`**

| 值 | 用途 |
|----|------|
| `chain` | 编排多个子操作：根调用、`stage`、`step`、`grounder`、`explore_list`、`verify_cart` |
| `llm` | 一次模型请求 |
| `tool` | 一次设备读写：`observe`、`tap`、`swipe`、`type_text`、`press`、`launch` |
| `parser` | 把模型原始回复解析成动作 |

**`status`**

| 值 | 含义 |
|----|------|
| `ok` | 操作正常结束 |
| `error` | 操作失败，`error` 必填 |
| `skipped` | 操作被拦截或跳过，没有执行 |

根 run 的业务终态写在 `outputs.status`。只有 `ERROR` 映射为 `status=error`；`GOAL_REACHED`、`STUCK`、`TIME_BUDGET`、`BUDGET_EXCEEDED`、`NEED_HUMAN`、`BLOCKED_BY_POLICY`、`CONTEXT_MISMATCH` 都是正常返回的业务结果，记 `ok`。

**`error`**

```json
{"code": "ACT_ERROR", "message": "…", "source": "device"}
```

`source` 沿用 [`failure-taxonomy.md`](failure-taxonomy.md) 的四桶：

| `source` | 何时 |
|----------|------|
| `device` | ADB、截图、dump、输入法、设备动作失败 |
| `model` | 模型请求失败、回复无法解析 |
| `policy` | mau 内部闸或内部异常 |
| `host` | 调用参数非法 |

`message` 截断到 800 字符。

## 4. 目录

```text
traces/
└─ <thread_id>/
   ├─ feedback.jsonl
   ├─ prompts/<sha256 前 12 位>.txt
   └─ <trace_id>/
      ├─ trace.jsonl
      ├─ step-01-r-0003.png
      ├─ step-01-r-0003.xml
      └─ step-01-r-0003-som.png
```

- 根目录由 `MAU_TRACES_DIR` 指定，默认 `traces/`。`traces/` 加入 `.gitignore`。
- 会话保存 `traces_root`，不再用 `trace_dir.parent` 推算根目录。
- 附件路径相对 `trace_dir` 记录。
- 每次 `observe` 生成唯一文件名 `step-<NN>-<run_id>.png` / `.xml`。保留 `step-` 前缀，按 `step-*.xml` 查找的读取方仍能找到文件。
- ADB 后端的文件名由 mano Core 写死为 `step-NN.png`。Core 不改，由 mau 在采集后把文件移到唯一文件名。
- 唯一文件名只在打开了 trace 且 `MAU_TRACE` 不为 `off` 时使用；og 等不追踪的调用仍用 `step-NN`。
- 阶段 6 之前，`thread_id` 由会话自动生成，目录结构从一开始就固定。

## 5. run 清单

### 5.1 根 run

每次下列调用开一条 trace，根 run 的 `name` 就是工具名。

| 根 run | `run_type` | CLI |
|--------|-----------|-----|
| `android_run` | `chain` | `mau run` |
| `android_run_plan` | `chain` | `mau run-plan` |
| `explore_list` | `chain` | `mau explore-list` |
| `verify_cart` | `chain` | `mau verify-cart` |
| `commit_slot` | `chain` | `mau commit-slot` |
| `propose_action` | `chain` | `mau propose` |
| `find` | `chain` | `mau find` |
| `observe` | `tool` | `mau observe` |
| `launch_app` | `tool` | `mau launch` |
| `tap` | `tool` | `mau tap` |
| `swipe` | `tool` | — |
| `type_text` | `tool` | `mau type` |
| `press_button` | `tool` | `mau press` |

`doctor`、`ready`、`journal_tail`、`slot_peek`、`resume_from_trace`，以及 CLI `trace`、`trace-stats`、`trace-clean`、`trace-feedback`、`kpi`、`slot-next` 不开 trace。

没有打开的 trace 时，设备操作和事件不写入 `trace.jsonl`，避免混进上一条 trace。

单独调用 `tap` 这类设备操作时，根 run 就是这次设备操作本身，不再套一层同名子 run。

`inputs` 记录实际生效的调用参数。`android_run` 至少包括 `goal`、`tree_hints`、`success_check`、`max_steps`、`wall_budget_ms`、`package`、`cold_start`、`slot_id`、`slots_path`、`context_forbid_labels`、`context_expect_any`、`force_stage`。`progress_json` 只记录解析后的摘要。

`outputs` 记录业务 `status`、`reason`、`steps`。

`metadata` 包括：

| 键 | 说明 |
|----|------|
| `stage` | Host 传入的阶段名；未传时用 `slot_id` |
| `entry` | `mcp` / `cli` / `library`（直接调用 `android_run` 或 `android_run_plan` 函数） |
| `mau_version` | 包版本 |
| `git_commit` | 能读到时记录 |
| `mcp_rev` | `MCP_REV` |
| `model` | Grounder 模型 |
| `device` | 设备指纹 |
| `config` | 影响行为的开关，如 `MAU_OBSERVE_BACKEND`、`MAU_TRACE` |

### 5.2 内部 run

| `name` | `run_type` | 父 run | 主要字段 |
|--------|-----------|--------|----------|
| `stage` | `chain` | `android_run_plan` | `metadata.stage`、`outputs.status` |
| `step` | `chain` | `android_run` 或 `stage` | `metadata.step`、`via`、`act_class`、`target_key`、`guard_code`、`action_fp`、`skip_reason`、`failure_reason` |
| `observe` | `tool` | 当前 run | `inputs.capture_mode`；`outputs.package`、`summary`、`summary_stale`、`stability`、`screenshot`、`xml`；`metadata.observe_backend`、`screenshot_ms`、`xml_ms`、`skew_ms`、`capture_attempt` |
| `ui_refresh` | `tool` | 设备动作 | 仅在真正执行 dump 时记录 |
| `launch` | `tool` | 当前 run | `inputs.package`、`cold`；`outputs.mode` |
| `tap` | `tool` | 当前 run | `inputs.xy`、`target_label` |
| `swipe` | `tool` | 当前 run | `inputs.from`、`to`、`swipe_ms`、`target_label` |
| `type_text` | `tool` | 当前 run | `inputs.text`、`target_label` |
| `press` | `tool` | 当前 run | `inputs.button` |
| `grounder` | `chain` | `step` 或 `propose_action` | `inputs.image`；`outputs.action`；`metadata.attempts` |
| `grounder_call` | `llm` | `grounder` | 见第 6 节 |
| `normalize_action` | `parser` | `grounder` | `inputs.call_run_id`；`outputs.action` |
| `explore_list` | `chain` | `step`（内嵌时） | 结论写入 `outputs` |
| `verify_cart` / `verify_surface` | `chain` | `commit_slot`（内嵌时） | 结论写入 `outputs` |

设备动作的 `outputs` 统一为 `ok`，`metadata` 统一带 `via` 和 `act_ms`。`act_ms` 只表示 ADB 执行时间，`duration_ms` 覆盖整个动作，包括刷新 UI 和安全检查。

被安全闸或编排闸拦截的动作记 `status=skipped`，`outputs.code` 写拦截码。

### 5.3 字段拆分

| 旧字段 | 新字段 |
|--------|--------|
| `hint`（控件名） | `inputs.target_label` |
| `hint`（整段目标） | 不再重复写，目标只在根 run 的 `inputs.goal` |
| `skip_reason` 表示跳过 VLM | `metadata.skip_reason` |
| `skip_reason` 表示校验失败（`act_verify_*`、`guard_deny`、`guard_noop`、`unsupported_action`） | `metadata.failure_reason` |

## 6. 模型调用

一次 `Grounder.propose` 是一个 `grounder` run。每次模型请求是一个 `grounder_call`，随后的解析是同级的 `normalize_action`。

**`grounder_call.inputs`**

| 键 | 说明 |
|----|------|
| `system_prompt_ref` | 相对 thread 目录的 `prompts/<hash>.txt`，同一 thread 只存一份 |
| `messages` | 除 system 外的文本消息，含重试时追加的 assistant 和 user 消息 |
| `image` | 送入模型的原图或 SoM 图路径 |
| `image_prep` | `resized`、`max_edge` |
| `params` | `temperature`、`max_tokens`，以及 `thinking` 等非敏感参数 |

**`grounder_call.outputs`**：`raw` 为模型原始回复。

`MAU_TRACE=basic` 时，`inputs.messages` 和 `outputs.raw` 分别替换为 `messages_chars` 和 `raw_chars`。

**`grounder_call.usage`**：这一次请求的 token 增量。

**`grounder_call.metadata`**：`ls_provider`（`dashscope` / `zhipu`）、`ls_model_name`、`attempt`（从 1 开始）、`http_retries`、`calls`（计入调用次数的请求数）。

网络失败的那次请求记 `status=error`。解析失败记在 `normalize_action` 上，`grounder_call` 本身仍是 `ok`。

不记录 base64 图片、API key 和请求头。

## 7. 旧事件归类

1.0 不再写 `journal.jsonl`。下表说明每个旧事件在 `trace.jsonl` 里的去向。

### 7.1 并入 run

| 旧 `event` | 去向 |
|------------|------|
| `begin_run` | 根 run 开始 |
| `device_fingerprint` | 根 run `metadata.device` |
| `device_fingerprint_error` | 根 run `error` |
| `android_run_step` | `step` run |
| `android_run_stop` | 根 run 或 `stage` run 的 `outputs` |
| `propose_step` | `propose_action` 根 run |
| `l0_step` | 对应设备动作 run |
| `observe` | `observe` run |
| `launch` | `launch` run |
| `tap` | `tap` run |
| `swipe` | `swipe` run |
| `act` | `type_text` 或 `press` run |
| `tap_blocked`、`swipe_blocked`、`act_blocked` | 对应动作 run，`status=skipped` |
| `act_error` | 对应动作 run，`status=error` |
| `explore_list` | `explore_list` run |
| `verify_cart` | `verify_cart` run |

### 7.2 保留为 event

| 类别 | 事件 |
|------|------|
| 预检 | `screen_preflight`、`stage_preflight`、`stage_preflight_bypassed` |
| 观察 | `observe_backend_fallback`、`observe_degrade`、`uiautomator_reap`、`stale_frame_refresh`、`ui_refresh_skipped`、`ui_refresh_error`、`size_refresh_error` |
| 编排 | `explore_embed_skipped`、`tree_shortcut_miss`、`act_grace_skip_unchanged`、`unchanged_recover`、`early_stop_recover`、`stall_warning`、`action_skipped`、`act_verify_failed` |
| 闸 | `orchestration_gate_arm`、`orchestration_gate_disarm`、`l0_after_stuck_consume`、`l0_blocked_after_stuck`、`l0_force_after_stuck` |

未在表中的新事件默认作为 event 转发，不丢弃。

## 8. trace 边界与 thread

- 每次第 5.1 节的调用开一条新 trace。
- `android_run_plan` 是一条 trace，每个阶段是一个 `stage` run。
- 开 trace 只切换日志目录。STUCK 后的 L0 闸仍只由 `android_run` 和计划阶段解除，单独的 `tap` 开新 trace 时不能解除它。
- 设备指纹在会话内缓存，只在 `android_run` 和 `android_run_plan` 开始时刷新。还没有缓存时，`metadata.device` 只记 `serial`。
- 未指定目标时，`resume_from_trace`、`mau trace`、`mau kpi` 取最近一条 `android_run` 或 `android_run_plan` 的 trace；没有时才取最近的任意 trace。
- `MAU_TRACE=off` 时仍按调用切换目录，只是不写 `trace.jsonl`；`android_run` 结束时仍写一份 `trace.json` 汇总。
- 各根调用接受可选的 `thread_id`、`stage`、`new_thread`。
- 传了 `thread_id` 就用它；`new_thread=true` 新建；都没有时沿用会话当前值，会话里也没有就新建。
- CLI 对应参数是 `--thread-id`、`--stage`、`--new-thread`。非法 `thread_id` 返回 `BAD_THREAD_ID`，不执行调用。
- `task_patch` 和 `resume` 带上 `thread_id` 和 `trace_id`，`resume_from_trace` 能恢复 `thread_id`，并写进 `mcp_hint`。MCP `resume_from_trace` 会把会话切回这个 thread。
- `mau trace --thread <thread_id>` 汇总该 thread 每条 trace 的耗时、token 和调用间隔 `gap_ms`；加 `--json` 输出原始数据。

### 成本统计

- `cost_report` 从 `trace.jsonl` 计算，字段不变。`observe_ms`、`grounder_ms`、`act_ms` 分别是 `step` 下对应子 run 的耗时之和，`step_ms` 是 `step` 自身的耗时。
- `total_ms` 是这次 `android_run` 或 `stage` 实际经过的时间，所以可能大于三个阶段之和。
- token 取自各 `grounder_call` 的 `usage`。
- 没有打开的 trace 或 `MAU_TRACE=off` 时，退回按 history 计算。
- `mau trace` 在耗时表后附上 run 树；`--json` 额外带 `runs`。

### 读取方

| 读取方 | 来源 |
|--------|------|
| `resume_from_trace` | `observe` run 的 `summary`、`package`，以及 `android_run` / `stage` 的 `outputs.status`。根 run 还没写完时用 `step` 的 `outputs.stop`。上次目标放在 `last_goal`，不会自动当作下一次的目标 |
| `mau trace` / `mau kpi` | 由 `step` run 算出的步骤行；`tree_shortcut_miss` 取自 event |
| `journal_tail` | 当前 trace 最后 N 条 `trace.jsonl` 记录；没有记录时返回内存里的事件 |

有 `trace.jsonl` 的 trace 不再另写 `trace.json`。

### 跨任务汇总与清理

- `mau trace-stats [--days 7]`：统计时间窗内的 thread 数、trace 数、`android_run` 成功率（`GOAL_REACHED` 占比）、耗时 p50/p95/max、每次有模型调用的 trace 的平均 token，以及 feedback 计数。计划里的每个 `stage` 算一次。`--days 0` 统计全部。
- `mau trace-clean --days N`：列出超过 N 天没有活动的 thread 目录；加 `--apply` 才删除。只处理含 `trace.jsonl` 的 thread 目录，旧 `runs/` 不动。

## 9. 开关与隐私

| `MAU_TRACE` | 行为 |
|-------------|------|
| `off` | 不写 `trace.jsonl`；设备截图仍按原流程落盘 |
| `basic` | 写 run 和 event；省略 `messages` 正文和 `raw`，保留长度 |
| `full` | 默认，完整记录 |

- 写日志失败不能中断主流程。
- 截图、XML 和 prompt 可能含地址、手机号，只保存在本机。
- 清理按 thread 目录进行，默认不自动删除；由显式命令按保留天数清理。

## 10. 兼容

- 旧 `runs/<id>/journal.jsonl` 没有 `schema_version`，其中的 `run_id` 按 `trace_id` 读取。
- 1.0 已停写 `journal.jsonl`。此前写入的 `journal.jsonl` 是旧格式，字段名仍是 `run_id`。读取方优先读 `trace.jsonl`，没有时再读 `journal.jsonl` 或 `trace.json`。
- `MAU_RUNS_DIR` 在过渡期继续识别：未设置 `MAU_TRACES_DIR` 时，新日志写到它旁边的 `traces/`，旧目录只读。
- `resume_from_run`、CLI `resume-from-run` 和 `--runs` 在过渡期保留为别名。
- `resume_from_trace`、`mau trace`、`mau kpi` 可以接收裸 `trace_id` 或目录路径，并会回退查找旧 `runs/`。
- og 兼容：`DeviceSession` 保留 `run_id`、`run_dir`、`begin_run` 三个别名，仅供 og 使用。og 调用不开 trace，也不写 `trace.jsonl`，仍写 `journal.jsonl`。
