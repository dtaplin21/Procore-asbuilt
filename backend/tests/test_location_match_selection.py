"""Sheet-number filtering and the candidate tie-break live together."""

from ai.pipelines.drawing_location_resolver import ResolutionMethod
from ai.pipelines.location_match_orchestrator import select_best_location_match as orchestrator_select
from ai.pipelines.location_match_selection import (
    MethodCandidate,
    _is_sheet_ref_token,
    select_best_location_match,
)


def test_sheet_ref_tokens_are_drawing_numbers() -> None:
    assert _is_sheet_ref_token("C4.20") is True
    assert _is_sheet_ref_token("u1.c4.31") is True
    assert _is_sheet_ref_token("COLO") is False
    assert _is_sheet_ref_token("  ") is False


def test_unknown_method_loses_a_tie_to_a_known_method() -> None:
    candidates = [
        MethodCandidate(
            method=ResolutionMethod.UNRESOLVED,
            confidence=0.90,
            bbox_fractional=(0.1, 0.1, 0.2, 0.2),
        ),
        MethodCandidate(
            method=ResolutionMethod.ALIGNMENT,
            confidence=0.90,
            bbox_fractional=(0.3, 0.3, 0.4, 0.4),
        ),
    ]
    winner = select_best_location_match(candidates)
    assert winner is not None
    assert winner.method == ResolutionMethod.ALIGNMENT
    assert orchestrator_select is select_best_location_match
