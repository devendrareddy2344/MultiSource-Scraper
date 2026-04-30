# Short Report: Scraping Strategy, Topic Tagging, Trust Scoring & Edge Case Handling

---

## 1. Scraping Strategy

### Overall Architecture

The pipeline is modular: one dedicated scraper per source type (`blog`, `youtube`, `pubmed`), a shared HTTP utility, and a single orchestrator (`run_pipeline.py`) that iterates sources, applies enrichment, and writes JSON. Each source is wrapped in an independent `try/except` block so a single failure does not halt the run — a stub record with empty fields is emitted instead.

### Blog Scraping

Blog pages from the WHO, CDC, and NHS are fetched using `requests` with a browser-like Chrome User-Agent and an exponential-backoff retry (3 attempts, 0.7 s base delay). Metadata is extracted from `<meta>` tags using a priority fallback chain:

- **Author**: `article:author` → `parsely-author` → domain-based fallback (e.g., any page on `who.int` is attributed to "World Health Organization").
- **Published date**: `article:published_time` → `dc.date` → JSON-LD `datePublished` → `og:updated_time` → site-specific visible text regex (e.g., CDC "Last Reviewed: Month DD, YYYY" pattern).
- **Content**: `trafilatura` (primary; removes navigation, boilerplate, ads) → `readability-lxml` re-processed through `trafilatura` again as fallback.

This layered approach is necessary because public health pages from different organizations use heterogeneous HTML structures, inconsistent `<meta>` schemes, and varying degrees of JavaScript rendering.

### YouTube Scraping

YouTube scraping uses two independent subsystems:

**Metadata** is fetched via `yt-dlp -J` in a subprocess with a 35-second hard timeout. If `yt-dlp` is blocked (firewall, rate limit, or geo-restriction), a second attempt parses the YouTube watch page HTML directly: the `ytInitialPlayerResponse` JSON blob embedded in the page script is located using a custom brace-counting extractor (handling nested JSON without a full parse). Channel, title, description, upload date, view count, and like count are recovered this way.

**Transcripts** are fetched via `youtube-transcript-api` in a *separate* subprocess (25-second timeout). Running this in isolation prevents network stalls from hanging the main pipeline process. The preference order is: English manual → any manually-created → any auto-generated transcript. The transcript's own language code (returned by the API) is used directly as the source language, bypassing statistical language detection entirely for YouTube sources.

### PubMed Scraping

A PMID is extracted from the URL path. The NCBI E-utilities `efetch` endpoint is queried (`retmode=xml`), which returns a well-structured XML record including `ArticleTitle`, `AbstractText` (potentially sectioned), full `Author` list (first/last names + collective names), and publication date at day/month/year granularity where available. This avoids fragile HTML scraping against a page layout that changes. If the API call fails (network error, DNS timeout), the pipeline falls back to parsing the PubMed HTML landing page using JSON-LD structured data, the `.abstract-content` div, and a citation date regex on the `.cit` span.

---

## 2. Topic Tagging Method

Topic tags are generated using **YAKE** (Yet Another Keyword Extractor) — an unsupervised, statistical method that scores candidate keywords based on:
- **Positional features** (terms near the beginning of a document score higher)
- **Term frequency** (normalized; neither too rare nor too common)
- **Co-occurrence context** (terms appearing in consistent contexts score higher)
- **Case and casing** (proper nouns receive a mild boost)

Input to YAKE is a "tagging text" built from: title + description + early content chunks, capped at 6,000 characters. This budget keeps extraction fast and ensures the title/description — the most information-dense parts — are prioritized. Up to 8 non-redundant phrases (n-gram size ≤ 3) are returned, deduplicated at 90% string similarity.

YAKE is invoked with the source's detected language code (ISO 639-1), enabling it to load language-appropriate stop-word lists. If detection fails or returns an unexpected code, it defaults to English.

**Observed output quality**: For high-quality health content (WHO, CDC, NHS), YAKE correctly extracts domain terms such as `"antimicrobial resistance"`, `"antibiotic use"`, `"insulin resistance"`. For noisier sources (e.g., a YouTube channel with social media text and hashtags), YAKE reflects the actual content of the transcript — which may be off-topic if the video URL does not match a health subject.

---

## 3. Trust Score Algorithm

The trust score is a weighted linear combination of five independently computed signals, each normalized to [0, 1]:

```
TrustScore = 0.26 × AuthorCredibility
           + 0.26 × DomainAuthority
           + 0.20 × Recency
           + 0.16 × CitationScore
           + 0.12 × DisclaimerPresence
```

### Signal Descriptions

