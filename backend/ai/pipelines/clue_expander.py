"""Expand construction clues into common drawing abbreviations and related search terms."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

EXPANSIONS = {
    "sanitary sewerage": ["sanitary sewer", "sanitary", "sewer", "SS", "SAN", "sewer lateral", "cleanout", "manhole"],
    "sanitary sewer": ["SS", "SAN", "sewer lateral", "cleanout", "manhole"],
    "sewer lateral": ["SS", "SAN", "sanitary sewer", "cleanout"],
    "manhole": ["MH", "M.H."],
    "cleanout": ["CO", "C.O."],
    "storm drainage": ["storm drain", "SD", "storm"],
    "storm drain": ["SD", "storm", "storm drainage"],
    "parking lot": ["lot", "pavement", "asphalt", "parking"],
    "colo": ["Colo", "COLO parking lot", "colocated", "colocation"],
    "utility line": ["utility", "util line"],
    "trench": ["utility trench", "excavation"],
}

KNOWN_PHRASES = {
    "sanitary sewerage",
    "sanitary sewer",
    "sewer lateral",
    "parking lot",
    "storm drainage",
    "storm drain",
    "manhole",
    "cleanout",
    "utility line",
    "colo",
    "trench",
}

# Single-token abbreviations expand to the canonical phrase and its synonyms.
ABBREVIATIONS = {
    "ss": "sanitary sewer",
    "san": "sanitary sewer",
    "mh": "manhole",
    "co": "cleanout",
    "sd": "storm drain",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9+]+)*")


def _dedupe_case_insensitive(terms: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for term in terms:
        key = term.lower()
        if key not in seen:
            seen.add(key)
            out.append(term)
    return out


def _append_phrase(phrase: str, terms: list[str], pending: list[str], seen_phrases: set[str]) -> None:
    key = phrase.lower()
    if key in seen_phrases:
        return
    seen_phrases.add(key)
    terms.append(phrase)
    for synonym in EXPANSIONS.get(key, []):
        terms.append(synonym)
        synonym_key = synonym.lower()
        if synonym_key in KNOWN_PHRASES and synonym_key not in seen_phrases:
            pending.append(synonym_key)


def expand_clue_value(
    value: str,
    *,
    session: Session | None = None,
    project_id: int | None = None,
) -> list[str]:
    if not value:
        return []

    raw = " ".join(value.split())
    lowered = raw.lower()
    terms: list[str] = [value]
    seen_phrases: set[str] = set()
    pending: list[str] = []

    # Known phrases contained in the value, longest first.
    for phrase in sorted(KNOWN_PHRASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(phrase)}\b", lowered):
            pending.append(phrase)

    for key, terms in EXPANSIONS.items():
        if key in normalized or any(k in normalized for k in key.split()):
            expanded.extend(terms)
    # Single-token abbreviations (SS -> SAN, sewer lateral, ...).
    # Keep hyphenated codes such as SS-3 intact so they are not treated as SS.
    for token in _TOKEN_RE.findall(lowered):
        canonical = ABBREVIATIONS.get(token)
        if canonical is None:
            continue
        terms.append(token)
        pending.append(canonical)

    while pending:
        _append_phrase(pending.pop(0), terms, pending, seen_phrases)

    if session is not None:
        from services.legend_lookup import expand_abbreviation, find_codes_for_term

        if len(raw.split()) > 1:
            terms.extend(find_codes_for_term(session, value, project_id))
        else:
            expansion = expand_abbreviation(session, value, project_id)
            if expansion:
                terms.append(expansion)

    return _dedupe_case_insensitive(terms)
