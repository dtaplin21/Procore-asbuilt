"""Catalog of drawing-page inspection types.

This list is independent of VocabCategory.INSPECTION_TYPE. Evidence-run
vocabulary stays on the extraction pipeline; drawing highlights use these
twelve canonical names.
"""

from __future__ import annotations

from models.drawing_inspection_layer import DRAWING_INSPECTION_TYPES

DRAWING_INSPECTION_TYPE_SLUGS: tuple[str, ...] = (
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

# Extra surface forms used by the layer backfill. Hyphen aliases such as
# Mechanical-Wet canonicalize through hyphen-to-space.
_EXTRA_ALIASES: dict[str, str] = {
    "fp": "Fire Protection",
    "medical gas": "Med Gas",
    "fire stopping": "Firestopping",
}


def _normalize_surface(value: str) -> str:
    return " ".join(value.strip().lower().replace("-", " ").split())


def _build_lookup() -> dict[str, str]:
    lookup: dict[str, str] = {}
    for canonical, slug in zip(DRAWING_INSPECTION_TYPES, DRAWING_INSPECTION_TYPE_SLUGS, strict=True):
        lookup[_normalize_surface(canonical)] = canonical
        lookup[_normalize_surface(slug)] = canonical
    for alias, canonical in _EXTRA_ALIASES.items():
        lookup[_normalize_surface(alias)] = canonical
    return lookup


_LOOKUP = _build_lookup()
_SLUG_BY_CANONICAL = {
    canonical: slug
    for canonical, slug in zip(DRAWING_INSPECTION_TYPES, DRAWING_INSPECTION_TYPE_SLUGS, strict=True)
}


def canonicalize_drawing_inspection_type(value: str | None) -> str | None:
    """Map trim/case/hyphen/slug variants to a canonical catalog name."""
    if value is None:
        return None
    needle = _normalize_surface(str(value))
    if not needle:
        return None
    return _LOOKUP.get(needle)


def require_drawing_inspection_type(value: str | None) -> str:
    canonical = canonicalize_drawing_inspection_type(value)
    if canonical is None:
        raise ValueError(f"inspection_type {value!r} is not a drawing inspection type")
    return canonical


def drawing_inspection_type_slug(value: str | None) -> str | None:
    canonical = canonicalize_drawing_inspection_type(value)
    if canonical is None:
        return None
    return _SLUG_BY_CANONICAL[canonical]


def is_drawing_inspection_type(value: str | None) -> bool:
    return canonicalize_drawing_inspection_type(value) is not None
