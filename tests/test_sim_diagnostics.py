"""Tests for the sim_diagnostics module (liveness + settlement repair)."""
from __future__ import annotations

import json

from sim_diagnostics import (
    LivenessMonitor,
    TickRecord,
    analyze_liveness,
    apply_repairs,
    audit_contracts,
    detect_duplicate_events,
    detect_stalls,
    detect_tick_jumps,
    hash_state,
)
from sim_diagnostics.__main__ import main as cli_main


def rec(tick, h):
    return TickRecord(tick=tick, state_hash=h)


# ------------------------------------------------------------- liveness --

def test_detect_stalls_finds_byte_identical_run():
    records = [rec(t, "same") for t in range(60, 890)] + [rec(890, "changed")]
    stalls = detect_stalls(records, min_length=3)
    assert len(stalls) == 1
    assert stalls[0].start_tick == 60
    assert stalls[0].end_tick == 889
    assert stalls[0].length == 830


def test_detect_stalls_ignores_short_runs():
    records = [rec(0, "a"), rec(1, "a"), rec(2, "b"), rec(3, "c")]
    assert detect_stalls(records, min_length=3) == []


def test_detect_tick_jumps_forward_and_backward():
    records = [rec(888, "a"), rec(889, "b"), rec(2165, "c"), rec(2100, "d")]
    jumps = detect_tick_jumps(records, max_gap=1)
    assert [(j.from_tick, j.to_tick) for j in jumps] == [(889, 2165), (2165, 2100)]
    assert jumps[0].gap == 1276


def test_detect_duplicate_events_five_crises_one_tick():
    events = [
        {"tick": 902, "kind": "drought", "targets": ["EU", "AF"]}
        for _ in range(5)
    ] + [{"tick": 903, "kind": "drought", "targets": ["EU", "AF"]}]
    dups = detect_duplicate_events(events)
    assert len(dups) == 1
    assert dups[0].tick == 902
    assert dups[0].count == 5


def test_analyze_liveness_healthy():
    records = [rec(t, f"h{t}") for t in range(10)]
    report = analyze_liveness(records, events=[{"tick": 1, "kind": "flood", "targets": []}])
    assert report.healthy
    assert "OK" in report.summary()


def test_hash_state_deterministic_and_order_insensitive():
    assert hash_state({"a": 1, "b": [2, 3]}) == hash_state({"b": [2, 3], "a": 1})
    assert hash_state({"a": 1}) != hash_state({"a": 2})


def test_liveness_monitor_reports_stall_once_and_jump():
    monitor = LivenessMonitor(min_stall_length=3, max_tick_gap=1)
    frozen = {"agents": {}, "tick_independent": True}
    assert monitor.observe(1, frozen) == []
    assert monitor.observe(2, frozen) == []
    findings = monitor.observe(3, frozen)
    assert len(findings) == 1 and "stall" in findings[0]
    assert monitor.observe(4, frozen) == []  # not re-reported
    findings = monitor.observe(500, {"changed": True})
    assert len(findings) == 1 and "tick jump" in findings[0]


# ----------------------------------------------------------- settlement --

def make_contract(**overrides):
    base = {
        "id": 1, "provider": "CA", "receiver": "US", "resource": "energy",
        "quantity": 50.0, "duration_ticks": 5, "fulfilled_ticks": 0,
        "status": "active", "created_tick": 0,
    }
    base.update(overrides)
    return base


def test_audit_overfulfilled_contract():
    report = audit_contracts([make_contract(fulfilled_ticks=9)], current_tick=10)
    kinds = [f.kind for f in report.findings]
    assert kinds == ["overfulfilled"]
    repaired = apply_repairs([make_contract(fulfilled_ticks=9)], report.repairs)
    assert repaired[0]["fulfilled_ticks"] == 5
    assert repaired[0]["status"] == "fulfilled"
    assert any("repair" in h for h in repaired[0]["history"])


def test_audit_expired_active_and_stale_proposed():
    contracts = [
        make_contract(id=1, fulfilled_ticks=5),
        make_contract(id=2, status="proposed", resource="water", created_tick=0),
    ]
    report = audit_contracts(contracts, current_tick=100, stale_proposed_after=20)
    kinds = sorted(f.kind for f in report.findings)
    assert kinds == ["expired_active", "stale_proposed"]
    repaired = {c["id"]: c for c in apply_repairs(contracts, report.repairs)}
    assert repaired[1]["status"] == "fulfilled"
    assert repaired[2]["status"] == "cancelled"


def test_audit_duplicate_contracts_keeps_lowest_id():
    contracts = [make_contract(id=i) for i in (7, 3, 5)]
    report = audit_contracts(contracts, current_tick=1)
    dup_ids = sorted(f.contract_id for f in report.findings if f.kind == "duplicate_contract")
    assert dup_ids == [5, 7]
    repaired = {c["id"]: c for c in apply_repairs(contracts, report.repairs)}
    assert repaired[3]["status"] == "active"
    assert repaired[5]["status"] == "cancelled"
    assert repaired[7]["status"] == "cancelled"


def test_audit_invalid_terms():
    report = audit_contracts([make_contract(quantity=-1)], current_tick=0)
    assert [f.kind for f in report.findings] == ["invalid_terms"]
    assert report.repairs[0].patch == {"status": "cancelled"}


def test_apply_repairs_does_not_mutate_input():
    contracts = [make_contract(fulfilled_ticks=9)]
    report = audit_contracts(contracts, current_tick=10)
    apply_repairs(contracts, report.repairs)
    assert contracts[0]["fulfilled_ticks"] == 9
    assert contracts[0]["status"] == "active"


def test_healthy_settlement():
    report = audit_contracts([make_contract(fulfilled_ticks=2)], current_tick=3)
    assert report.healthy
    assert "OK" in report.summary()


# ------------------------------------------------------------------ cli --

def test_cli_end_to_end(tmp_path, capsys):
    ticks = tmp_path / "ticks.jsonl"
    ticks.write_text("\n".join(
        json.dumps({"tick": t, "state_hash": "same" if t < 8 else f"h{t}"})
        for t in range(10)
    ))
    contracts = tmp_path / "contracts.json"
    contracts.write_text(json.dumps([make_contract(fulfilled_ticks=9)]))
    out = tmp_path / "repaired.json"

    exit_code = cli_main([
        "--ticks", str(ticks), "--contracts", str(contracts),
        "--current-tick", "10", "--apply-repairs", str(out),
    ])
    assert exit_code == 1  # anomalies found
    result = json.loads(capsys.readouterr().out)
    assert result["liveness"]["stalls"][0]["length"] == 8
    assert not result["settlement"]["healthy"]
    repaired = json.loads(out.read_text())
    assert repaired[0]["status"] == "fulfilled"


def test_cli_healthy_exit_zero(tmp_path, capsys):
    ticks = tmp_path / "ticks.jsonl"
    ticks.write_text("\n".join(json.dumps({"tick": t, "state_hash": f"h{t}"}) for t in range(5)))
    assert cli_main(["--ticks", str(ticks)]) == 0
    assert json.loads(capsys.readouterr().out)["liveness"]["healthy"]
