from pipeline_diagnostics import AggregateReport, Contribution, audit_aggregation


def test_clean_rollup_passes():
    result = audit_aggregation(
        [AggregateReport("energy_delivered", 30.0, component_count=3)],
        [
            Contribution("energy_delivered", "ca", 10.0),
            Contribution("energy_delivered", "us", 15.0),
            Contribution("energy_delivered", "mx", 5.0),
        ],
    )
    assert result.ok
    assert result.findings == []
    assert result.reconciliations[0].delta == 0.0


def test_double_counting_and_sum_mismatch_are_reported():
    result = audit_aggregation(
        [AggregateReport("energy_delivered", 25.0, component_count=3)],
        [
            Contribution("energy_delivered", "ca", 10.0),
            Contribution("energy_delivered", "ca", 10.0, source="retry"),
        ],
    )
    codes = {f.code for f in result.findings}
    assert codes == {"DOUBLE_COUNTED", "SUM_MISMATCH", "COUNT_MISMATCH"}
    assert not result.ok
    assert result.reconciliations[0].expected == 20.0
    assert result.reconciliations[0].delta == 5.0


def test_missing_aggregate_and_unsupported_aggregate():
    result = audit_aggregation(
        [AggregateReport("welfare", 42.0)],
        [Contribution("water_delivered", "ca", 3.0)],
    )
    by_code = {f.code: f for f in result.findings}
    assert by_code["MISSING_AGGREGATE"].metric == "water_delivered"
    assert by_code["UNSUPPORTED_AGGREGATE"].metric == "welfare"
    assert [w.code for w in result.warnings] == ["UNSUPPORTED_AGGREGATE"]


def test_tolerance_absorbs_float_noise():
    contributions = [Contribution("m", str(i), 0.1) for i in range(10)]
    result = audit_aggregation([AggregateReport("m", 1.0)], contributions)
    assert result.ok


def test_non_finite_value_is_an_error():
    result = audit_aggregation(
        [AggregateReport("m", 1.0)],
        [Contribution("m", "a", float("nan"))],
    )
    assert [f.code for f in result.errors] == ["NON_FINITE"]
    assert result.reconciliations[0].expected is None
