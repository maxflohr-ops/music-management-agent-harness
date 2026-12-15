"""The optional practice copy has no dependency on private files or the network."""
import json
import os
import socket

import pytest

from examples.workflows import build_workflows
from mimh import vault


def test_workflow_example_isolated(tmp_path, monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("The practice copy must work offline")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(socket, "create_connection", offline)
    original = tmp_path / "private"
    monkeypatch.setenv("MIMH_ACTS", str(original))
    monkeypatch.setenv("MIMH_CALLS_DIR", str(original))
    target = tmp_path / "workflow example"
    artist, creator, group = build_workflows(target)
    assert os.environ["MIMH_ACTS"] == str(original) and not original.exists()
    assert vault.is_demo(target) and not vault.check(target / "Vault")["issues"]
    source = (target / "roster.html").read_text()
    data = json.loads(source.split('id="dataset">', 1)[1].split("</script>", 1)[0])
    assert data["demo"] and not data["vault"].get("error")
    first, second, third = data["acts"]
    assert [x["slug"] for x in data["acts"]] == [artist.slug, creator.slug, group.slug]
    assert first["commitments"][0]["status"] == "waiting"
    assert first["opportunities"][0]["status"] == "qualified"
    assert first["intelligence"]["related"]["session"] == ["acoustic"]
    assert first["experiments"][0]["leader"] == "singer"
    assert second["commitments"][0]["urgent"] and third["opportunities"][0]["urgent"]
    output = (artist.root / "portal.html").read_text()
    assert "Pick the next opening shot" in output and "Radio session" in output
    assert "Video budget draft" in source and "Video budget draft" not in output
    assert all(v not in output for v in ("studio@radio.example", "Demo Venue", "Demo memo", group.act, creator.act))
    with pytest.raises(ValueError, match="new directory"):
        build_workflows(target)
    assert source == (target / "roster.html").read_text()
