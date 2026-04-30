from __future__ import annotations

from datetime import date
import json
import re

from bs4 import BeautifulSoup
from dateutil import parser as dateparser
from readability import Document
import trafilatura

from project.models import ScrapedSource
from project.utils.http import fetch_text
from project.utils.lang_region import detect_html_lang, detect_language, infer_region_from_url
from urllib.parse import urlparse


def _first_meta_content(soup: BeautifulSoup, names: list[tuple[str, str]]) -> str | None:
    for attr, val in names:
        el = soup.find("meta", attrs={attr: val})
        if el and el.get("content"):
            return str(el.get("content")).strip()
    return None


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        dt = dateparser.parse(s)
        if not dt:
            return None
        return dt.date()
    except Exception:
        return None


def _parse_date_from_jsonld(soup: BeautifulSoup) -> date | None:
    """
    Try to extract datePublished/dateModified from JSON-LD blocks.
    """
    scripts = soup.find_all("script", attrs={"type": "application/ld+json"})
    for sc in scripts:
        raw = (sc.string or sc.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue

        # JSON-LD can be a dict, list of dicts, or nested in @graph.
        nodes: list[dict] = []
        if isinstance(data, dict):
            if isinstance(data.get("@graph"), list):
                nodes.extend([x for x in data["@graph"] if isinstance(x, dict)])
            nodes.append(data)
        elif isinstance(data, list):
            nodes.extend([x for x in data if isinstance(x, dict)])

        for node in nodes:
            for key in ("datePublished", "dateModified", "uploadDate"):
                d = _parse_date(node.get(key) if isinstance(node, dict) else None)
                if d:
                    return d
    return None


_CDC_LAST_REVIEWED_RE = re.compile(r"(?:last\s+reviewed|page\s+last\s+reviewed)\s*:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})", re.I)
_CDC_LAST_UPDATED_RE = re.compile(r"(?:last\s+updated|page\s+last\s+updated)\s*:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})", re.I)
_META_UPDATED_TIME_RE = re.compile(r'property=["\']og:updated_time["\']\s+content=["\']([^"\']+)["\']', re.I)
_META_ARTICLE_MODIFIED_RE = re.compile(r'property=["\']article:modified_time["\']\s+content=["\']([^"\']+)["\']', re.I)


def _parse_date_from_visible_text(url: str, soup: BeautifulSoup) -> date | None:
    """
    Site-specific fallbacks for pages that don't provide standard meta dates.
    """
    host = (urlparse(url).netloc or "").lower()
    text = soup.get_text(" ", strip=True)

    if host.endswith(".cdc.gov") or host == "cdc.gov":
        m = _CDC_LAST_REVIEWED_RE.search(text) or _CDC_LAST_UPDATED_RE.search(text)
        if m:
            return _parse_date(m.group(1))
    return None


def scrape_blog(url: str) -> tuple[ScrapedSource, str]:
    fr = fetch_text(url)
    html = fr.text
    soup = BeautifulSoup(html, "lxml")

    title = _first_meta_content(soup, [("property", "og:title"), ("name", "title")]) or (
        soup.title.text.strip() if soup.title and soup.title.text else None
    )
    author = _first_meta_content(
        soup,
        [
            ("name", "author"),
            ("property", "article:author"),
            ("name", "parsely-author"),
        ],
    )
    if author and author.strip().lower().startswith(("http://", "https://")):
        author = None
    published = _parse_date(
        _first_meta_content(
            soup,
            [
                ("property", "article:published_time"),
                ("name", "pubdate"),
                ("name", "publish-date"),
                ("name", "date"),
                ("name", "dc.date"),
                ("name", "DC.date.issued"),
                ("itemprop", "datePublished"),
            ],
        )
    )
    if not published:
        published = _parse_date_from_jsonld(soup)
    if not published:
        # Many sites expose only modified/updated time
        updated = _first_meta_content(soup, [("property", "og:updated_time"), ("property", "article:modified_time")])
        published = _parse_date(updated)
    if not published:
        published = _parse_date_from_visible_text(url, soup)

    description = _first_meta_content(
        soup,
        [("name", "description"), ("property", "og:description")],
    )

    # Content extraction: trafilatura first, then readability fallback.
    extracted = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=False,
        include_links=False,
        favor_recall=True,
    )
    if not extracted:
        extracted = Document(html).summary(html_partial=False)
        extracted = trafilatura.extract(extracted) or ""

    html_lang = detect_html_lang(html)
    language = detect_language(extracted, fallback=html_lang)
    region = infer_region_from_url(url)
    if not author:
        host = (urlparse(url).netloc or "").lower()
        if host.endswith("who.int"):
            author = "World Health Organization"
        elif host.endswith("nhs.uk"):
            author = "NHS"
        elif host.endswith(".cdc.gov") or host == "cdc.gov":
            author = "CDC"

    src = ScrapedSource(
        source_url=url,
        source_type="blog",
        author=author,
        published_date=published,
        language=language,
        region=region,
        title=title,
        description=description,
        raw_metadata={
            "content_type": fr.content_type,
        },
        content_chunks=[],  # filled later
    )
    return src, extracted

