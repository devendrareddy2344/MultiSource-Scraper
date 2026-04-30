from __future__ import annotations

import re


_WHITESPACE_RE = re.compile(r"\s+")


def normalize_whitespace(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def chunk_text(
    text: str,
    *,
    max_chars: int = 900,
    min_chars: int = 120,
) -> list[str]:
    """
    Paragraph-first chunking with soft size constraints.

    - Keeps paragraphs intact where possible.
    - Merges small paragraphs; splits very large ones on sentence boundaries.
    """
    text = (text or "").strip()
    if not text:
        return []

    paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    chunks: list[str] = []
    buf: list[str] = []

    def flush():
        if not buf:
            return
        combined = normalize_whitespace("\n\n".join(buf))
        if combined:
            chunks.append(combined)
        buf.clear()

    for p in paras:
        p = normalize_whitespace(p)
        if len(p) > max_chars * 1.6:
            # Split huge paragraphs on sentences.
            flush()
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", p) if s.strip()]
            cur = ""
            for s in sentences:
                candidate = (cur + " " + s).strip() if cur else s
                if len(candidate) <= max_chars:
                    cur = candidate
                else:
                    if cur:
                        chunks.append(cur)
                    cur = s
            if cur:
                chunks.append(cur)
            continue

        candidate = ("\n\n".join(buf + [p])).strip() if buf else p
        if len(candidate) <= max_chars:
            buf.append(p)
            continue

        flush()
        buf.append(p)

        if len(p) >= min_chars:
            flush()

    flush()

    # Final cleanup: avoid tiny trailing chunks by merging.
    merged: list[str] = []
    for c in chunks:
        if merged and len(c) < min_chars:
            merged[-1] = normalize_whitespace(merged[-1] + " " + c)
        else:
            merged.append(c)
    return merged

