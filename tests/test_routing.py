"""Model routes: monthly cost per desk job, overrides, and a text-only client. No network."""
import json

import pytest

from mimh import routing
from mimh.cli import main

EXPECTED = {"watchers": 1.56, "transcripts": 0.21, "phone": 3.08, "research": 1.53, "deep_pass": 4.80,
            "stream_chat": 3.11, "clip_picks": 0.27, "comment_replies": 0.32}


def test_default_month_prices_every_job():
    rows = routing.routes()
    assert {r["job"]: r["monthly_usd"] for r in rows} == EXPECTED
    assert routing.total(rows) == 14.88


def test_override_reprices_one_job_only():
    rows = {r["job"]: r for r in routing.routes({"watchers": "kimi-k3"})}
    assert rows["watchers"]["model"] == "kimi-k3" and rows["watchers"]["monthly_usd"] == 95.04
    assert rows["transcripts"]["monthly_usd"] == EXPECTED["transcripts"]


def test_unknown_job_model_and_slow_live_model_are_refused():
    with pytest.raises(ValueError, match="no job"):
        routing.routes({"stream_farm": "glm-5.3-flash"})
    with pytest.raises(ValueError, match="no rate"):
        routing.routes({"watchers": "made-up-model"})
    with pytest.raises(ValueError, match="too slow"):
        routing.routes({"phone": "glm-5.3"})


def test_every_job_carries_its_volume_and_comment_jobs_stay_drafts():
    for j in routing.JOBS:
        assert j.calls > 0 and j.input_tokens > 0 and j.output_tokens > 0 and j.assumption
    assert "Drafts only" in routing.JOB_INDEX["comment_replies"].rule
    assert "real viewers" in routing.JOB_INDEX["stream_chat"].rule


def test_cli_table_json_and_act_overrides(acts, capsys):
    assert main(["models"]) == 0
    out = capsys.readouterr().out
    assert "watchers" in out and "14.88" in out and "Nothing here calls a model" in out

    assert main(["models", "--json", "--use", "deep_pass=glm-5.3"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["rates_read"] == routing.RATES_READ
    assert {r["job"]: r["model"] for r in data["routes"]}["deep_pass"] == "glm-5.3"
    assert data["monthly_usd"] == 12.11  # deep_pass on glm-5.3: 4 x (0.3M x 1.40 + 0.02M x 4.40) = 2.03

    path = acts / "harbor-lights" / "act.json"
    d = json.loads(path.read_text()); d["models"] = {"watchers": "glm-5.3-flash"}; path.write_text(json.dumps(d))
    assert main(["-a", "harbor-lights", "models", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {r["job"]: r["monthly_usd"] for r in data["routes"]}["watchers"] == 2.19

    assert main(["models", "--use", "watchers"]) == 2
    assert "JOB=MODEL" in capsys.readouterr().err


def test_client_sends_a_text_only_request_and_returns_a_draft(monkeypatch):
    seen = {}

    def fake(url, headers, body, timeout):
        seen.update(url=url, headers=headers, body=body)
        return {"choices": [{"message": {"content": "Night Swim moved +40% views/hour since 9am."}}],
                "usage": {"prompt_tokens": 3000, "completion_tokens": 500,
                          "prompt_tokens_details": {"cached_tokens": 1000}}}

    monkeypatch.setenv("HYPERBOLIC_API_KEY", "sk_live_test")
    c = routing.OpenAICompatible(transport=fake)
    res = c.complete("watchers", [{"role": "user", "content": "what moved?"}])
    assert seen["url"] == "https://api.hyperbolic.ai/inference/v1/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer sk_live_test"
    assert seen["body"]["model"] == "deepseek-v4-flash-0731" and "tools" not in seen["body"]
    assert res["draft"] is True and res["text"].startswith("Night Swim")
    assert res["cost_usd"] == pytest.approx((2000 * 0.06 + 1000 * 0.015 + 500 * 0.18) / 1e6)


def test_client_needs_a_key_and_https(monkeypatch):
    monkeypatch.delenv("HYPERBOLIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="HYPERBOLIC_API_KEY"):
        routing.OpenAICompatible(transport=lambda *a: {})
    with pytest.raises(ValueError, match="https"):
        routing.OpenAICompatible(base_url="http://example.test/v1", key="k", transport=lambda *a: {})
