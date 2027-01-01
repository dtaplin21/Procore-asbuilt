"""Tests for construction clue expansion."""

from ai.pipelines.clue_expander import expand_clue_value


def test_expand_sanitary_sewerage_includes_abbreviations() -> None:
    terms = expand_clue_value("33-Sanitary Sewerage")
    lowered = {term.lower() for term in terms}

    assert "33-sanitary sewerage" in lowered
    assert "sanitary sewer" in lowered
    assert "ss" in lowered
    assert "san" in lowered
    assert "sewer lateral" in lowered
    assert "cleanout" in lowered
    assert "manhole" in lowered


def test_expand_clue_value_deduplicates_case_insensitive() -> None:
    terms = expand_clue_value("sanitary sewer SS")
    lowered = [term.lower() for term in terms]

    assert lowered.count("ss") == 1
    assert lowered.count("sanitary sewer") == 1


def test_expand_empty_value_returns_empty_list() -> None:
    assert expand_clue_value("") == []


def test_expand_emits_known_phrases_found_inside_input() -> None:
    terms = expand_clue_value("Colo parking lot trench inspection")
    lowered = {term.lower() for term in terms}

    assert "colo parking lot trench inspection" in lowered
    assert "parking lot" in lowered
    assert "colo" in lowered
    assert "trench" in lowered


def test_expand_abbreviation_token_emits_canonical_phrase() -> None:
    terms = expand_clue_value("SS")
    lowered = {term.lower() for term in terms}

    assert "ss" in lowered
    assert "sanitary sewer" in lowered
    assert "sewer lateral" in lowered
    assert "san" in lowered


def test_expand_does_not_treat_hyphenated_codes_as_abbreviations() -> None:
    terms = expand_clue_value("SS-3")
    lowered = {term.lower() for term in terms}

    assert lowered == {"ss-3"}
