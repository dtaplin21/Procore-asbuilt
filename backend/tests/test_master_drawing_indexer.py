"""Tests for master drawing OCR ingest (Phase 2)."""

from __future__ import annotations

from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session

from ai.pipelines.document_text_extraction import (
    BoundingBox,
    ExtractedDocument,
    PositionedWord,
    SourceFormat,
)
from ai.pipelines.master_drawing_indexer import (
    IndexResult,
    _native_text_looks_garbled,
    build_page_meta_json,
    extract_drawing_document,
    index_master_drawing,
    normalize_token_text,
    persist_text_elements,
    word_bbox_json,
)
from models.drawing_text_element import DrawingTextElement
from models.models import Drawing


def _word(text: str, page_index: int = 0) -> PositionedWord:
    return PositionedWord(
        text=text,
        bbox=BoundingBox(
            x=61.2,
            y=158.4,
            width=40.0,
            height=12.0,
            page_width=612.0,
            page_height=792.0,
        ),
        page_index=page_index,
        ocr_confidence=0.95,
    )


def test_index_result_stats_includes_legend_index() -> None:
    result = IndexResult(
        pages=1,
        text_elements=10,
        legend_index={
            "legend_rect": [0.7, 0.02, 0.98, 0.135],
            "legend_line_row_count": 9,
            "legend_line_rows": [{"text": "Property line"}],
        },
    )
    stats = result.to_stats_json()
    assert stats["legend_index"]["legend_line_row_count"] == 9


def test_index_result_stats_includes_landmarks() -> None:
    result = IndexResult(pages=2, text_elements=100, survey_points=3, landmarks=7)
    assert result.to_stats_json() == {
        "pages": 2,
        "text_elements": 100,
        "regions": 0,
        "survey_points": 3,
        "landmarks": 7,
        "scale_found": False,
    }


def test_normalize_token_text() -> None:
    assert normalize_token_text("  SS-3  ") == "ss-3"


def test_word_bbox_json_uses_fractional_corners() -> None:
    assert word_bbox_json(_word("SS")) == pytest.approx(
        {"x0": 0.1, "y0": 0.2, "x1": 0.1 + 40 / 612, "y1": 0.2 + 12 / 792}
    )


def test_extract_drawing_document_respects_max_pages(tmp_path: Path) -> None:
    fake_doc = ExtractedDocument(
        source_format=SourceFormat.NATIVE_PDF,
        page_count=3,
        words=[
            _word("A", page_index=0),
            _word("B", page_index=1),
            _word("C", page_index=2),
        ],
    )
    fake_ocr = ExtractedDocument(
        source_format=SourceFormat.SCANNED_PDF,
        page_count=3,
        words=[_word("OCR", page_index=0)],
    )
    pdf_path = tmp_path / "master.pdf"
    pdf_path.write_bytes(b"%PDF")

    with (
        patch(
            "ai.pipelines.master_drawing_indexer.extract_document",
            return_value=fake_doc,
        ),
        patch(
            "ai.pipelines.master_drawing_indexer.extract_document_via_ocr",
            return_value=fake_ocr,
        ),
        patch(
            "ai.pipelines.master_drawing_indexer._index_max_pages",
            return_value=2,
        ),
        patch(
            "ai.pipelines.master_drawing_indexer._use_document_ai_for_master_index",
            return_value=False,
        ),
    ):
        extracted = extract_drawing_document(pdf_path)

    assert extracted.page_count == 2
    assert extracted.source_format == SourceFormat.HYBRID_PDF
    assert {word.text for word in extracted.words} == {"A", "B", "OCR"}


def test_native_text_looks_garbled_detects_cad_font_encoding() -> None:
    garbage_words = [
        _word("5($'<"),
        _word("0$<"),
        _word("129"),
        _word(")&%"),
        _word("6(9"),
    ] * 5
    document = ExtractedDocument(
        source_format=SourceFormat.NATIVE_PDF,
        page_count=1,
        words=garbage_words,
    )

    assert _native_text_looks_garbled(document) is True


def test_native_text_looks_garbled_accepts_readable_native_layer() -> None:
    document = ExtractedDocument(
        source_format=SourceFormat.NATIVE_PDF,
        page_count=1,
        words=[_word("STA 10+00"), _word("SS-3"), _word("COLO")] * 8,
    )

    assert _native_text_looks_garbled(document) is False