**AuthorCredibility (26%)** — heuristic matching on the author string:
- Recognized health organizations (WHO, CDC, NIH, NHS, Mayo Clinic): 0.90
- Credential indicators (MD, PhD, Dr., Prof, RN, MPH): 0.75
- PubMed default (peer review implied by venue): 0.70
- Unknown named person: 0.50
- Missing author: 0.35 (0.55 for PubMed, where authorship is implicit)

**DomainAuthority (26%)** — based on a hardcoded allowlist of high-authority medical domains (`ncbi.nlm.nih.gov` → 0.98, `who.int`/`cdc.gov`/`nih.gov` → 0.95, `nhs.uk` → 0.92, `mayoclinic.org` → 0.90, `nejm.org`/`thelancet.com` → 0.95), with heuristic fallback by TLD (`.gov`/`.edu` → 0.85, `.org` → 0.65, `.com`/`.net` → 0.55). Note: YouTube videos are scored against `youtube.com` (0.55), not the producing organization's domain.

**Recency (20%)** — logistic decay curve: `1 / (1 + e^(0.55 × (years − 1.2)))`. This gives ~0.95 for content under 30 days old, ~0.70 at 1 year, ~0.45 at 3 years, and ~0.15 at 8 years. Missing publication dates receive a conservative default of 0.40 to avoid rewarding undated content.

**CitationScore (16%)** — saturating exponential: `1 − e^(−n/12)`, where `n` is the number of URL mentions found in the article text. The saturation means adding more links yields diminishing returns (spam-resistant). When an explicit citation count is not provided, URL mentions in the extracted text serve as a proxy.

**DisclaimerPresence (12%)** — scans the full text for standard medical disclaimer phrases ("not medical advice", "consult your doctor", "for informational purposes only", etc.). Presence → 1.0; absence → 0.20.

### Penalty Rules

Two post-scoring multipliers handle common low-quality signals:
1. **Missing author + low domain authority (< 0.55)** → final score × 0.82. This targets anonymous SEO content on unknown domains.
2. **Content older than 7 years** → final score × 0.75. Medical guidance has a meaningful shelf life; older content is penalized even if it was once credible.

### Transparency

All intermediate signal values are stored in a `trust_breakdown` dict alongside the final score in the JSON output, enabling downstream auditing or re-weighting without re-running the pipeline.

---

## 4. Edge Case Handling

| Edge Case | Handling |
|---|---|
| **Missing author** | Trust score penalized conservatively (0.35 default); additional penalty if domain is also low-authority |
| **Missing publication date** | Recency defaults to 0.40 (conservative mid-score); no crash |
| **yt-dlp blocked or timed out** | Falls back to parsing `ytInitialPlayerResponse` from raw YouTube watch page HTML |
| **Transcript disabled or unavailable** | Pipeline continues using title + description only; `transcript_entries = []`, no error |
| **Non-English content** | Language detected from extracted text; passed to YAKE for correct stop-word filtering |
| **Multiple PubMed authors** | All authors joined as comma-separated string; author credibility defaults higher for PubMed source type |
| **Very long articles / transcripts** | Chunked paragraph-first (max 900 chars/chunk), with sentence-boundary splitting for huge paragraphs; tiny trailing chunks merged |
| **Date only as year (PubMed)** | Stored as `YYYY-01-01`; recency score reflects approximate age |
| **YouTube domain ≠ content domain** | Domain authority is scored on `youtube.com`, not the channel's organization — this is a known limitation documented in `trust_breakdown` |
| **URL-as-author in meta tags** | Detected and discarded (author string starting with `http://` or `https://` is set to `None`) |
| **Scraper exception for any source** | Caught; stub record with empty fields emitted; pipeline continues to next source |
| **JSON-LD parsing failure (blog)** | `json.loads` wrapped in `try/except`; moves to next `<script>` block |
| **Transcript subprocess hangs** | Hard `subprocess.timeout=25s`; returns `([], None)` on expiry |

---

## 5. Key Design Decisions

- **Subprocess isolation for yt-dlp and transcripts**: YouTube's `yt-dlp` and `youtube-transcript-api` can hang indefinitely on restricted networks. Running each in a separate subprocess with a hard timeout prevents a single video from blocking the entire pipeline — a pattern used in production-grade scrapers.

- **Trafilatura over BeautifulSoup for content**: `trafilatura` uses a probabilistic model trained on thousands of web pages to identify the main content block. This outperforms manual CSS-selector approaches on pages that change layout frequently (WHO, CDC both update their page templates periodically).

- **NCBI E-utilities over PubMed HTML scraping**: The Entrez API is stable, versioned, and returns machine-readable XML. The HTML landing page is used only as a fallback, reducing maintenance burden caused by PubMed's periodic UI redesigns.

- **Rule-based trust scoring**: A learned model would require labeled training data that doesn't exist for this domain at this scale. The rule-based approach is fully transparent, auditable, and easy to adjust by changing weights or adding new signals without re-training.
