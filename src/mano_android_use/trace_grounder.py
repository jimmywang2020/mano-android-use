"""Trace one Grounder.propose and each model request inside it (docs/tracing.md §6)."""

from __future__ import annotations

import contextvars
import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .trace_ops import active_tracer, rel_path
from .tracing import Run, Tracer

_CURRENT: contextvars.ContextVar["GrounderTrace | None"] = contextvars.ContextVar(
    "mau_grounder_trace", default=None
)


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


def text_messages(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Messages without the system prompt and without image payloads."""
    return [
        {"role": str(m.get("role") or ""), "content": _text_of(m.get("content"))}
        for m in messages
        if m.get("role") != "system"
    ]


def store_prompt(tracer: Tracer, prompt: str) -> str:
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]
    ref = f"prompts/{digest}.txt"
    path = tracer.trace_dir.parent / ref
    try:
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(prompt, encoding="utf-8")
    except OSError:
        tracer.write_errors += 1
    return ref


class GrounderTrace:
    def __init__(self, tracer: Tracer, run: Run, *, model: str, provider: str, image: str, secret: str) -> None:
        self.tracer = tracer
        self.run = run
        self.model = model
        self.provider = provider
        self.image = image
        self.secret = secret
        self.attempts = 0
        self.call_id = ""
        self.image_prep: dict[str, Any] = {}

    def _clean(self, exc: BaseException) -> str:
        text = str(exc) or type(exc).__name__
        return text.replace(self.secret, "***") if self.secret else text

    def call(
        self,
        messages: list[dict[str, Any]],
        params: dict[str, Any],
        client: Any,
        send: Callable[[], dict[str, Any]],
        content: Callable[[dict[str, Any]], str],
    ) -> str:
        self.attempts += 1
        inputs: dict[str, Any] = {"image": self.image, "image_prep": self.image_prep, "params": params}
        try:
            system = next((m for m in messages if m.get("role") == "system"), None)
            if system is not None:
                inputs["system_prompt_ref"] = store_prompt(self.tracer, _text_of(system.get("content")))
            inputs["messages"] = text_messages(messages)
        except Exception:  # noqa: BLE001
            pass
        meta = {"ls_provider": self.provider, "ls_model_name": self.model, "attempt": self.attempts}
        pt0 = int(getattr(client, "prompt_tokens", 0) or 0)
        ct0 = int(getattr(client, "completion_tokens", 0) or 0)
        r0 = int(getattr(client, "retries", 0) or 0)
        c0 = int(getattr(client, "call_count", 0) or 0)
        with self.tracer.run("grounder_call", "llm", inputs=inputs, metadata=meta, error_source="model") as run:
            self.call_id = run.run_id
            try:
                text = content(send())
                run.outputs["raw"] = text
                return text
            except Exception as exc:
                run.fail(type(exc).__name__, self._clean(exc), "model")
                raise
            finally:
                run.set_usage(
                    int(getattr(client, "prompt_tokens", 0) or 0) - pt0,
                    int(getattr(client, "completion_tokens", 0) or 0) - ct0,
                )
                run.metadata["http_retries"] = max(0, int(getattr(client, "retries", 0) or 0) - r0)
                run.metadata["calls"] = max(0, int(getattr(client, "call_count", 0) or 0) - c0)

    def parse(self, text: str, parse: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
        with self.tracer.run(
            "normalize_action", "parser", inputs={"call_run_id": self.call_id}, error_source="model"
        ) as run:
            try:
                action = parse(text)
            except Exception as exc:
                run.fail("PARSE_ERROR", self._clean(exc), "model")
                raise
            run.outputs["action"] = dict(action)
            return action

    def finish(self, result: Any) -> None:
        self.run.outputs["ok"] = bool(result.ok)
        if result.action is not None:
            self.run.outputs["action"] = dict(result.action)
        if not result.ok:
            self.run.fail("GROUNDER_ERROR", self._clean(Exception(result.error or "grounder failed")), "model")


@contextmanager
def trace_grounder(model: str, provider: str, image: Path, secret: str = "") -> Iterator[GrounderTrace | None]:
    tracer = active_tracer()
    if tracer is None:
        yield None
        return
    ref = rel_path(tracer, image)
    with tracer.run("grounder", "chain", inputs={"image": ref}, metadata={"model": model},
                    error_source="model") as run:
        gt = GrounderTrace(tracer, run, model=model, provider=provider, image=ref, secret=secret)
        token = _CURRENT.set(gt)
        try:
            yield gt
        finally:
            run.metadata["attempts"] = gt.attempts
            _CURRENT.reset(token)


def traced_propose(grounder: Any, image: Path, instruction: str) -> Any:
    """Call ``grounder.propose``; record a summary run if that grounder traces nothing itself."""
    tracer = active_tracer()
    if tracer is None or isinstance(grounder, _grounder_cls()):
        return grounder.propose(image, instruction)
    model = str(getattr(grounder, "model", "") or "")
    with tracer.run("grounder", "chain", inputs={"image": rel_path(tracer, image)},
                    metadata={"model": model}, error_source="model") as run:
        with tracer.run("grounder_call", "llm", metadata={"ls_model_name": model, "attempt": 1},
                        error_source="model") as call:
            result = grounder.propose(image, instruction)
            calls = int(getattr(result, "call_count", 0) or 0)
            call.set_usage(getattr(result, "prompt_tokens", 0), getattr(result, "completion_tokens", 0))
            call.metadata["calls"] = calls
            call.outputs["raw"] = str(getattr(result, "raw", "") or "")
        run.metadata["attempts"] = calls
        run.outputs["ok"] = bool(result.ok)
        if result.action is not None:
            run.outputs["action"] = dict(result.action)
        if not result.ok:
            run.fail("GROUNDER_ERROR", result.error or "grounder failed", "model")
        return result


def _grounder_cls() -> type:
    from .grounder import Grounder

    return Grounder


def current_grounder_trace() -> GrounderTrace | None:
    return _CURRENT.get()
