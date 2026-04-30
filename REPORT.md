## Short Report: Scraping Strategy + Trust Scoring

### Scraping strategy

- **Overall design**
  - One scraper per source type: `blog`, `youtube`, `pubmed`.
  - Shared utilities for HTTP retrying, language/region inference, topic tagging, and chunking.
  - A single pipeline entrypoint (`run_pipeline.py`) orchestrates scraping, enrichment, scoring, and persistence.

- **Blogs**
  - Fetch HTML with retry + browser-like headers.
  - Metadata:
    - Author: common meta tags (`author`, `article:author`, `parsely-author`)
    - Published date: `article:published_time`, `pubdate`, `dc.date`, etc.
    - Title/description: `og:title`, `og:description`, `<title>`
  - Main text extraction:
    - Primary: `trafilatura.extract()` (good boilerplate removal)
    - Fallback: `readability-lxml` then re-extract

- **YouTube**
  - Metadata extraction using `yt-dlp` (no API key, works for most public videos).
  - Transcript using `youtube-transcript-api`:
    - Prefer English if available, otherwise best-effort fallback.
    - If transcript is disabled/unavailable, the pipeline still completes using title + description only.

- **PubMed**
  - Uses NCBI E-utilities `efetch` XML (stable and “API-like”, avoids fragile HTML scraping).
  - Extracts article title, authors, journal, abstract, and publication year/date.

### Topic tagging method

- Uses **YAKE** keyword extraction over a compact “tagging text”:
  - `title` + `description` + early `content_chunks` (trimmed to a max character budget)
- Output is a list of short keyphrases (e.g., `["antimicrobial resistance", "public health", ...]`).

### Trust score algorithm (0–1)

The trust score is a weighted function of:

\[
TrustScore = 0.26\cdot AuthorCred + 0.16\cdot CitationScore + 0.26\cdot DomainAuth + 0.20\cdot Recency + 0.12\cdot Disclaimer
\]

Where:
- **AuthorCred**: heuristic credibility from author/org name.
  - Higher for known orgs (WHO/CDC/NIH/NHS), moderate for credential-like patterns (MD/PhD), conservative default if missing.
- **CitationScore**: saturating function of citation_count:
  - \(CitationScore = 1 - e^{-citation\_count/12}\)
  - If explicit citation_count is unknown, estimate from URL mentions.
- **DomainAuth**: allowlist for reputable medical/public-health domains + heuristic fallback by TLD.
- **Recency**: logistic-like decay based on age:
  - Missing date defaults to a conservative mid score.
  - Additional penalty if content is older than ~7 years (medical info staleness risk).
- **Disclaimer**: checks for medical-disclaimer phrases:
  - Presence increases the feature value; absence reduces it.

The implementation returns both the **final score** and **feature values** (for auditability and debugging).

### Edge cases handled

- **Missing metadata**
  - Missing author/date: pipeline still produces valid JSON; trust score is penalized conservatively.
- **Multiple authors (PubMed)**
  - Authors are joined; the author credibility defaults higher for `pubmed` even when individual credibility is unknown.
- **Non-English content**
  - Language is detected (best-effort) from extracted text.
  - Topic tagging uses detected language when possible (YAKE language code).
- **Long articles/transcripts**
  - Chunking is paragraph-first with sentence splitting for huge blocks.
  - Chunks are size-controlled for downstream processing.
- **Transcript unavailable**
  - YouTube pipeline falls back to title + description only (still chunked/tagged/scored).

### Abuse prevention logic

This implementation is rule-based but includes hardening steps that map to common abuse patterns:

- **Fake authors**
  - Missing author + low domain authority gets an explicit penalty.
  - “Author credibility” is not maximized by arbitrary strings; only credential patterns and reputable org terms increase it.
- **SEO spam / low-quality blogs**
  - Domain authority heuristic penalizes unknown domains; `.gov`/high-authority allowlist boosts reputable domains.
- **Misleading medical content**
  - Disclaimer presence is a direct factor; missing disclaimer reduces trust.
  - Age-based penalty discourages outdated medical guidance.
- **Gaming citation counts**
  - Citation score saturates (diminishing returns), so adding many links has limited effect.
  - Citation count is estimated conservatively when not explicitly available.

