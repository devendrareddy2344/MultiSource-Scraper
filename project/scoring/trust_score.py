from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import exp
from urllib.parse import urlparse


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _days_since(d: date) -> int:
    now = datetime.now(tz=timezone.utc).date()
    return max(0, (now - d).days)


def _recency_score(published_date: date | None) -> float:
    """
    Decay curve:
    - <= 30 days: ~0.95
    - 1 year: ~0.70
    - 3 years: ~0.45
    - 8 years: ~0.15
    Missing date: conservative default.
    """
    if not published_date:
        return 0.4
    days = _days_since(published_date)
    years = days / 365.25
    # logistic-like decay
    return float(_clamp01(1 / (1 + exp(0.55 * (years - 1.2)))))


def _domain_authority(url: str) -> float:
    host = (urlparse(url).netloc or "").lower()
    if not host:
        return 0.3

    # Hard-coded allowlist of high-authority medical/public-health domains
    high = {
        "who.int": 0.95,
        "cdc.gov": 0.95,
        "nih.gov": 0.95,
        "ncbi.nlm.nih.gov": 0.98,
        "pubmed.ncbi.nlm.nih.gov": 0.98,
        "nhs.uk": 0.92,
        "mayoclinic.org": 0.9,
        "nature.com": 0.9,
        "science.org": 0.9,
        "nejm.org": 0.95,
        "thelancet.com": 0.95,
    }

    # Match on suffix to handle subdomains.
    for dom, score in high.items():
        if host == dom or host.endswith("." + dom):
            return score

    # Heuristic fallback.
    if host.endswith(".gov") or host.endswith(".edu"):
        return 0.85
    if host.endswith(".org"):
        return 0.65
    if host.endswith(".com") or host.endswith(".net"):
        return 0.55
    return 0.45


def _author_credibility(author: str | None, source_type: str) -> float:
    if not author:
        return 0.35 if source_type != "pubmed" else 0.55
    a = author.lower()

    org_terms = ["world health organization", "who", "cdc", "nih", "nhs", "mayo clinic", "university", "hospital"]
    if any(t in a for t in org_terms):
        return 0.9

    cred_terms = ["md", "m.d.", "phd", "dr.", "prof", "rn", "mph", "ms", "msc", "frcp"]
    if any(t in a for t in cred_terms):
        return 0.75

    # PubMed authors are typically peer-reviewed, but names alone are weak evidence.
    if source_type == "pubmed":
        return 0.7
    return 0.5


def _disclaimer_presence(text: str) -> float:
    t = (text or "").lower()
    if not t:
        return 0.3
    needles = [
        "not medical advice",
        "not a substitute for professional medical advice",
        "consult your doctor",
        "seek medical advice",
        "for informational purposes only",
        "medical disclaimer",
    ]
    return 1.0 if any(n in t for n in needles) else 0.2


@dataclass(frozen=True)
class TrustScoreInputs:
    author_credibility: float
    citation_count: int
    domain_authority: float
    recency: float
    medical_disclaimer_presence: float


@dataclass(frozen=True)
class TrustScoreOutput:
    score: float
    inputs: TrustScoreInputs
    breakdown: dict[str, float]
    notes: list[str]


def compute_trust_score(
    *,
    source_url: str,
    source_type: str,
    author: str | None,
    published_date: date | None,
    full_text: str,
    citation_count: int | None = None,
) -> TrustScoreOutput:
    """
    Returns a score in [0, 1] with transparent feature values.
    """
    notes: list[str] = []

    domain_auth = _domain_authority(source_url)
    author_cred = _author_credibility(author, source_type)
    recency = _recency_score(published_date)

    # Citation count: if not provided, estimate lightly by link count.
    if citation_count is None:
        citation_count = max(0, full_text.count("http://") + full_text.count("https://"))
        if citation_count:
            notes.append("citation_count estimated from link mentions")

    # Convert citation_count to [0,1] saturating score.
    citation_score = _clamp01(1 - exp(-citation_count / 12.0))

    disclaimer = _disclaimer_presence(full_text)

    # Weighted sum then clamp.
    # Rationale: domain + author + recency dominate; citations/disclaimer add supporting evidence.
    w = {
        "author": 0.26,
        "citations": 0.16,
        "domain": 0.26,
        "recency": 0.20,
        "disclaimer": 0.12,
    }
    raw = (
        w["author"] * author_cred
        + w["citations"] * citation_score
        + w["domain"] * domain_auth
        + w["recency"] * recency
        + w["disclaimer"] * disclaimer
    )

    # Abuse hardening / penalties:
    # - Missing author + low domain authority => likely low-quality SEO content.
    if (not author) and domain_auth < 0.55:
        raw *= 0.82
        notes.append("penalty: missing author on low-authority domain")
    # - Very old content gets an extra penalty (medical info changes).
    if published_date and _days_since(published_date) > 365 * 7:
        raw *= 0.75
        notes.append("penalty: content older than ~7 years")

    out = _clamp01(float(raw))
    return TrustScoreOutput(
        score=out,
        inputs=TrustScoreInputs(
            author_credibility=float(_clamp01(author_cred)),
            citation_count=int(citation_count),
            domain_authority=float(_clamp01(domain_auth)),
            recency=float(_clamp01(recency)),
            medical_disclaimer_presence=float(_clamp01(disclaimer)),
        ),
        breakdown={
            "author": float(_clamp01(author_cred)),
            "domain": float(_clamp01(domain_auth)),
            "recency": float(_clamp01(recency)),
            "citations": float(_clamp01(citation_score)),
            "disclaimer": float(_clamp01(disclaimer)),
        },
        notes=notes,
    )