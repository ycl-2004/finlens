"""Section-aware SEC 10-K/10-Q/8-K chunker emitting deterministic citation anchors."""

from __future__ import annotations

import re

from finlens.domain.schemas import FilingChunk, FilingDocument

# Whitespace that stays on the line
_GAP = r"[^\S\n]"
# An SEC item heading on a line of its own: "ITEM 1A.", "Item 7. Management's Discussion ...",
# "PART II" then "Item 5.", "Item 2.02". Group 2 is the title when it shares the line.
_ITEM_HEADING_RE = re.compile(
    rf"(?im)^(?:part\s+[ivx]+\s*[-\u2013\u2014]?\s*)?(item{_GAP}+\d+(?:\.\d+)?[a-z]?)"
    rf"{_GAP}*[.\-\u2013\u2014:]?{_GAP}*([^\n]{{0,200}})$"
)
# The sentence goes on: "see Item 1A, ...", "Item 8 of this report", '"Item 1. Business" above'
_SENTENCE_GOES_ON_RE = re.compile(r"\s*[a-z,.;:)\"\u201d\u2019'\-\u2013\u2014]")
# A section this short holds no content: "None.", "[Reserved]"
_MIN_SECTION_CHARS = 120
# A table of contents: at least this many headings in a row, each followed by less than this much
# text, whose items all come again further down
_TOC_MIN_ENTRIES = 5
_TOC_ENTRY_MAX_CHARS = 1000
_UNSECTIONED = "General"
# A sentence ends at ".", "!" or "?" when the next word begins like a sentence. An abbreviation
# before a capital ("U.S. Treasury") reads as an end too, which only adds a place to cut.
_SENTENCE_BREAK_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"\u201c(])")


def _normalize_section_slug(raw_item: str) -> str:
    cleaned = re.sub(r"\s+", "", raw_item).upper()
    # "ITEM1A" -> "Item1A", "ITEM2.02" -> "Item2.02"
    if cleaned.startswith("ITEM"):
        return "Item" + cleaned[4:]
    return cleaned or _UNSECTIONED


def _item_order(slug: str) -> tuple[float, str]:
    """Where an item stands in its form: "Item7A" -> (7.0, "A"), "Item2.02" -> (2.02, "")."""
    m = re.fullmatch(r"Item(\d+(?:\.\d+)?)([A-Z]?)", slug)
    return (float(m.group(1)), m.group(2)) if m else (0.0, "")


def _is_cross_reference(text: str, heading: re.Match[str]) -> bool:
    """An item named inside a sentence, which the cleaned text may put on a line of its own."""
    return bool(
        _SENTENCE_GOES_ON_RE.match(heading.group(2))
        or _SENTENCE_GOES_ON_RE.match(text, heading.end())
    )


def _extract_sections(text: str) -> list[tuple[str, str]]:
    """Split cleaned SEC filing text into (section slug, body) segments in document order.

    Every character from the first heading on lands in a segment, except the lines of a table of
    contents and segments too short to hold content. A slug comes back more than once when its
    heading does (Part I and Part II of a 10-Q both have an Item 1). Three things that look like
    section starts are handled apart:

    - a cross-reference inside a sentence does not start a section;
    - the same heading repeated back to back is a running page header: one section;
    - the text after the last line of a table of contents, up to the first real heading, is front
      matter, filed under "General".

    Text before the first heading (the cover page) is left out.
    """
    headings = [m for m in _ITEM_HEADING_RE.finditer(text) if not _is_cross_reference(text, m)]
    if not headings:
        return [(_UNSECTIONED, text.strip())] if text.strip() else []

    slugs: list[str] = []
    bodies: list[str] = []
    for idx, m in enumerate(headings):
        slug = _normalize_section_slug(m.group(1))
        end = headings[idx + 1].start() if idx + 1 < len(headings) else len(text)
        if slugs and slugs[-1] == slug:
            bodies[-1] = f"{bodies[-1]}\n{text[m.start() : end].strip()}"
        else:
            slugs.append(slug)
            bodies.append(text[m.start() : end].strip())

    contents_lines: set[int] = set()
    front_matter: set[int] = set()
    idx = 0
    while idx < len(slugs):
        stop = idx
        while stop < len(slugs) and len(bodies[stop]) < _TOC_ENTRY_MAX_CHARS:
            stop += 1
        lines = [i for i in range(idx, stop) if slugs[i] in slugs[stop:]]
        if len(lines) >= _TOC_MIN_ENTRIES:
            contents_lines.update(lines)
            # The last line of the table runs on into whatever precedes the first real heading
            if (
                stop < len(slugs)
                and _item_order(slugs[stop]) > _item_order(slugs[stop - 1])
                and slugs[stop] in slugs[stop + 1 :]
            ):
                front_matter.add(stop)
        idx = max(stop, idx + 1)

    sections = [
        (_UNSECTIONED if i in front_matter else slug, body)
        for i, (slug, body) in enumerate(zip(slugs, bodies, strict=True))
        if i not in contents_lines and len(body) >= _MIN_SECTION_CHARS
    ]
    return sections or [(_UNSECTIONED, text.strip())]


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


def _pack_sentences(text: str, *, chunk_words: int, overlap_words: int) -> list[str]:
    """Cut a section into chunks of whole sentences, each at most `chunk_words` long.

    A chunk opens with the sentences that close the one before it, up to `overlap_words`, so a
    point made across a cut reads whole in one of the two. A run longer than a chunk with no
    sentence end in it (a statement table, a list) is cut by words.
    """
    chunks: list[str] = []
    current: list[str] = []
    count = 0
    for sentence in _SENTENCE_BREAK_RE.split(" ".join(text.split())):
        size = len(sentence.split())
        if size > chunk_words:
            if current:
                chunks.append(" ".join(current))
                current, count = [], 0
            chunks.extend(
                _sliding_window_words(
                    sentence, chunk_words=chunk_words, overlap_words=overlap_words
                )
            )
            continue
        if current and count + size > chunk_words:
            chunks.append(" ".join(current))
            carried: list[str] = []
            carried_words = 0
            for earlier in reversed(current):
                earlier_size = len(earlier.split())
                if carried_words + earlier_size > min(overlap_words, chunk_words - size):
                    break
                carried.insert(0, earlier)
                carried_words += earlier_size
            current, count = carried, carried_words
        if size:
            current.append(sentence)
            count += size
    if current:
        chunks.append(" ".join(current))
    return chunks


def chunk_filing_document(
    doc: FilingDocument,
    *,
    chunk_words: int = 320,
    overlap_words: int = 48,
    max_chunks_per_section: int | None = None,
) -> list[FilingChunk]:
    """Split a cleaned SEC FilingDocument into section-anchored FilingChunk records.

    Chunk ID format: `{TICKER}:{FILING_TYPE}:{FILING_DATE}:{SECTION}:{IDX:03d}`
    Example: `NVDA:10-K:2026-02-26:Item1A:002`

    Sections come first, size second: a filing is split at its item headings, and each section
    into chunks of whole sentences. The whole filing is chunked unless `max_chunks_per_section`
    asks for a sample. A section slug that comes back later in the filing goes on numbering where
    it stopped, so ids stay unique.
    """
    chunks: list[FilingChunk] = []
    next_index: dict[str, int] = {}

    for section_slug, body in _extract_sections(doc.text):
        windows = _pack_sentences(body, chunk_words=chunk_words, overlap_words=overlap_words)
        for content in windows[:max_chunks_per_section]:
            idx = next_index.get(section_slug, 0)
            next_index[section_slug] = idx + 1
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
