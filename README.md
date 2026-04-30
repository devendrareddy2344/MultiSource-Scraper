# Data Scraping & Trust Scoring Pipeline

A production-style, modular Python pipeline that collects health and medical content from multiple source types, enriches each record with structured metadata, chunks the text, generates automatic topic tags, and assigns a transparent trust score in [0, 1].

---

## Project Structure

```
.
├── run_pipeline.py            # Entry point — orchestrates all scraping, enrichment, and output
├── requirements.txt
├── project/
│   ├── config.py              # Source URL configuration
│   ├── models.py              # Pydantic data model + JSON serializer
│   ├── scraper/
│   │   ├── blog_scraper.py    # Blog / health-org article scraper
│   │   ├── youtube_scraper.py # YouTube metadata + transcript scraper
│   │   └── pubmed_scraper.py  # PubMed article scraper (NCBI E-utilities + HTML fallback)
│   ├── scoring/
│   │   └── trust_score.py     # Rule-based trust score engine
│   └── utils/
│       ├── http.py            # Retry-capable HTTP fetch
│       ├── chunking.py        # Paragraph-first text chunker
│       ├── tagging.py         # YAKE keyword extraction
│       └── lang_region.py     # Language detection + region inference
└── scraped_data/              # Generated output (created on first run)
    ├── blogs.json
    ├── youtube.json
    ├── pubmed.json
    └── scraped_data.json      # Combined output of all sources
```

---

## Tools and Libraries

| Library | Version | Purpose |
|---|---|---|
| `requests` | ≥ 2.32 | HTTP fetching with retry/backoff |
| `beautifulsoup4` | ≥ 4.12 | HTML parsing for blog and PubMed pages |
| `lxml` | ≥ 5.2 | Fast HTML/XML parser backend |
| `trafilatura` | ≥ 1.9 | Primary boilerplate-removing article text extractor |
| `readability-lxml` | ≥ 0.8 | Fallback content extractor when trafilatura returns nothing |
| `yt-dlp` | ≥ 2025.1 | YouTube metadata extraction (no API key required) |
| `youtube-transcript-api` | ≥ 0.6 | YouTube caption/transcript fetching |
| `langdetect` | ≥ 1.0.9 | Statistical language detection |
| `tldextract` | ≥ 5.1 | Robust TLD/subdomain parsing for region inference |
| `python-dateutil` | ≥ 2.9 | Flexible date string parsing |
| `yake` | ≥ 0.4.8 | Unsupervised multilingual keyword/topic extraction |
| `pydantic` | ≥ 2.8 | Data validation and typed schema model |

---

## Scraping Approach

### Blogs
- Fetches HTML using `requests` with a browser-like User-Agent and exponential backoff retry (3 attempts).
- **Metadata extraction** from `<meta>` tags: title (`og:title`), author (`article:author`, `parsely-author`), published date (`article:published_time`, `dc.date`, `pubdate`, etc.).
- **Date fallback chain**: OpenGraph meta → JSON-LD `datePublished`/`dateModified` → `og:updated_time` → visible text regex (site-specific, e.g., CDC "Last Reviewed: ...").
- **Author fallback**: if no meta author is found, the domain is matched against known organizations (WHO, NHS, CDC) and the org name is substituted.
- **Content extraction**: `trafilatura` (primary, removes navigation/boilerplate); `readability-lxml` + re-extract as fallback.

### YouTube
- **Metadata**: `yt-dlp -J` runs in a subprocess (35 s hard timeout) — extracts channel, title, description, upload date, view count, like count.
- **HTML fallback**: if `yt-dlp` is blocked or times out, the watch page HTML is fetched and `ytInitialPlayerResponse` is parsed with a custom brace-counting JSON extractor.
- **Transcripts**: `youtube-transcript-api` runs in a **separate subprocess** (25 s hard timeout) to prevent network hangs from blocking the main process. Language preference order: English → first manually-created transcript → first auto-generated transcript. The transcript's own language code is captured and used directly, bypassing `langdetect`.
- Region is inferred from the channel name for known organizations (WHO → `global`, Mayo Clinic / CDC → `US`).

### PubMed
- Extracts the PMID from the URL and calls the **NCBI E-utilities `efetch` API** (`retmode=xml`) — structured, stable, no scraping fragility.
- Parses `ArticleTitle`, `AbstractText`, `Author` list, `ArticleDate`/`PubDate` from the returned XML.
- Falls back to scraping the HTML landing page (JSON-LD + `.abstract-content` div + citation span regex) if the API is unreachable.

---

## Topic Tagging

- Uses **YAKE** (Yet Another Keyword Extractor), an unsupervised, language-agnostic algorithm based on statistical co-occurrence and positional features.
- Input is a compact "tagging text" built from: `title` + `description` + early content chunks (character budget capped at 6,000 chars).
- YAKE is run with n-gram size 3 (up to 3-word phrases), deduplication threshold 0.9, extracting up to 8 tags.
- The detected language code is passed to YAKE so its internal stop-word lists match the content.

