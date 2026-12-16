"""Lookup and model-reply parsing for inspection type and outcome."""

from types import SimpleNamespace

from ai.pipelines.inspection_run_classification import (
    lookup_inspection_type_from_evidence,
    parse_inspection_type_response,
    parse_outcome_response,
)


def test_trade_lookup_wins_over_an_unrelated_spec() -> None:
    evidence = SimpleNamespace(trade="Mechanical", spec_section="99999 other")
    assert lookup_inspection_type_from_evidence(evidence) == "hvac"


def test_spec_prefix_lookup_when_trade_is_unknown() -> None:
    evidence = SimpleNamespace(trade="landscaping", spec_section="15830 - HVAC Controls")
    assert lookup_inspection_type_from_evidence(evidence) == "hvac"
    assert lookup_inspection_type_from_evidence(SimpleNamespace(trade="", spec_section="")) is None


def test_parse_type_and_outcome_replies() -> None:
    assert parse_inspection_type_response("Electrical") == "electrical"
    assert parse_inspection_type_response("not a type") == "unknown"
    assert parse_outcome_response("OUTCOME: fail\nNOTES: Slope is too flat.") == (
        "fail",
        "slope is too flat.",
    )
    assert parse_outcome_response("no outcome here") == ("unknown", "")
