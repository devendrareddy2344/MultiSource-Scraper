from __future__ import annotations

from datetime import date
import json
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from project.models import ScrapedSource
from project.utils.http import fetch_text
from project.utils.lang_region import detect_language


_PMID_RE = re.compile(r"/(\d{6,10})/?$")


def _pmid_from_url(url: str) -> str | None:
    p = urlparse(url)
    if "pubmed.ncbi.nlm.nih.gov" not in p.netloc.lower():
        return None
    m = _PMID_RE.search(p.path)
    return m.group(1) if m else None


def _safe_text(el) -> str | None:
    if not el:
        return None
    t = el.get_text(" ", strip=True)
    return t or None


def _scrape_pubmed_html(url: str, pmid: str) -> tuple[ScrapedSource, str]:
    """
    Fallback when NCBI E-utilities is blocked/unresolvable.
    Parses the PubMed HTML landing page.
    """
    fr = fetch_text(url)
    soup = BeautifulSoup(fr.text, "lxml")

    title = _safe_text(soup.find("h1", class_="heading-title"))
    # PubMed often includes JSON-LD with richer metadata.
    authors: list[str] = []
    pub_date: date | None = None
    abstract: str | None = None
    journal: str | None = None

    for sc in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = (sc.string or sc.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue

        if isinstance(data, dict):
            # author can be list of dicts
            a = data.get("author")
            if isinstance(a, list):
                for item in a:
                    if isinstance(item, dict) and item.get("name"):
                        authors.append(str(item["name"]))
            elif isinstance(a, dict) and a.get("name"):
                authors.append(str(a["name"]))

            d = data.get("datePublished") or data.get("dateModified")
            if d and not pub_date:
                try:
                    pub_date = date.fromisoformat(str(d)[:10])
                except Exception:
                    pub_date = None

            journal = journal or data.get("isPartOf", {}).get("name") if isinstance(data.get("isPartOf"), dict) else journal

    # Abstract block
    abs_el = soup.find("div", class_="abstract-content")
    if abs_el:
        abstract = abs_el.get_text(" ", strip=True) or None

    # Authors fallback from visible list
    if not authors:
        for a in soup.select(".authors-list .full-name"):
            t = a.get_text(" ", strip=True)
            if t:
                authors.append(t)

    # Pub date fallback from citation line
    if not pub_date:
        cit = soup.find("span", class_="cit")
        if cit:
            txt = cit.get_text(" ", strip=True)
            # Often like "2022 Mar 26;..."
            m = re.search(r"(\d{4})\s+([A-Za-z]{3})\s+(\d{1,2})", txt)
            if m:
                try:
                    pub_date = date(int(m.group(1)), _month_num(m.group(2)), int(m.group(3)))
                except Exception:
                    pub_date = None
            if not pub_date:
                y = re.search(r"\b(19\d{2}|20\d{2})\b", txt)
                if y:
                    try:
                        pub_date = date(int(y.group(1)), 1, 1)
                    except Exception:
                        pub_date = None

    combined_text = "\n\n".join([x for x in [title, abstract, "Authors: " + ", ".join(authors) if authors else None] if x]).strip()
    language = detect_language(combined_text, fallback="en")

    src = ScrapedSource(
        source_url=url,
        source_type="pubmed",
        author=", ".join(authors) if authors else None,
        published_date=pub_date,
        language=language,
        region="global",
        title=title,
        description=abstract,
        raw_metadata={
            "pmid": pmid,
            "html_fallback": True,
            "content_type": fr.content_type,
        },
        content_chunks=[],
    )
    return src, combined_text


def _month_num(mon: str) -> int:
    m = mon.strip().lower()[:3]
    months = {
        "jan": 1,
        "feb": 2,
        "mar": 3,
        "apr": 4,
        "may": 5,
        "jun": 6,
        "jul": 7,
        "aug": 8,
        "sep": 9,
        "oct": 10,
        "nov": 11,
        "dec": 12,
    }
    return months.get(m, 1)


def scrape_pubmed(url: str) -> tuple[ScrapedSource, str]:
    pmid = _pmid_from_url(url)
    if not pmid:
        raise ValueError(f"Could not parse PMID from url={url}")

    api = (
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
        f"?db=pubmed&id={pmid}&retmode=xml"
    )
    try:
        fr = fetch_text(api)
        soup = BeautifulSoup(fr.text, "lxml-xml")
    except Exception:
        return _scrape_pubmed_html(url, pmid)

    article_title = _safe_text(soup.find("ArticleTitle"))
    abstract_texts = [a.get_text(" ", strip=True) for a in soup.find_all("AbstractText")]
    abstract = "\n".join([t for t in abstract_texts if t]).strip() or None

    journal = _safe_text(soup.find("Journal").find("Title") if soup.find("Journal") else None)

    author_elems = soup.find_all("Author")
    authors: list[str] = []
    for a in author_elems:
        last = _safe_text(a.find("LastName"))
        fore = _safe_text(a.find("ForeName"))
        collab = _safe_text(a.find("CollectiveName"))
        if collab:
            authors.append(collab)
        elif last and fore:
            authors.append(f"{fore} {last}")
        elif last:
            authors.append(last)
    authors = [x for x in authors if x]

    # Publication date (best-effort): ArticleDate > PubDate > Year
    pub_date = None
    article_date = soup.find("ArticleDate")
    if article_date:
        y = _safe_text(article_date.find("Year"))
        m = _safe_text(article_date.find("Month"))
        d = _safe_text(article_date.find("Day"))
        if y and m and d:
            try:
                pub_date = date(int(y), int(m), int(d))
            except Exception:
                pub_date = None
    if not pub_date:
        pub = soup.find("PubDate")
        y = _safe_text(pub.find("Year") if pub else None)
        if y:
            try:
                pub_date = date(int(y), 1, 1)
            except Exception:
                pub_date = None

    combined_text = "\n\n".join([x for x in [article_title, abstract, "Authors: " + ", ".join(authors)] if x]).strip()
    language = detect_language(combined_text, fallback="en")

    src = ScrapedSource(
        source_url=url,
        source_type="pubmed",
        author=", ".join(authors) if authors else None,
        published_date=pub_date,
        language=language,
        region="global",
        title=article_title,
        description=abstract,
        raw_metadata={
            "pmid": pmid,
            "journal": journal,
            "efetch_url": api,
        },
        content_chunks=[],  # filled later
    )
    return src, combined_text

