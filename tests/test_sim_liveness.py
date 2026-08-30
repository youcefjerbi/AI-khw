import json

import pytest

from sim_liveness import (
    analyze_liveness,
    crisis_key,
    deduplicate_crises,
    diagnose_run,
    flatten,
    state_digest,
)
from sim_liveness.__main__ import main


def frozen_state(tick: int) -> dict:
    """The reported symptom: identical metrics under an advancing tick counter."""
    return {
        "tick": tick,
        "welfare": 43.44,
        "human_impact": 26.75,
        "inequality": 63.23,
        "agents": {"eu": {"needs": {"energy": 0.71, "water": 0.12}}},
    }


def test_flatten_walks_dicts_and_lists():
    flat = flatten({"a": {"b": 1}, "c": [{"d": 2}]})
    assert flat == {"a.b": 1, "c.0.d": 2}


def test_state_digest_ignores_tick_counter():
    assert state_digest(frozen_state(2177), ignore=("tick",)) == state_digest(
        frozen_state(6787), ignore=("tick",)
    )
    assert state_digest(frozen_state(2177)) != state_digest(frozen_state(6787))


def test_frozen_run_is_detected_with_span_and_frozen_metrics():
    report = analyze_liveness([frozen_state(t) for t in range(2177, 2187)])

    assert report.verdict == "frozen"
    assert report.distinct_states == 1
    assert report.liveness_ratio == 0.0
    assert report.longest_stall.length == 10
    assert (report.longest_stall.start_tick, report.longest_stall.end_tick) == (2177, 2186)
    assert "welfare" in report.frozen_metrics
    assert "agents.eu.needs.energy" in report.frozen_metrics
    assert report.moving_metrics == []
    assert not report.is_healthy


def test_frozen_metrics_ignores_constant_labels():
    ticks = [{"tick": t, "name": "eu", "welfare": 43.44} for t in range(4)]
    report = analyze_liveness(ticks)

    assert report.frozen_metrics == ["welfare"]


def test_live_run_reports_no_stalls():
    ticks = [{"tick": t, "welfare": 43.0 + t} for t in range(6)]
    report = analyze_liveness(ticks)

    assert report.verdict == "live"
    assert report.stall_spans == []
    assert report.liveness_ratio == 1.0
    assert report.moving_metrics == ["welfare"]
    assert report.is_healthy


def test_partial_stall_is_degraded_and_respects_min_span():
    ticks = [{"tick": 1, "welfare": 1.0}]
    ticks += [{"tick": t, "welfare": 2.0} for t in range(2, 6)]
    ticks += [{"tick": 6, "welfare": 3.0}]

    degraded = analyze_liveness(ticks)
    assert degraded.verdict == "degraded"
    assert [(s.start_tick, s.end_tick, s.length) for s in degraded.stall_spans] == [(2, 5, 4)]
    assert degraded.stalled_tick_count == 4

    assert analyze_liveness(ticks, min_span_ticks=5).stall_spans == []


def test_min_span_must_be_at_least_two():
    with pytest.raises(ValueError):
        analyze_liveness([{"tick": 0}], min_span_ticks=1)


def duplicate_crises() -> list:
    """Five tick-902 energy shortages, as observed in the live run."""
    return [
        {
            "id": i,
            "kind": "energy_shortage",
            "started_tick": 902,
            "targets": ["eu", "asia"] if i % 2 else ["asia", "eu"],
            "damage": 100.0,
            "duration": 100.0,
            "severity": 0.9,
        }
        for i in range(1, 6)
    ]


def test_crisis_key_is_order_and_case_insensitive():
    assert crisis_key({"kind": "Energy_Shortage", "started_tick": 902, "targets": ["b", "a"]}) == (
        "energy_shortage",
        902,
        ("a", "b"),
    )


def test_duplicate_crises_collapse_and_report_pinned_fields():
    report = deduplicate_crises(duplicate_crises())

    assert report.input_count == 5
    assert len(report.unique) == 1
    assert report.removed_count == 4
    assert report.unique[0]["id"] == 1

    (group,) = report.groups
    assert group.copies == 5
    assert [d["id"] for d in group.duplicates] == [2, 3, 4, 5]
    assert group.pinned_fields == ("damage", "duration", "severity")
    assert report.pinned_fields == ["damage", "duration", "severity"]
    assert not report.is_healthy


def test_distinct_crises_are_kept_and_canonical_is_selectable():
    crises = duplicate_crises() + [
        {"id": 9, "kind": "energy_shortage", "started_tick": 903, "targets": ["eu"]},
        {"id": 10, "kind": "flood", "started_tick": 902, "targets": ["eu", "asia"]},
    ]
    report = deduplicate_crises(
        crises, choose_canonical=lambda members: max(members, key=lambda c: c["id"])
    )

    assert len(report.unique) == 3
    assert report.unique[0]["id"] == 5
    assert {c["id"] for c in report.unique} == {5, 9, 10}


def test_identity_keys_must_not_be_empty():
    with pytest.raises(ValueError):
        deduplicate_crises(duplicate_crises(), identity_keys=())


def test_diagnose_run_collects_crises_from_tick_snapshots():
    ticks = []
    for tick in range(2177, 2183):
        state = frozen_state(tick)
        state["crises"] = duplicate_crises()
        ticks.append(state)

    report = diagnose_run(ticks, ignore_paths=("tick", "crises"))

    assert report.liveness.verdict == "frozen"
    assert report.crises.input_count == 5  # re-listed each tick, collapsed on id
    assert len(report.crises.unique) == 1
    assert not report.is_healthy
    assert any("never changed" in p or "identical" in p for p in report.problems())
    assert any("duplicate crises" in p for p in report.problems())
    assert "unhealthy" in report.summary()
    assert json.loads(json.dumps(report.to_dict()))["healthy"] is False


def test_healthy_run_diagnoses_clean():
    ticks = [{"tick": t, "welfare": 40.0 + t, "crises": []} for t in range(5)]
    report = diagnose_run(ticks)

    assert report.is_healthy
    assert report.problems() == []
    assert "status: healthy" in report.summary()


def test_cli_exit_codes_and_json_output(tmp_path, capsys):
    bad = tmp_path / "frozen.json"
    bad.write_text(json.dumps({"ticks": [frozen_state(t) for t in range(4)]}))
    assert main([str(bad), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["liveness"]["verdict"] == "frozen"

    good = tmp_path / "live.json"
    good.write_text(json.dumps([{"tick": t, "welfare": float(t)} for t in range(4)]))
    assert main([str(good)]) == 0
    assert "liveness: live" in capsys.readouterr().out
