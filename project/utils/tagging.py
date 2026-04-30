from __future__ import annotations

from collections.abc import Iterable

import yake


def auto_topic_tags(
    text: str,
    *,
    language: str | None = None,
    max_tags: int = 8,
) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []

    # YAKE expects ISO language codes; langdetect returns 'en', 'fr', etc.
    lang = (language or "en").lower()
    if len(lang) != 2:
        lang = "en"

    extractor = yake.KeywordExtractor(lan=lang, n=3, top=max_tags, dedupLim=0.9)
    keywords = extractor.extract_keywords(text)
    # YAKE returns [(kw, score)] with lower score meaning better keyword.
    tags: list[str] = []
    for kw, _score in keywords:
        cleaned = " ".join(kw.split()).strip()
        if cleaned and cleaned.lower() not in {t.lower() for t in tags}:
            tags.append(cleaned)
        if len(tags) >= max_tags:
            break
    return tags


def join_text_for_tagging(parts: Iterable[str], *, max_chars: int = 6000) -> str:
    buf: list[str] = []
    total = 0
    for p in parts:
        p = (p or "").strip()
        if not p:
            continue
        if total + len(p) > max_chars:
            remaining = max_chars - total
            if remaining > 200:
                buf.append(p[:remaining])
            break
        buf.append(p)
        total += len(p) + 1
    return "\n\n".join(buf).strip()