def test_extract_drawing_document_for_inspection_uses_master_path_when_aligned(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from config import settings

    monkeypatch.setattr(settings, "inspection_index_align_with_master", True)
    monkeypatch.setattr(settings, "document_ai_enabled", False)
    pdf_path = tmp_path / "inspection.pdf"
    pdf_path.write_bytes(b"%PDF")
    native = ExtractedDocument(
        source_format=SourceFormat.NATIVE_PDF,
        page_count=1,
        words=[_word("STA 10+00")],
    )
    with patch(
        "ai.pipelines.master_drawing_indexer.extract_document",
        return_value=native,
    ) as native_mock:
        with patch(
            "ai.pipelines.master_drawing_indexer.extract_document_via_ocr",
        ) as ocr_mock:
            ocr_mock.return_value = ExtractedDocument(
                source_format=SourceFormat.SCANNED_PDF,
                page_count=1,
                words=[],
            )
            from ai.pipelines.master_drawing_indexer import (
                extract_drawing_document_for_inspection,
            )

            extract_drawing_document_for_inspection(pdf_path)

    native_mock.assert_called_once()
    ocr_mock.assert_called_once()


def test_extract_drawing_document_force_ocr_for_linked_evidence(tmp_path: Path) -> None:
    pdf_path = tmp_path / "install.pdf"
    pdf_path.write_bytes(b"%PDF")
    ocr_doc = ExtractedDocument(
        source_format=SourceFormat.SCANNED_PDF,
        page_count=2,
        words=[_word("2131764.84"), _word("6051541.82")],
    )

    with patch(
        "ai.pipelines.master_drawing_indexer.extract_document_via_ocr",
        return_value=ocr_doc,
    ) as ocr_mock:
        extracted = extract_drawing_document(pdf_path, force_ocr=True)

    ocr_mock.assert_called_once()
    assert extracted.source_format == SourceFormat.SCANNED_PDF
    assert any("2131764" in word.text for word in extracted.words)


def test_extract_drawing_document_uses_document_ai_when_enabled(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from config import settings

    monkeypatch.setattr(settings, "document_ai_enabled", True)
    monkeypatch.setattr(
        "ai.pipelines.master_drawing_indexer.document_ai_configured",
        lambda: True,
    )

    pdf_path = tmp_path / "cad.pdf"
    pdf_path.write_bytes(b"%PDF")
    native_doc = ExtractedDocument(
        source_format=SourceFormat.NATIVE_PDF,
        page_count=1,
        words=[_word("UCSF")],
    )
    docai_doc = ExtractedDocument(
        source_format=SourceFormat.SCANNED_PDF,
        page_count=1,
        words=[
            PositionedWord(
                text="HIGHWAY",
                bbox=_word("x").bbox,
                page_index=0,
                ocr_confidence=0.9,
                token_source="document_ai",
            )
        ],
    )

    with (
        patch(
            "ai.pipelines.master_drawing_indexer.extract_document",
            return_value=native_doc,
        ),
        patch(
            "ai.pipelines.master_drawing_indexer.extract_document_via_document_ai",
            return_value=docai_doc,
        ) as docai_mock,
        patch(
            "ai.pipelines.master_drawing_indexer.extract_document_via_ocr",
        ) as ocr_mock,
    ):
        extracted = extract_drawing_document(pdf_path)

    docai_mock.assert_called_once()
    ocr_mock.assert_not_called()
    assert extracted.source_format == SourceFormat.HYBRID_PDF
    texts = {word.text for word in extracted.words}
    assert texts == {"UCSF", "HIGHWAY"}
    by_source = {word.text: word.token_source for word in extracted.words}
    assert by_source["HIGHWAY"] == "document_ai"


def test_extract_drawing_document_always_hybrid_for_masters(tmp_path: Path) -> None:
    pdf_path = tmp_path / "cad.pdf"
    pdf_path.write_bytes(b"%PDF")
    native_doc = ExtractedDocument(
        source_format=SourceFormat.NATIVE_PDF,
        page_count=1,
        words=[_word("UCSF"), _word("5($'<"), _word("0$<")] * 4,
    )
    ocr_doc = ExtractedDocument(
        source_format=SourceFormat.SCANNED_PDF,
        page_count=1,
        words=[_word("11+14.23"), _word("2131764.84"), _word("SSMH")],
    )

    with (
        patch(
            "ai.pipelines.master_drawing_indexer.extract_document",
            return_value=native_doc,
        ),
        patch(
            "ai.pipelines.master_drawing_indexer.extract_document_via_ocr",
            return_value=ocr_doc,
        ) as ocr_mock,
        patch(
            "ai.pipelines.master_drawing_indexer._use_document_ai_for_master_index",
            return_value=False,
        ),
    ):
        extracted = extract_drawing_document(pdf_path)

    ocr_mock.assert_called_once()
    assert extracted.source_format == SourceFormat.HYBRID_PDF
    assert any("11+14" in word.text for word in extracted.words)
    assert any(word.text == "UCSF" for word in extracted.words)


def test_persist_text_elements_uses_token_source_document_ai(
    db_session: Session,
    seeded_ready_pdf_drawing: Drawing,
) -> None:
    drawing_id = cast(int, seeded_ready_pdf_drawing.id)
    words = [
        PositionedWord(
            text="MLK",
            bbox=_word("MLK").bbox,
            page_index=0,
            token_source="document_ai",
        )
    ]
    count = persist_text_elements(
        db_session,
        drawing_id,
        words,
        SourceFormat.HYBRID_PDF,
    )
    db_session.commit()
    row = (
        db_session.query(DrawingTextElement)
        .filter(DrawingTextElement.master_drawing_id == drawing_id)
        .one()
    )
    assert count == 1
    assert cast(str, row.source) == "document_ai"


def test_persist_text_elements(db_session: Session, seeded_ready_pdf_drawing: Drawing) -> None:
    drawing_id = cast(int, seeded_ready_pdf_drawing.id)
    words = [_word("SS"), _word("COLO")]

    count = persist_text_elements(
        db_session,
        drawing_id,
        words,
        SourceFormat.NATIVE_PDF,
    )
    db_session.commit()

    rows = (
        db_session.query(DrawingTextElement)
        .filter(DrawingTextElement.master_drawing_id == drawing_id)
        .order_by(DrawingTextElement.text.asc())
        .all()
    )

    assert count == 2
    assert [cast(str, row.text) for row in rows] == ["COLO", "SS"]
    assert cast(str, rows[0].text_normalized) == "colo"
    assert cast(str, rows[0].source) == "native_pdf"
    bbox = cast(dict[str, float], rows[0].bbox_json)
    assert bbox["x0"] == pytest.approx(0.1)


def test_master_drawing_indexer_persists_elements(
    db_session: Session,
    seeded_ready_pdf_drawing: Drawing,
) -> None:
    drawing_id = cast(int, seeded_ready_pdf_drawing.id)

    result = index_master_drawing(drawing_id, db_session)
    db_session.commit()

    rows = (
        db_session.query(DrawingTextElement)
        .filter(DrawingTextElement.master_drawing_id == drawing_id)
        .all()
    )

    assert isinstance(result, IndexResult)
    assert result.pages >= 1
    assert result.text_elements == len(rows)
    assert result.text_elements >= 1
    assert any("test" in row.text_normalized for row in rows)


def test_build_page_meta_json_uses_pdf_and_renditions(
    db_session: Session,
    seeded_ready_pdf_drawing: Drawing,
) -> None:
    drawing_id = cast(int, seeded_ready_pdf_drawing.id)
    storage_key = cast(str, seeded_ready_pdf_drawing.storage_key)
    from services.storage import open_storage_path

    page_meta = build_page_meta_json(
        db_session,
        drawing_id,
        open_storage_path(storage_key),
        page_count=cast(int, seeded_ready_pdf_drawing.page_count or 1),
    )

    assert len(page_meta) >= 1
    assert page_meta[0]["page"] == 1
    assert page_meta[0]["width_pt"] == pytest.approx(200.0)
    assert page_meta[0]["height_pt"] == pytest.approx(200.0)
    assert page_meta[0]["page_width_in"] == pytest.approx(200.0 / 72.0)
    assert page_meta[0]["page_height_in"] == pytest.approx(200.0 / 72.0)
    rendition = seeded_ready_pdf_drawing.renditions[0]
    assert page_meta[0]["width_px"] == rendition.width_px
    assert page_meta[0]["height_px"] == rendition.height_px
