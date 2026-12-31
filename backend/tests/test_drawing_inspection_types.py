"""Drawing-page inspection type catalog canonicalization."""

from __future__ import annotations

import pytest

from models.drawing_inspection_layer import DRAWING_INSPECTION_TYPES
from services.drawing_inspection_types import (
    DRAWING_INSPECTION_TYPE_SLUGS,
    canonicalize_drawing_inspection_type,
    drawing_inspection_type_slug,
)


def test_catalog_order_matches_the_photo_list():
    assert DRAWING_INSPECTION_TYPES == (
        "Civil",
        "Structural",
        "Architectural",
        "Fire Protection",
        "Mechanical Dry",
        "Electrical",
        "Mechanical Wet",
        "Plumbing",
        "Med Gas",
        "Drywall",
        "Suspended Ceiling",
        "Firestopping",
    )
    assert DRAWING_INSPECTION_TYPE_SLUGS == (
        "civil",
        "structural",
        "architectural",
        "fire-protection",
        "mechanical-dry",
        "electrical",
        "mechanical-wet",
        "plumbing",
        "med-gas",
        "drywall",
        "suspended-ceiling",
        "firestopping",
    )


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("  civil ", "Civil"),
        ("FIRE PROTECTION", "Fire Protection"),
        ("Mechanical-Wet", "Mechanical Wet"),
        ("Mechanical-Dry", "Mechanical Dry"),
        ("Med-Gas", "Med Gas"),
        ("Suspended-Ceiling", "Suspended Ceiling"),
        ("mechanical-wet", "Mechanical Wet"),
        ("medical gas", "Med Gas"),
        ("fire stopping", "Firestopping"),
    ],
)
def test_canonicalize_trim_case_and_hyphen_aliases(raw, canonical):
    assert canonicalize_drawing_inspection_type(raw) == canonical
    assert drawing_inspection_type_slug(raw) == drawing_inspection_type_slug(canonical)


def test_unknown_and_evidence_vocab_terms_do_not_canonicalize():
    assert canonicalize_drawing_inspection_type("Final") is None
    assert canonicalize_drawing_inspection_type("Rough In") is None
    assert canonicalize_drawing_inspection_type("") is None
    assert canonicalize_drawing_inspection_type(None) is None
