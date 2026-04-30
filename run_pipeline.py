from __future__ import annotations

import json
from pathlib import Path

from project.config import DEFAULT_SOURCES
from project.scoring.trust_score import compute_trust_score
from project.scraper.blog_scraper import scrape_blog
from project.scraper.pubmed_scraper import scrape_pubmed
from project.scraper.youtube_scraper import scrape_youtube
from project.utils.chunking import chunk_text
from project.utils.tagging import auto_topic_tags, join_text_for_tagging


ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "scraped_data"


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def run() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    blogs = []
    for url in DEFAULT_SOURCES.blog_urls:
        try:
            src, full_text = scrape_blog(url)
            src.content_chunks = chunk_text(full_text)
            tag_text = join_text_for_tagging([src.title or "", src.description or ""] + src.content_chunks)
            src.topic_tags = auto_topic_tags(tag_text, language=src.language)
            ts = compute_trust_score(
                source_url=src.source_url,
                source_type=src.source_type,
                author=src.author,
                published_date=src.published_date,
                full_text=tag_text,
            )
            src.trust_score = ts.score
            src.trust_breakdown = ts.breakdown
            blogs.append(src.to_required_json())
        except Exception:
            # Keep pipeline running even if a source is temporarily unreachable.
            blogs.append(
                {
                    "source_url": url,
                    "source_type": "blog",
                    "author": "",
                    "published_date": "",
                    "language": "",
                    "region": "",
                    "topic_tags": [],
                    "trust_score": "",
                    "content_chunks": [],
                }
            )

    youtube = []
    for url in DEFAULT_SOURCES.youtube_urls:
        try:
            src, full_text = scrape_youtube(url)
            src.content_chunks = chunk_text(full_text)
            tag_text = join_text_for_tagging([src.title or "", src.description or ""] + src.content_chunks)
            src.topic_tags = auto_topic_tags(tag_text, language=src.language)
            ts = compute_trust_score(
                source_url=src.source_url,
                source_type=src.source_type,
                author=src.author,
                published_date=src.published_date,
                full_text=tag_text,
            )
            src.trust_score = ts.score
            src.trust_breakdown = ts.breakdown
            youtube.append(src.to_required_json())
        except Exception:
            youtube.append(
                {
                    "source_url": url,
                    "source_type": "youtube",
                    "author": "",
                    "published_date": "",
                    "language": "",
                    "region": "",
                    "topic_tags": [],
                    "trust_score": "",
                    "content_chunks": [],
                }
            )

    pubmed = []
    for url in DEFAULT_SOURCES.pubmed_urls:
        try:
            src, full_text = scrape_pubmed(url)
            src.content_chunks = chunk_text(full_text)
            tag_text = join_text_for_tagging([src.title or "", src.description or ""] + src.content_chunks)
            src.topic_tags = auto_topic_tags(tag_text, language=src.language)
            ts = compute_trust_score(
                source_url=src.source_url,
                source_type=src.source_type,
                author=src.author,
                published_date=src.published_date,
                full_text=tag_text,
            )
            src.trust_score = ts.score
            src.trust_breakdown = ts.breakdown
            pubmed.append(src.to_required_json())
        except Exception:
            pubmed.append(
                {
                    "source_url": url,
                    "source_type": "pubmed",
                    "author": "",
                    "published_date": "",
                    "language": "",
                    "region": "global",
                    "topic_tags": [],
                    "trust_score": "",
                    "content_chunks": [],
                }
            )

    _write_json(OUT_DIR / "blogs.json", blogs)
    _write_json(OUT_DIR / "youtube.json", youtube)
    _write_json(OUT_DIR / "pubmed.json", pubmed)

    combined = blogs + youtube + pubmed
    _write_json(OUT_DIR / "scraped_data.json", combined)


if __name__ == "__main__":
    run()