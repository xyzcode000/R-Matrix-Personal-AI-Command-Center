from __future__ import annotations

from app.models.documents import DocumentChunk

CHUNK_SIZE = 800  # characters
CHUNK_OVERLAP = 100  # characters carried from one chunk into the next
# A paragraph/sentence boundary must land past this share of the window,
# otherwise the slice would be too short and we keep filling to CHUNK_SIZE.
MIN_BOUNDARY_RATIO = 0.5

_SENTENCE_ENDINGS = (". ", "! ", "? ", ".\n")


def _boundary_offset(window: str) -> int:
    """Length of this window up to a paragraph/sentence break, if there is one."""
    minimum = int(len(window) * MIN_BOUNDARY_RATIO)

    paragraph_break = window.rfind("\n\n")
    if paragraph_break >= minimum:
        # Include the blank line so the next chunk starts on a fresh paragraph.
        return paragraph_break + 2

    best = -1
    for marker in _SENTENCE_ENDINGS:
        position = window.rfind(marker)
        if position > best:
            best = position
    if best >= minimum:
        # Keep the sentence terminator in the chunk.
        return best + 1

    return len(window)


def split_text(text: str) -> list[str]:
    """Split one page's text into overlapping chunks of at most CHUNK_SIZE."""
    if not text:
        return []
    if len(text) <= CHUNK_SIZE:
        return [text]

    chunks: list[str] = []
    start = 0
    length = len(text)

    while start < length:
        end = min(start + CHUNK_SIZE, length)
        if end < length:
            end = start + _boundary_offset(text[start:end])

        piece = text[start:end]
        if piece.strip():
            chunks.append(piece)

        if end >= length:
            break
        # Overlap keeps context across the break while guaranteeing progress.
        start = max(end - CHUNK_OVERLAP, start + 1)

    return chunks


def chunk_pages(
    pages: list[dict],
    document_id: int,
    owner_id: int,
) -> list[DocumentChunk]:
    """Turn extracted pages into unsaved DocumentChunk objects.

    An extractor may set ``ocr: True`` on a page it had to read through OCR;
    that flag is copied onto every chunk of the page so the vault can say which
    text came from a scan.
    """
    chunks: list[DocumentChunk] = []
    global_index = 0

    for page in pages or []:
        text = (page.get("text") or "").strip()
        if not text:
            continue

        from_ocr = page.get("ocr")
        if not isinstance(from_ocr, bool):
            from_ocr = None

        for piece in split_text(text):
            chunks.append(
                DocumentChunk(
                    document_id=document_id,
                    owner_id=owner_id,
                    page_number=page.get("page"),
                    chunk_index=global_index,
                    content=piece,
                    char_count=len(piece),
                    section_hint=page.get("section_hint"),
                    index_status="pending",
                    from_ocr=from_ocr,
                )
            )
            global_index += 1

    return chunks
