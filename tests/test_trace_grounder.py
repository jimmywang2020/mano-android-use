"""Phase AP5: per-request grounder tracing."""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from mano.errors import ManoNetworkError

from mano_android_use import grounder as gmod
from mano_android_use.grounder import SYSTEM_GUI_PLUS, Grounder
from mano_android_use.tracing import Tracer, read_trace_records

GOOD = '<tool_call>{"name":"mobile_use","arguments":{"action":"click","coordinate":[10,20]}}</tool_call>'


def _resp(text: str, pt: int = 100, ct: int = 10) -> dict[str, Any]:
    return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": pt, "completion_tokens": ct}}


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAU_DASHSCOPE_API_KEY", "sk-secret")
    monkeypatch.setenv("MAU_ZHIPU_API_KEY", "zk-secret")
    monkeypatch.setenv("MANO_API_KEY", "sk-secret")
    monkeypatch.setattr(gmod.time, "sleep", lambda s: None)
    d = tmp_path / "t-g" / "tr1"
    d.mkdir(parents=True)
    img = d / "step-01-r-0002.png"
    img.write_bytes(b"\x89PNG-fake")
    return d, img


def _gui(monkeypatch: pytest.MonkeyPatch, replies: list[Any]) -> Grounder:
    g = Grounder("gui-plus-2026-02-26")
    queue = list(replies)

    def complete(messages: list[dict[str, Any]], max_tokens: int = 700) -> dict[str, Any]:
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        g._client.call_count += 1
        g._client.prompt_tokens += item["usage"]["prompt_tokens"]
        g._client.completion_tokens += item["usage"]["completion_tokens"]
        return item

    monkeypatch.setattr(g._client, "complete", complete)
    return g


def _traced(d: Path, g: Grounder, img: Path, mode: str = "full"):
    t = Tracer(d, thread_id="t-g", mode=mode)
    with t.run("step"):
        result = g.propose(img, "点击搜索")
    runs = {r["run_id"]: r for r in read_trace_records(d)}
    ordered = sorted(runs.values(), key=lambda r: r["run_id"])
    return result, ordered


def test_parse_retry_records_each_attempt(env, monkeypatch):
    d, img = env
    g = _gui(monkeypatch, [_resp("not json", 100, 5), _resp(GOOD, 120, 8)])
    result, runs = _traced(d, g, img)
    assert result.ok and result.call_count == 2

    step, gr, c1, p1, c2, p2 = runs
    assert [r["name"] for r in runs] == ["step", "grounder", "grounder_call", "normalize_action",
                                         "grounder_call", "normalize_action"]
    assert gr["parent_run_id"] == step["run_id"]
    assert all(r["parent_run_id"] == gr["run_id"] for r in (c1, p1, c2, p2))
    assert gr["metadata"]["attempts"] == 2 and gr["outputs"]["action"]["action"] == "click"
    assert gr["inputs"]["image"] == img.name

    assert c1["run_type"] == "llm" and c1["status"] == "ok" and c1["outputs"]["raw"] == "not json"
    assert c1["usage"] == {"input_tokens": 100, "output_tokens": 5}
    assert c2["usage"] == {"input_tokens": 120, "output_tokens": 8}
    assert c1["metadata"] == {"ls_provider": "dashscope", "ls_model_name": "gui-plus-2026-02-26",
                              "attempt": 1, "http_retries": 0, "calls": 1}
    assert c2["metadata"]["attempt"] == 2
    assert c1["inputs"]["messages"] == [{"role": "user", "content": "点击搜索"}]
    assert [m["role"] for m in c2["inputs"]["messages"]] == ["user", "assistant", "user"]
    assert c1["inputs"]["params"]["max_tokens"] == 900
    assert c1["inputs"]["image_prep"] == {"resized": False, "max_edge": 1280}

    ref = c1["inputs"]["system_prompt_ref"]
    assert (d.parent / ref).read_text() == SYSTEM_GUI_PLUS
    assert len(list((d.parent / "prompts").iterdir())) == 1

    assert p1["run_type"] == "parser" and p1["inputs"]["call_run_id"] == c1["run_id"]
    assert p1["status"] == "error" and p1["error"]["source"] == "model"
    assert p2["status"] == "ok" and p2["inputs"]["call_run_id"] == c2["run_id"]

    raw = (d / "trace.jsonl").read_text()
    assert "base64" not in raw and "sk-secret" not in raw


def test_network_failure_and_exhaustion(env, monkeypatch):
    d, img = env
    g = _gui(monkeypatch, [ManoNetworkError("down sk-secret"), _resp("x"), _resp("y")])
    result, runs = _traced(d, g, img)
    assert not result.ok
    gr = runs[1]
    assert gr["status"] == "error" and gr["metadata"]["attempts"] == 3
    calls = [r for r in runs if r["name"] == "grounder_call"]
    assert calls[0]["status"] == "error" and calls[0]["error"]["code"] == "ManoNetworkError"
    assert calls[0]["usage"] == {"input_tokens": 0, "output_tokens": 0}
    assert len([r for r in runs if r["name"] == "normalize_action"]) == 2
    assert "sk-secret" not in (d / "trace.jsonl").read_text()


def test_zhipu_http_retries_and_basic_mode(env, monkeypatch):
    d, img = env
    g = Grounder("glm-4.6v-flash")
    body = json.dumps(_resp('{"action":"click","coordinate":[1,2]}')).encode()
    attempts = iter([urllib.error.HTTPError("u", 429, "busy", {}, io.BytesIO(b"busy")), io.BytesIO(body)])

    def urlopen(req, timeout=0):
        item = next(attempts)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(gmod.urllib.request, "urlopen", urlopen)
    result, runs = _traced(d, g, img, mode="basic")
    assert result.ok
    call = next(r for r in runs if r["name"] == "grounder_call")
    assert call["metadata"]["ls_provider"] == "zhipu" and call["metadata"]["http_retries"] == 1
    assert call["inputs"]["params"]["thinking"] == {"type": "disabled"}
    assert "messages" not in call["inputs"] and call["inputs"]["messages_chars"] > 0
    assert "raw" not in call["outputs"] and call["outputs"]["raw_chars"] > 0


def test_untraced_propose_writes_nothing(env, monkeypatch):
    d, img = env
    g = _gui(monkeypatch, [_resp(GOOD)])
    assert g.propose(img, "x").ok
    assert not (d / "trace.jsonl").exists() and not (d.parent / "prompts").exists()
