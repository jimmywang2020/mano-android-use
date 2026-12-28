---
name: mano-android-use
description: >-
  Drive a local Android phone/emulator from Cursor, Codex, or other MCP hosts
  via the open-source mau MCP server (android_run, slots, task_patch resume).
  Use when the user wants an agent to operate Android apps on a real device,
  multi-step mobile tasks, Meituan/DiDi-style recipes, or MCP Android automation.
---

# mano-android-use (mau)

Open-source **MCP Agent tools** for Android. Host picks the goal; mau runs a
bounded loop; a GUI VLM proposes taps; ADB executes. Payment/submit actions are
blocked by Safety.

- Repo: https://github.com/jimmywang2020/mano-android-use
- License: MIT
- Core pin: `mano@v0.1.4`
- **Active path: 1.0** (`android_run` / slots / `task_patch`).  
  **2.0 og** (`og_run` / `og_inspect` / `debug_act`) exists in-tree but is
  **paused** — do not use it as the default Host path.

This skill does **not** ship the MCP server. It teaches the agent when and how
to install and call mau. The server stays free and open source on GitHub.

Install this skill:

```bash
npx skills add jimmywang2020/mano-android-use --skill mano-android-use
```

## When to use

- Operate apps on a **local** USB / wireless phone or emulator (e.g. MuMu).
- Multi-step goals that need resume after short MCP budgets.
- SlotSpec staged flows (e.g. dual-drink add-to-cart, stop before pay).
- Prefer mau over raw `adb shell input` so Safety + journal apply.

## Prerequisites (tell the user if missing)

1. Python 3.10+ (3.11 recommended), `uv`, `adb` on `PATH`.
2. Clone and sync:

```bash
git clone https://github.com/jimmywang2020/mano-android-use.git
cd mano-android-use
uv sync --extra dev
cp .env.example .env   # DashScope and/or Zhipu keys; never commit .env
```

3. Device awake; set serial (`eval "$(bash scripts/resolve-adb-serial.sh)"` or
   MuMu wrapper). Chinese typing needs OpenATX AdbKeyboard when required.
4. MCP entry: `scripts/mau-mcp-with-mumu.sh` — **do not** pin a wireless
   `MANO_DEVICE_SERIAL` in MCP env (ports change). Reload MCP after reconnect.

Templates: `examples/mcp.cursor.json`, `examples/mcp.codex.toml.example`.

## Host workflow (1.0)

1. Call MCP `ready` (or `doctor` then `ready`). Honor `tips[]`, `screen.awake`,
   `text_backend.available`.
2. Prefer **several short `android_run`** (one SlotSpec stage each), not one fat
   `android_run_plan` from Cursor. Use `slot_id` + `slots_path`, or
   `slot_peek` → `args.mcp_arguments`.
3. After every successful run, merge `task_patch` into Host TaskState:
   OR-merge `world` / `policy` / `verified_slots` seeds only; **never handwrite
   `completed_slots`** (use `commit_slot` / verified on_done). Replace
   `resume` / `screen_digest`. On resume, structure-echo `resume.do`
   (`omit_package`, `cold_start=false`, replace `tree_hints` / `success_check`)
   and pass `progress_json`.
4. Honor `dont[]` (no HOME / force_stop / rewrite_goal / propose_action loop /
   reopen_search_enter / L0 as main recovery).
5. Goals: stop-before-pay; do not put payment button copy in the goal.
6. `tree_hints` / quoted goal labels = a11y to **tap**; `success_check` /
   `done_when` = **stop** — never swap. Do not put success-only chrome in hints.
7. After stage success, set `completed_slots` only via `commit_slot` /
   `verify_cart` evidence — not bare「已添加N件」alone when cart verify is
   required.
8. Always relay `cost_report.narrative` (and plan stage costs) to the user.

## Useful MCP tools (1.0)

| Group | Tools |
|-------|--------|
| Orchestration | `android_run`, `android_run_plan`, `ready`, `doctor`, `launch_app`, `journal_tail`, `resume_from_trace`, `slot_peek` |
| Verify / slots | `explore_list`, `verify_cart`, `commit_slot` |
| L0 correction | `observe`, `find`, `tap`, `swipe`, `type_text`, `press_button` |

`android_run` defaults are short (`max_steps≈10`, ~90s soft budget). Important
args: `package`, `cold_start`, `success_*`, `tree_hints`, `progress_json`,
`slot_id`, `slots_path`.

Tracing: pass `new_thread=true` on the first call of a task, then echo
`task_patch.thread_id` on later calls. Optional `stage` labels the call.

## Docs

- Playbook: https://github.com/jimmywang2020/mano-android-use/blob/main/docs/agent-playbook.md
- README: https://github.com/jimmywang2020/mano-android-use/blob/main/README.md
- Meituan recipe / slots examples under `docs/recipes/`, `docs/examples/slots/`

## Do not

- Sell or redistribute mau as a closed binary; it is MIT open source — link the
  repo and keep the server installable from GitHub.
- Drive multi-step goals with `propose_action` chains.
- Cold-start / HOME as the default recovery after `TIME_BUDGET` / `STUCK`.
- Present 2.0 og as the supported path while it remains paused.
