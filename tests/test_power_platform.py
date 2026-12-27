from copy import deepcopy
import pytest
from uvyazka.power_platform import verify


def test_bind_identity():
    config = dict(
        account="demo@example.invalid",
        environment="sample",
        connections={"shared_teams": "a", "shared_planner": "b"},
    )
    items = [
        dict(
            name=val,
            properties=dict(
                apiId="/providers/Microsoft.PowerApps/apis/" + key,
                environment=dict(name="sample"),
                accountName=config["account"],
                statuses=[dict(status="Connected")],
            ),
        )
        for key, val in config["connections"].items()
    ]
    assert verify(config, dict(success=True, items=items)) == dict(
        teams="Connected", planner="Connected"
    )
    for field, value in (
        ("environment", dict(name="test")),
        ("accountName", "another"),
        ("apiId", "other"),
    ):
        wrong = deepcopy(items)
        wrong[0]["properties"][field] = value
        assert verify(config, dict(success=True, items=wrong))["teams"] == "Unavailable"
    items[1]["properties"]["statuses"][0]["status"] = "Error"
    assert (
        verify(config, dict(success=True, items=items))["planner"] == "Check connection"
    )
    with pytest.raises(RuntimeError):
        verify(config, dict(success=False))


def test_private_snapshot(tmp_path):
    import json
    from uvyazka.power_platform import snapshot

    cfg = dict(
        account="test@example.invalid",
        environment="0" * 36,
        connections={"shared_teams": "a", "shared_planner": "b"},
    )
    (tmp_path / "profile.json").write_text(json.dumps(cfg))
    assert not snapshot(tmp_path, "planner")["available"]
    data = dict(
        cfg,
        stamp="2026-01-01",
        planner=[dict(id="p", name="Demo", notes="private")],
        planner_partial=True,
    )
    (tmp_path / "snapshot.json").write_text(json.dumps(data))
    assert snapshot(tmp_path, "planner", "demo")["items"] == [dict(id="p", name="Demo")]
    assert snapshot(tmp_path, "planner", "other")["items"] == []
    data["account"] = "different"
    (tmp_path / "snapshot.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        snapshot(tmp_path, "planner")
