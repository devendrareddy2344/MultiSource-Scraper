from __future__ import annotations

import re
from urllib.parse import urlparse

import tldextract
from langdetect import DetectorFactory, detect_langs

DetectorFactory.seed = 42  # deterministic results


_HTML_LANG_RE = re.compile(r'lang=["\']([a-zA-Z-]{2,12})["\']')


def detect_language(text: str, *, fallback: str | None = None) -> str | None:
    text = (text or "").strip()
    if len(text) < 50:
        return fallback
    try:
        langs = detect_langs(text[:5000])
        if not langs:
            return fallback
        # take best candidate if it is reasonably confident
        best = langs[0]
        return best.lang
    except Exception:
        return fallback


def detect_html_lang(html: str) -> str | None:
    if not html:
        return None
    m = _HTML_LANG_RE.search(html[:20000])
    if not m:
        return None
    return m.group(1).split("-")[0].lower()


def infer_region_from_url(url: str) -> str | None:
    """
    Very lightweight heuristic:
    - ccTLD maps to ISO alpha-2 country code.
    - some well-known org domains map to a region label.
    """
    try:
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        ext = tldextract.extract(host)
        suffix = (ext.suffix or "").lower()

        if suffix in {"int"}:
            return "global"
        if suffix in {"gov", "edu", "org", "com", "net"}:
            # Not region-specific.
            pass
        else:
            # ccTLD like .uk, .in, .au
            last = suffix.split(".")[-1]
            if len(last) == 2:
                return last.upper()

        if host.endswith("who.int"):
            return "global"
        if host.endswith(".cdc.gov"):
            return "US"
        if host.endswith("nhs.uk"):
            return "UK"
        if "youtube.com" in host or "youtu.be" in host:
            return None
        return None
    except Exception:
        return None

