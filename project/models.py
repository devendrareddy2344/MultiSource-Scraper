from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field


SourceType = Literal["blog", "youtube", "pubmed"]


class ScrapedSource(BaseModel):
    source_url: str
    source_type: SourceType
    author: str | None = None
    published_date: date | None = None
    language: str | None = None
    region: str | None = None
    topic_tags: list[str] = Field(default_factory=list)
    trust_score: float | None = None
    trust_breakdown: dict[str, float] = Field(default_factory=dict)
    content_chunks: list[str] = Field(default_factory=list)

    # Helpful extra fields (kept out of the required schema unless you choose to persist them)
    title: str | None = None
    description: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)

    def to_required_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "source_url": self.source_url,
            "source_type": self.source_type,
            "author": self.author or "",
            "published_date": self.published_date.isoformat() if self.published_date else "",
            "language": self.language or "",
            "region": self.region or "",
            "topic_tags": self.topic_tags,
            "trust_score": self.trust_score if self.trust_score is not None else "",
            "content_chunks": self.content_chunks,
        }
        if self.trust_breakdown:
            out["trust_breakdown"] = self.trust_breakdown
        return out