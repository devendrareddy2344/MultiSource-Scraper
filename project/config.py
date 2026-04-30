from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceConfig:
    blog_urls: list[str]
    youtube_urls: list[str]
    pubmed_urls: list[str]


DEFAULT_SOURCES = SourceConfig(
    blog_urls=[
        # Public-health / medical org posts tend to be stable and accessible.
        "https://www.who.int/news-room/fact-sheets/detail/antimicrobial-resistance",
        "https://www.cdc.gov/antibiotic-use/about/index.html",
        "https://www.nhs.uk/conditions/diabetes/",
    ],
    youtube_urls=[
        # Choose reputable channels; transcripts may or may not exist (handled gracefully).
        "https://www.youtube.com/watch?v=Txqe_CAD43c",  # Mayo Clinic Explains Diabetes
        "https://www.youtube.com/watch?v=LHOlPmSJn_8",  # WHO: What is antimicrobial resistance (AMR)?
    ],
    pubmed_urls=[
        # A stable PubMed landing page URL; content is fetched via NCBI E-utilities.
        "https://pubmed.ncbi.nlm.nih.gov/35356580/",
    ],
)

