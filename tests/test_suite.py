"""The suite contract: config, cards, access labels, relay state and the audit chain."""
import json

import pytest

from mimh import suite as S

SHA = "a" * 64


def card(**kw):
    c = {"v": 1, "id": "rh-001", "kind": "research_handoff", "title": "Phone Lab notes for review",
         "owner": "Dana", "status": "queued", "payload": {"path": "packs/rh-001/manifest.json", "sha256": SHA}}
    c.update(kw)
    return c


def test_a_good_card_passes_and_its_identity_ignores_status(tmp_path):
    assert S.validate_card(card()) == []
    assert S.card_digest(card()) == S.card_digest(card(status="done", next_step="filed"))
    assert S.card_digest(card()) != S.card_digest(card(title="Other notes"))


@pytest.mark.parametrize("bad, problem", [
    ({"v": 2}, "v must be 1"),
    ({"id": "x"}, "id:"),
    ({"kind": "send_email"}, "kind must be"),
    ({"status": "sent"}, "status must be"),
    ({"title": "two\nlines"}, "title:"),
    ({"date": "Dec 17"}, "date:"),
    ({"payload": {"path": "../../etc/passwd", "sha256": SHA}}, "payload.path"),
    ({"payload": {"path": "/Users/x/notes.md", "sha256": SHA}}, "payload.path"),
    ({"payload": {"path": "p.json", "sha256": "nope"}}, "payload.sha256"),
    ({"payload": None}, "needs a payload"),
    ({"surprise": 1}, "unknown fields"),
    ({"access": "everyone"}, "access:"),
])
def test_bad_cards_say_what_is_wrong(bad, problem):
    c = card(**bad)
    if bad.get("payload", 0) is None:
        c.pop("payload")
    assert any(problem in p for p in S.validate_card(c))


def test_config_refuses_credentials_and_unknown_parts(tmp_path):
    with pytest.raises(ValueError, match="credential"):
        S.save_config({"components": {"agent_relay": {"path": "/x", "api_key": "k"}}}, tmp_path)
    with pytest.raises(ValueError, match="Unknown component"):
        S.save_config({"components": {"mystery": {}}}, tmp_path)
    with pytest.raises(ValueError, match="status"):
        S.save_config({"components": {"phone_lab": {"status": "live"}}}, tmp_path)
    S.save_config({"components": {"agent_relay": {"path": "~/Relay", "status": "set up"}}}, tmp_path)
    assert S.component_path("agent_relay", tmp_path).name == "Relay"
    assert S.component_path("groundwork", tmp_path) is None


def test_access_labels(tmp_path):
    S.save_config({"people": {"Dana": {"roles": ["manager"]}, "Sam": {"roles": ["research"]}}}, tmp_path)
    assert S.may_read("Sam", ["research"], tmp_path)
    assert not S.may_read("Sam", ["manager"], tmp_path)
    assert S.may_read("Stranger", ["everyone"], tmp_path)
    assert not S.may_read("Stranger", ["research"], tmp_path)
    assert S.may_read("Dana", [], tmp_path)              # no list: manager only
    assert S.may_read("Dana", ["research"], tmp_path)    # the manager sees every note
    assert not S.may_read("Sam", [], tmp_path)
    assert not S.may_read("research", ["research"], tmp_path)   # a role name is not a person
    assert not S.may_read("manager", ["manager"], tmp_path)
    assert S.may_read("sam", ["research"], tmp_path)     # names match without case


def test_audit_chain_records_and_catches_tampering(tmp_path):
    S.audit("relay.read", "rh-001", actor="relay", acts=tmp_path, sha256=SHA, detail="queued")
    S.audit("research.verify", "rh-001", actor="relay", acts=tmp_path, ok=False, detail="1 note changed")
    assert S.verify_audit(tmp_path) == {"ok": True, "lines": 2, "broken_at": None}
    with pytest.raises(ValueError, match="160"):
        S.audit("x.y", "rh-001", actor="relay", acts=tmp_path, detail="z" * 200)
    with pytest.raises(ValueError, match="one short line"):
        S.audit("x.y", "two\nlines", actor="relay", acts=tmp_path)
    p = tmp_path / "_suite" / "audit.jsonl"
    lines = p.read_text().splitlines()
    first = json.loads(lines[0]); first["detail"] = "edited"
    p.write_text(json.dumps(first, sort_keys=True) + "\n" + lines[1] + "\n")
    assert S.verify_audit(tmp_path)["broken_at"] == 1


def test_relay_state_round_trips_and_a_damaged_file_is_not_replaced(tmp_path):
    S.save_relay_state({"d1": {"id": "rh-001", "status": "blocked", "attempts": 2}}, tmp_path)
    assert S.load_relay_state(tmp_path)["d1"]["attempts"] == 2
    (tmp_path / "_suite" / "relay.json").write_text("[]")
    with pytest.raises(ValueError, match="damaged"):
        S.load_relay_state(tmp_path)


def test_qwen_is_kept_out_of_the_model_routes():
    """The maintainer's call (Dec 2026): no Qwen in the harness for now. It can't be picked as a route."""
    from mimh import routing
    assert not [m for m in routing.RATES if "qwen" in m.lower()]
    assert not [j for j in routing.JOBS if "qwen" in j.model.lower()]
    with pytest.raises(ValueError):
        routing.check_overrides({"watchers": "qwen3.8-27b"})
