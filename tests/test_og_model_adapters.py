"""P5 adapters (og_model.py): cache, hard budget, price rule, marks, Grounder wrapper.

No test here reaches a network: the "model" is always a fake.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from mano_android_use.og.candidates import Candidate
from mano_android_use.og.model_policy import ChooserError, ChooserReply, Prompt
from mano_android_use.og_model import (
    SEND_SURFACES,
    Budget,
    CachedChooser,
    GrounderChooser,
    cost_cny,
    mark_candidates,
    price_of,
)

MODEL = "gui-plus-2026-02-26"
P = Prompt("system", "user")


class Inner:
    chooser_id = MODEL
    model = MODEL

    def __init__(self, ptok=1000, ctok=100):
        self.calls = 0
        self.usage = (("model", MODEL), ("prompt_tokens", ptok), ("completion_tokens", ctok))

    def choose(self, prompt, image, shown):
        self.calls += 1
        return ChooserReply('{"som": 1}', {"action": "click", "som": 1}, self.usage)


def make(tmp_path, inner=None, **kw):
    b = Budget(kw.pop("stage", "t"), kw.pop("max_calls", 5), kw.pop("max_cny", 1.0), tmp_path / "spend.json")
    return CachedChooser(inner or Inner(), tmp_path / "cache", b, model=kw.pop("model", MODEL)), b


def test_prices_and_cost_use_the_quoted_rates():
    assert price_of(MODEL) == (1.5, 4.5)
    assert cost_cny(MODEL, 2_000_000, 1_000_000) == pytest.approx(3.0 + 4.5)
    assert cost_cny("unknown-model", 10, 10) is None


def test_a_real_answer_is_cached_and_replayed_without_a_second_call(tmp_path):
    inner = Inner()
    ch, b = make(tmp_path, inner)
    first = ch.choose(P, None, ())
    again = ch.choose(P, None, ())
    assert inner.calls == 1 and (ch.hits, ch.misses) == (1, 1)
    assert dict(first.usage)["cached"] is False and dict(again.usage)["cached"] is True
    assert again.text == first.text and again.action == first.action
    assert b.calls == 1 and b.cny == pytest.approx((1000 * 1.5 + 100 * 4.5) / 1e6)


def test_the_key_depends_on_the_prompt_the_image_and_the_model(tmp_path):
    inner = Inner()
    ch, _ = make(tmp_path, inner)
    img = tmp_path / "a.png"
    img.write_bytes(b"one")
    ch.choose(P, str(img), ())
    ch.choose(Prompt("system", "other"), str(img), ())
    img.write_bytes(b"two")
    ch.choose(P, str(img), ())
    assert inner.calls == 3
    ch.choose(P, str(img), ())
    assert inner.calls == 3


def test_the_call_budget_is_a_hard_stop(tmp_path):
    inner = Inner()
    ch, b = make(tmp_path, inner, max_calls=2)
    for i in range(2):
        ch.choose(Prompt("s", f"u{i}"), None, ())
    with pytest.raises(ChooserError, match="real calls used"):
        ch.choose(Prompt("s", "u2"), None, ())
    assert inner.calls == 2
    ch.choose(Prompt("s", "u0"), None, ())  # a cached answer is still free
    assert inner.calls == 2


def test_the_money_budget_is_a_hard_stop(tmp_path):
    ch, b = make(tmp_path, Inner(ptok=1_000_000, ctok=0), max_cny=1.0)  # 1.5 CNY per call
    ch.choose(Prompt("s", "a"), None, ())
    with pytest.raises(ChooserError, match="CNY used"):
        ch.choose(Prompt("s", "b"), None, ())


def test_the_budget_survives_a_new_process(tmp_path):
    ch, b = make(tmp_path, Inner(), max_calls=1)
    ch.choose(P, None, ())
    ch2, b2 = make(tmp_path, Inner(), max_calls=1)
    assert b2.calls == 1
    with pytest.raises(ChooserError):
        ch2.choose(Prompt("s", "fresh"), None, ())


def test_a_model_without_a_price_is_never_called(tmp_path):
    inner = Inner()
    inner.model = inner.chooser_id = "mystery"
    ch, _ = make(tmp_path, inner, model="mystery")
    with pytest.raises(ChooserError, match="no price"):
        ch.choose(P, None, ())
    assert inner.calls == 0


def test_the_env_price_makes_another_model_callable(tmp_path, monkeypatch):
    monkeypatch.setenv("MAU_PRICE_IN_CNY_PER_M", "1")
    monkeypatch.setenv("MAU_PRICE_OUT_CNY_PER_M", "2")
    inner = Inner()
    ch, b = make(tmp_path, inner, model="mystery")
    ch.choose(P, None, ())
    assert inner.calls == 1 and b.cny == pytest.approx((1000 + 200) / 1e6)


def test_a_failed_call_is_neither_counted_nor_cached(tmp_path):
    class Flaky(Inner):
        attempts = 0

        def choose(self, prompt, image, shown):
            self.attempts += 1
            if self.attempts == 1:
                raise ChooserError("timeout")
            return super().choose(prompt, image, shown)

    inner = Flaky()
    ch, b = make(tmp_path, inner)
    with pytest.raises(ChooserError):
        ch.choose(P, None, ())
    assert b.calls == 0 and not list((tmp_path / "cache").glob("*.json"))
    ch.choose(P, None, ())
    assert b.calls == 1 and inner.attempts == 2


def test_a_call_that_reached_the_model_and_failed_is_charged_but_not_cached(tmp_path):
    """The Grounder retries an unparseable reply, each retry a paid call: the budget must see them."""

    class Unparseable(Inner):
        def choose(self, prompt, image, shown):
            raise ChooserError("unparseable", (("prompt_tokens", 1000), ("completion_tokens", 100), ("api_calls", 3)))

    ch, b = make(tmp_path, Unparseable())
    with pytest.raises(ChooserError):
        ch.choose(P, None, ())
    assert b.calls == 3 and b.cny > 0 and not list((tmp_path / "cache").glob("*.json"))


def test_the_grounder_chooser_reports_the_calls_of_a_failed_answer(tmp_path):
    g = FakeGrounder()
    g.ok, g.error, g.call_count = False, "action missing", 3
    img = tmp_path / "x.png"
    img.write_bytes(b"x")
    with pytest.raises(ChooserError) as exc:
        GrounderChooser(g).choose(P, str(img), ())
    assert dict(exc.value.usage)["api_calls"] == 3


def test_replay_only_mode_has_no_model(tmp_path):
    ch, _ = make(tmp_path, Inner())
    ch.choose(P, None, ())
    replay = CachedChooser(None, tmp_path / "cache", Budget("t", 0, 0.0), model=MODEL)
    assert replay.choose(P, None, ()).text == '{"som": 1}'
    with pytest.raises(ChooserError, match="no model"):
        replay.choose(Prompt("s", "never seen"), None, ())


def test_only_ordinary_shopping_screens_may_be_sent():
    for private in ("checkout", "captcha", "non_target_app", "waimai_home", "xml_empty", "unknown", "error", "image_viewer"):
        assert private not in SEND_SURFACES
    assert {"spec_sheet", "store_menu", "cart_panel"} <= SEND_SURFACES


def test_marks_are_drawn_on_a_copy_scaled_to_the_screenshot(tmp_path):
    PIL = pytest.importorskip("PIL.Image")
    src = tmp_path / "s.png"
    PIL.new("RGB", (540, 1200), (255, 255, 255)).save(src)  # half the size of the XML space
    cand = Candidate("c07", "item.open", "nav", "tap", (540, 600))
    out = mark_candidates(str(src), [cand], (1080, 2400))
    assert out != str(src) and Path(out).is_file()
    im = PIL.open(out).convert("RGB")
    assert im.size == (540, 1200)
    assert im.getpixel((270 + 18, 300)) != (255, 255, 255)  # the ring around the scaled point (270, 300)
    assert PIL.open(src).convert("RGB").getpixel((270 + 18, 300)) == (255, 255, 255)  # the original is untouched


def test_marks_fall_back_to_the_original(tmp_path):
    assert mark_candidates(str(tmp_path / "missing.png"), [Candidate("c01", "r", "nav", "tap", (1, 1))]) == str(tmp_path / "missing.png")
    src = tmp_path / "s.png"
    src.write_bytes(b"not an image")
    assert mark_candidates(str(src), [Candidate("c01", "r", "nav", "tap", (1, 1))]) == str(src)
    assert mark_candidates(str(src), []) == str(src)


class FakeGrounder:
    model = MODEL

    def __init__(self, ok=True):
        self.ok = ok
        self.seen = []
        self.error = None if ok else "boom"
        self.call_count = 1

    def propose(self, image, instruction):
        self.seen.append((image, instruction))
        return SimpleNamespace(ok=self.ok, model=MODEL, action={"action": "click", "som": 3}, raw="raw",
                               error=self.error, latency_ms=5, prompt_tokens=11, completion_tokens=2,
                               call_count=self.call_count)


def test_the_grounder_chooser_passes_system_and_user_text_and_maps_the_usage(tmp_path):
    g = FakeGrounder()
    ch = GrounderChooser(g)
    img = tmp_path / "x.png"
    img.write_bytes(b"x")
    reply = ch.choose(P, str(img), ())
    assert g.seen[0][1] == "system\n\nuser" and reply.action == {"action": "click", "som": 3}
    assert dict(reply.usage) == {"model": MODEL, "prompt_tokens": 11, "completion_tokens": 2, "latency_ms": 5, "api_calls": 1}


def test_the_grounder_chooser_needs_an_image_and_reports_failures():
    with pytest.raises(ChooserError, match="screenshot"):
        GrounderChooser(FakeGrounder()).choose(P, None, ())
    with pytest.raises(ChooserError, match="boom"):
        GrounderChooser(FakeGrounder(ok=False)).choose(P, "/tmp/x.png", ())