---

## Trust Score Design

The trust score is a weighted sum of five independent signals, all clamped to [0, 1]:

```
TrustScore = 0.26 × AuthorCredibility
           + 0.26 × DomainAuthority
           + 0.20 × Recency
           + 0.16 × CitationScore
           + 0.12 × DisclaimerPresence
```

| Signal | How it is computed |
|---|---|
| **AuthorCredibility** | Heuristic on author string: known org (WHO/CDC/NIH/NHS) → 0.90; credential pattern (MD/PhD/Dr.) → 0.75; PubMed default → 0.70; unknown → 0.50; missing → 0.35 |
| **DomainAuthority** | Hardcoded allowlist for reputable medical domains (e.g., `ncbi.nlm.nih.gov` → 0.98, `who.int` → 0.95, `nhs.uk` → 0.92); heuristic by TLD otherwise (`.gov`/`.edu` → 0.85, `.org` → 0.65) |
| **Recency** | Logistic decay: ≤30 days → ~0.95, 1 year → ~0.70, 3 years → ~0.45, 8 years → ~0.15; missing date → conservative 0.40 |
| **CitationScore** | Saturating function `1 − e^(−n/12)` where `n` = URL count in text; saturates to avoid reward for link spam |
| **DisclaimerPresence** | Binary-like: presence of medical disclaimer phrases (e.g., "not medical advice", "consult your doctor") → 1.0; absent → 0.20 |

**Penalty rules applied after scoring:**
- Missing author on a low-authority domain (< 0.55) → ×0.82
- Content older than ~7 years → ×0.75 (medical guidance becomes stale)

The result and per-signal breakdown are stored in `trust_score` and `trust_breakdown` in the output JSON.

---

## Output Schema

Each scraped record in the JSON output contains:

```json
{
  "source_url": "https://...",
  "source_type": "blog | youtube | pubmed",
  "author": "...",
  "published_date": "YYYY-MM-DD",
  "language": "en",
  "region": "US | UK | global | ...",
  "topic_tags": ["keyword 1", "keyword 2"],
  "trust_score": 0.87,
  "trust_breakdown": {
    "author": 0.90,
    "domain": 0.95,
    "recency": 0.70,
    "citations": 0.22,
    "disclaimer": 0.20
  },
  "content_chunks": ["chunk 1 text", "chunk 2 text"]
}
```

---

## Limitations

- **Domain authority is heuristic** — no external paid DA APIs are used; scores for unknown domains are rough approximations based on TLD type.
- **YouTube transcripts not guaranteed** — some videos have transcripts disabled, restricted by region, or only available in non-English languages. The pipeline handles all these gracefully but the content will be limited to title + description.
- **Region detection is shallow** — relies on ccTLD and a small set of known domain-to-region mappings. Videos and blog posts without domain clues may have an empty region.
- **Citation count estimation** — when explicit citations are not available, the count is estimated by counting URL mentions in the extracted text (within a 6,000-char window), which may undercount.
- **`langdetect` non-determinism** — mitigated by seeding `DetectorFactory.seed = 42`, but very short or mixed-language texts may still be misidentified.
- **NCBI E-utilities rate limit** — the pipeline does not implement API-key authentication; for large-scale runs, NCBI enforces 3 requests/second without a key.

---

## How to Run

### 1. Prerequisites

- Python 3.11 or 3.12
- `yt-dlp` must be accessible on `PATH` (installed via pip into the venv)

### 2. Setup

```powershell
# Navigate to the project folder
cd "Data Scraping Assignment"

# Create a fresh virtual environment
python -m venv .venv

# Activate it (PowerShell)
.\.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Run

```powershell
python run_pipeline.py
```

### 4. Outputs

After the pipeline completes, the following files are written to `scraped_data/`:

| File | Contents |
|---|---|
| `blogs.json` | 3 blog records (WHO, CDC, NHS) |
| `youtube.json` | 2 YouTube records |
| `pubmed.json` | 1 PubMed record |
| `scraped_data.json` | All 6 records combined |

### 5. Customizing Sources

Edit `project/config.py` — add or replace URLs in `blog_urls`, `youtube_urls`, or `pubmed_urls` inside `DEFAULT_SOURCES`.

---

## Sample Trust Score Results

| Source | Author | Domain Score | Recency | Trust Score |
|---|---|---|---|---|
| WHO AMR Fact Sheet | World Health Organization | 0.95 | 0.40 (no date) | **0.585** |
| CDC Antibiotic Use | CDC | 0.95 | 0.58 | **0.621** |
| NHS Diabetes | NHS | 0.92 | 0.55 | **0.607** |
| YouTube — WHO AMR | World Health Organization (WHO) | 0.55* | 0.01 (2016) | **0.302** |
| PubMed — Gelada Study | Sloan et al. | 0.95 | 0.17 | **0.487** |

*YouTube domain is `youtube.com`, not `who.int`, hence lower domain authority.
