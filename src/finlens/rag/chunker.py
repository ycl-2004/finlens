"""Section-aware SEC 10-K/10-Q/8-K chunker emitting deterministic citation anchors."""

from __future__ import annotations

import re

from finlens.domain.schemas import FilingChunk, FilingDocument

# Matches standard SEC Item headings like "ITEM 1A. RISK FACTORS", "Item 7. Management's...", "Item 2.02"
_ITEM_HEADING_RE = re.compile(
    r"(?im)^(?:part\s+[ivx]+\s*[-\u2013\u2014]?\s*)?(item\s+\d+(?:\.\d+)?[a-z]?)\s*[\.\-\u2013\u2014:]?\s*([^\n]{0,100})$"
)


def _normalize_section_slug(raw_item: str) -> str:
    cleaned = re.sub(r"\s+", "", raw_item).upper()
    # "ITEM1A" -> "Item1A", "ITEM2.02" -> "Item2.02"
    if cleaned.startswith("ITEM"):
        return "Item" + cleaned[4:]
    return cleaned or "General"


def _extract_sections(text: str) -> list[tuple[str, str]]:
    """Split cleaned SEC filing text into (section_slug, section_body) segments.

    Filters out short Table-of-Contents stub matches (< 120 chars) so substantive
    Item 1A / Item 7 / Item 8 sections are kept cleanly.
    """
    matches = list(_ITEM_HEADING_RE.finditer(text))
    if not matches:
        return [("General", text.strip())] if text.strip() else []

    raw_sections: list[tuple[str, str]] = []
    for idx, m in enumerate(matches):
        slug = _normalize_section_slug(m.group(1))
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        if len(body) >= 120:
            raw_sections.append((slug, body))

    if not raw_sections:
        return [("General", text.strip())]

    # Merge duplicate section slugs by keeping the longest substantive body
    best_by_slug: dict[str, str] = {}
    order: list[str] = []
    for slug, body in raw_sections:
        if slug not in best_by_slug:
            order.append(slug)
            best_by_slug[slug] = body
        elif len(body) > len(best_by_slug[slug]):
            best_by_slug[slug] = body

    return [(slug, best_by_slug[slug]) for slug in order]


def _sliding_window_words(
    text: str,
    *,
    chunk_words: int = 320,
    overlap_words: int = 48,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    if len(words) <= chunk_words:
        return [" ".join(words)]

    step = max(chunk_words - overlap_words, 1)
    chunks: list[str] = []
    for start in range(0, len(words), step):
        window = words[start : start + chunk_words]
        if not window:
            break
        chunks.append(" ".join(window))
        if start + chunk_words >= len(words):
            break
    return chunks


def chunk_filing_document(
    doc: FilingDocument,
    *,
    chunk_words: int = 320,
    overlap_words: int = 48,
    max_chunks_per_section: int = 24,
) -> list[FilingChunk]:
    """Split a cleaned SEC FilingDocument into section-anchored FilingChunk records.

    Chunk ID format: `{TICKER}:{FILING_TYPE}:{FILING_DATE}:{SECTION}:{IDX:03d}`
    Example: `NVDA:10-K:2026-02-26:Item1A:002`
    """
    sections = _extract_sections(doc.text)
    chunks: list[FilingChunk] = []

    for section_slug, body in sections:
        windows = _sliding_window_words(body, chunk_words=chunk_words, overlap_words=overlap_words)
        for idx, content in enumerate(windows[:max_chunks_per_section]):
            word_count = len(content.split())
            token_estimate = max(1, int(word_count * 1.3))
            chunk_id = (
                f"{doc.ticker.upper()}:{doc.filing_type}:"
                f"{doc.filing_date.isoformat()}:{section_slug}:{idx:03d}"
            )
            chunks.append(
                FilingChunk(
                    chunk_id=chunk_id,
                    ticker=doc.ticker.upper(),
                    cik=doc.cik,
                    filing_type=doc.filing_type,
                    filing_date=doc.filing_date,
                    section=section_slug,
                    chunk_index=idx,
                    content=content,
                    token_count=token_estimate,
                )
            )

    return chunks
