"""Tests for PDF investigation agent tools."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import fitz
import pytest

from ai.agents.tools.pdf_investigation import (
    extract_page_clues,
    follow_and_capture_links,
    investigate_pdf_links,
    list_pdf_hyperlinks,
    render_pdf_page,
    run_pdf_investigation,
)
from ai.pipelines.evidence_page_investigation import PageInvestigationResult
from ai.pipelines.pdf_link_follower import (
    FetchedLinkedPdf,
    LinkFollowResult,
    PdfLinkKind,
)


def _pdf_with_internal_link(tmp_path: Path) -> Path:
    doc = fitz.open()
    doc.new_page()
    doc.new_page()
    p0 = doc[0]
    p1 = doc[1]
    p0.insert_text((72, 72), "See detail on page 2")
    p1.insert_text((72, 72), "Location: COLO STA 10+50")
    p0.insert_link(
        {
            "kind": fitz.LINK_GOTO,
            "page": 1,
            "from": fitz.Rect(72, 60, 300, 90),
            "to": fitz.Point(72, 72),
        }
    )
    path = tmp_path / "linked.pdf"
    doc.save(path)
    doc.close()
    return path


def test_list_pdf_hyperlinks_finds_internal_link(tmp_path: Path) -> None:
    pdf_path = _pdf_with_internal_link(tmp_path)

    links = list_pdf_hyperlinks(pdf_path)

    assert len(links) == 1
    assert links[0].kind == PdfLinkKind.INTERNAL_PAGE
    assert links[0].target_page == 1


def test_render_pdf_page_writes_png(tmp_path: Path) -> None:
    pdf_path = _pdf_with_internal_link(tmp_path)

    rendered = render_pdf_page(pdf_path, page=2)

    assert rendered.page == 2
    assert rendered.png_path.exists()
    assert rendered.png_path.suffix == ".png"
    assert rendered.width_pt is not None
    rendered.png_path.unlink(missing_ok=True)


@patch("ai.pipelines.evidence_page_investigation.investigate_pdf_page")
def test_extract_page_clues_returns_counts(
    mock_investigate_page: MagicMock,
    tmp_path: Path,
) -> None:
    from ai.pipelines.document_text_extraction import (
        BoundingBox,
        ExtractedDocument,
        PositionedWord,
        SourceFormat,
    )

    pdf_path = _pdf_with_internal_link(tmp_path)
    from ai.pipelines.evidence_page_investigation import PageInvestigationResult

    mock_investigate_page.return_value = PageInvestigationResult(
        page=1,
        ocr_text="Location: COLO STA 10+50",
        vision_text="",
        combined_text="Location: COLO STA 10+50",
        ocr_word_count=4,
        vision_word_count=0,
    )

    clues = extract_page_clues(pdf_path, page=2)

    assert clues["word_count"] == 4
    assert clues["positioned_term_count"] >= 0
    assert "COLO" in clues["text"]
    assert "10+50" in clues["survey_hints"]["stations"]


@patch("ai.pipelines.evidence_page_investigation.investigate_pdf_all_pages")
def test_extract_attachment_clues_aggregates_all_pages(
    mock_investigate_all: MagicMock,
    tmp_path: Path,
) -> None:
    from ai.agents.tools.pdf_investigation import extract_attachment_clues
    from ai.pipelines.document_text_extraction import ExtractedDocument, SourceFormat
    from ai.pipelines.evidence_page_investigation import PageInvestigationResult

    document = ExtractedDocument(
        source_format=SourceFormat.SCANNED_PDF,
        page_count=2,
        words=[],
    )
    mock_investigate_all.return_value = (
        (
            PageInvestigationResult(
                page=1,
                ocr_text="10+00",
                vision_text="",
                combined_text="10+00",
                ocr_word_count=1,
                vision_word_count=0,
            ),
            PageInvestigationResult(
                page=2,
                ocr_text="10+90.95",
                vision_text="",
                combined_text="10+90.95",
                ocr_word_count=1,
                vision_word_count=0,
            ),
        ),
        document,
    )

    clues = extract_attachment_clues(tmp_path / "install.pdf")

    mock_investigate_all.assert_called_once()
    assert clues["page_count"] == 2
    assert "10+00" in clues["text"]
    assert "10+90.95" in clues["text"]
    assert "10+00" in clues["survey_hints"]["stations"]
    assert "10+90.95" in clues["survey_hints"]["stations"]
    assert len(clues["page_investigations"]) == 2


@patch("ai.agents.tools.pdf_investigation.follow_and_capture_links")
@patch("ai.pipelines.evidence_page_investigation.investigate_pdf_page")
@patch("ai.pipelines.evidence_page_investigation.extract_inspection_document")
@patch("ai.agents.tools.pdf_investigation.extract_attachment_clues")
def test_investigate_pdf_links_external_and_internal(
    mock_extract_attachment_clues: MagicMock,
    mock_extract_inspection_document: MagicMock,
    mock_investigate_pdf_page: MagicMock,
    mock_follow: MagicMock,
    tmp_path: Path,
) -> None:
    pdf_path = _pdf_with_internal_link(tmp_path)
    mock_follow.return_value = LinkFollowResult(
        fetched_pdfs=[
            FetchedLinkedPdf(
                url="https://example.com/install.pdf",
                filename="install.pdf",
                body=b"%PDF-1.4 mock",
                pages=1,
                content_type="application/pdf",
                text="Sanitary sewer install",
            )
        ],
        followed_count=2,
    )
    mock_extract_attachment_clues.return_value = {
        "text": "Location: COLO",
        "word_count": 2,
        "page_count": 1,
        "positioned_term_count": 1,
        "survey_hints": {"stations": [], "coordinate_pairs": []},
    }
    mock_extract_inspection_document.return_value.full_text.return_value = (
        "See detail on page 2"
    )
    mock_investigate_pdf_page.return_value = PageInvestigationResult(
        page=2,
        ocr_text="Location: COLO STA 10+50",
        vision_text="",
        combined_text="Location: COLO STA 10+50",
        ocr_word_count=4,
        vision_word_count=0,
    )

    summaries = investigate_pdf_links(pdf_path, max_links=10)

    assert mock_follow.called
    assert mock_extract_attachment_clues.call_count >= 1
    assert mock_investigate_pdf_page.call_count >= 1
    urls = {item.url for item in summaries}
    assert "https://example.com/install.pdf" in urls
    assert "internal:page-2" in urls
    assert all(item.text_preview for item in summaries)
    assert all(item.drawing_id is None for item in summaries)


def test_follow_and_capture_links_delegates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "ai.pipelines.pdf_link_follower.settings.pdf_link_follow_enabled",
        True,
    )
    pdf_path = _pdf_with_internal_link(tmp_path)

    result = follow_and_capture_links(pdf_path)

    assert isinstance(result, LinkFollowResult)
    assert "COLO" in result.supplemental_text


@patch("ai.agents.tools.pdf_investigation.extract_document")
@patch("ai.agents.tools.pdf_investigation.follow_and_capture_links")
def test_run_pdf_investigation_returns_link_result_and_merged_text(
    mock_follow: MagicMock,
    mock_extract: MagicMock,
    tmp_path: Path,
) -> None:
    from ai.pipelines.document_text_extraction import ExtractedDocument, SourceFormat

    pdf_path = tmp_path / "report.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    mock_extract.return_value = ExtractedDocument(
        source_format=SourceFormat.NATIVE_PDF,
        page_count=1,
        words=[],
    )
    mock_follow.return_value = LinkFollowResult(
        supplemental_text="Linked install sheet",
        followed_count=1,
    )

    payload = run_pdf_investigation(pdf_path, max_links=0)

    assert payload.link_result is mock_follow.return_value
    assert payload.base_text == ""
    assert payload.merged_text == "Linked install sheet"
    assert payload.links_followed == 1
