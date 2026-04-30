## Data Scraping & Trust Scoring (Python)

Production-style, modular multi-source scraping pipeline that collects:
- **3 blog posts**
- **2 YouTube videos**
- **1 PubMed article**

…and stores structured JSON with **metadata extraction**, **content chunking**, **automatic topic tags**, and a **rule-based trust score** in \([0, 1]\).

### Project structure

- `project/`
  - `scraper/`: `blog_scraper.py`, `youtube_scraper.py`, `pubmed_scraper.py`
  - `utils/`: `http.py`, `chunking.py`, `tagging.py`, `lang_region.py`
  - `scoring/`: `trust_score.py`
  - `models.py`: schema model + required JSON serialization
  - `config.py`: default URLs (edit these if you want different sources)
- `run_pipeline.py`: runs end-to-end and writes outputs
- `scraped_data/`: generated outputs (created after running)

### Install

Create and activate a virtual environment, then:

```bash
pip install -r requirements.txt
```

### Run

```bash
python run_pipeline.py
```

Outputs:
- `scraped_data/blogs.json`
- `scraped_data/youtube.json`
- `scraped_data/pubmed.json`
- `scraped_data/scraped_data.json` (combined all sources)

### Scraping approach (high level)

- **Blogs**: `requests` fetch + `trafilatura` primary extraction (fallback: `readability-lxml`) + metadata from `<meta>` tags.
- **YouTube**: metadata via `yt-dlp` (no API key) + transcript via `youtube-transcript-api` (gracefully handles missing transcripts).
- **PubMed**: NCBI E-utilities `efetch` XML (stable, no HTML scraping) + parsed metadata/abstract.

### Topic tagging

- Uses **YAKE** keyword extraction on a trimmed “tagging text” built from title/description + top content chunks.

### Trust score

Implemented in `project/scoring/trust_score.py`:

Trust Score = f(
author_credibility,
citation_count,
domain_authority,
recency,
medical_disclaimer_presence
)

Notes:
- Uses transparent feature values and applies a few **anti-abuse penalties** (e.g., missing author on low-authority domain).
- If explicit citations are not available, citation count is conservatively estimated from URL mentions in text.

### Limitations

- “Domain authority” is heuristic (no external paid DA APIs).
- YouTube transcripts are not guaranteed for every video/language.
- Region detection is heuristic (primarily via well-known domains / ccTLD).

