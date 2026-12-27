"""Measurement of time and tokens/s of the model calls."""
import time
from types import SimpleNamespace as NS

from shared import db
from shared.ai_metrics import Meter, usage_of


def _db(tmp_path):
    p = str(tmp_path / "t.db")
    db.init_db(p)
    return p


def test_usage_of_handles_missing_and_dict():
    assert usage_of(NS()) == (0, 0)
    assert usage_of(NS(usage=NS(prompt_tokens=5, completion_tokens=7))) == (5, 7)
    assert usage_of({"usage": {"prompt_tokens": 1, "completion_tokens": 2}}) == (1, 2)


def test_streaming_uses_reported_usage_and_ttft(tmp_path):
    p = _db(tmp_path)
    m = Meter("ask", 1, None, "qwen", None, False, db_path=p)
    time.sleep(0.05)
    m.token()
    time.sleep(0.2)
    m.token(NS(usage=NS(prompt_tokens=100, completion_tokens=40)))
    r = m.finish()
    assert r["completion_tokens"] == 40 and r["prompt_tokens"] == 100 and not r["estimated"]
    assert r["ttft_ms"] >= 50 and r["total_ms"] >= 250
    assert 100 < r["tokens_per_sec"] < 400            # 40 tok / ~0.2 s
    rows = db.list_ai_metrics(db_path=p)
    assert len(rows) == 1 and rows[0]["model"] == "qwen" and rows[0]["kind"] == "ask"


def test_estimates_tokens_from_chunks_when_server_gives_no_usage(tmp_path):
    m = Meter("ask", 1, None, "m", db_path=_db(tmp_path))
    for _ in range(10):
        m.token()
        time.sleep(0.02)
    r = m.finish()
    assert r["completion_tokens"] == 10 and r["estimated"] == 1


def test_wrap_sums_calls_and_finish_is_idempotent(tmp_path):
    p = _db(tmp_path)
    m = Meter("agent", 1, None, "m", db_path=p)

    @m.wrap
    def chat(messages, tools):
        time.sleep(0.1)
        return NS(usage=NS(prompt_tokens=10, completion_tokens=20))

    chat([], None); chat([], None)
    r = m.finish(); m.finish()
    assert r["calls"] == 2 and r["completion_tokens"] == 40 and r["prompt_tokens"] == 20
    assert r["tokens_per_sec"] is None            # without streaming the prompt reading cannot be separated
    assert len(db.list_ai_metrics(db_path=p)) == 1


def test_error_status_and_db_failure_does_not_raise():
    m = Meter("ask", 1, None, "m", db_path="/proc/nope/x.db")
    assert m.finish("error")["status"] == "error"
