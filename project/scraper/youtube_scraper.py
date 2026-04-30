from __future__ import annotations

from datetime import date
import json
import re
import subprocess
from urllib.parse import parse_qs, urlparse

from dateutil import parser as dateparser
from youtube_transcript_api import TranscriptsDisabled, YouTubeTranscriptApi

from project.models import ScrapedSource
from project.utils.http import fetch_text
from project.utils.lang_region import detect_language, infer_region_from_url


def _video_id(url: str) -> str | None:
    p = urlparse(url)
    if p.netloc.endswith("youtu.be"):
        return p.path.strip("/").split("/")[0] or None
    if "youtube.com" in p.netloc:
        q = parse_qs(p.query)
        if "v" in q and q["v"]:
            return q["v"][0]
        # shorts
        parts = [x for x in p.path.split("/") if x]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed"}:
            return parts[1]
    return None


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        dt = dateparser.parse(s)
        return dt.date() if dt else None
    except Exception:
        return None


def _extract_json_object_after_marker(html: str, marker: str) -> dict | None:
    """
    Extract a JSON object that appears after a marker, using brace counting.
    """
    idx = html.find(marker)
    if idx < 0:
        return None
    start = html.find("{", idx)
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, min(len(html), start + 2_000_000)):
        ch = html[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        else:
            if ch == '"':
                in_str = True
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    blob = html[start : i + 1]
                    try:
                        return json.loads(blob)
                    except Exception:
                        return None
    return None


_YT_INITIAL_PLAYER_RE = re.compile(r"ytInitialPlayerResponse\s*=\s*\{", re.IGNORECASE)


def _fetch_metadata_from_html(url: str) -> tuple[dict, str | None]:
    """
    Fallback for environments where yt-dlp is blocked/hangs:
    Fetch YouTube watch HTML and parse ytInitialPlayerResponse.
    """
    try:
        fr = fetch_text(url, timeout_s=25, max_retries=2)
        html = fr.text or ""
        # Try direct marker parsing first.
        if _YT_INITIAL_PLAYER_RE.search(html):
            player = _extract_json_object_after_marker(html, "ytInitialPlayerResponse")
        else:
            player = _extract_json_object_after_marker(html, "ytInitialPlayerResponse")

        if not player:
            return {}, "html_parse_failed: ytInitialPlayerResponse not found"

        video_details = player.get("videoDetails") or {}
        micro = (player.get("microformat") or {}).get("playerMicroformatRenderer") or {}

        return (
            {
                "id": video_details.get("videoId"),
                "title": video_details.get("title"),
                "description": video_details.get("shortDescription"),
                "channel": video_details.get("author"),
                "publish_date": micro.get("publishDate"),
                "upload_date": micro.get("uploadDate"),
            },
            None,
        )
    except Exception as e:
        return {}, f"html_fetch_failed: {type(e).__name__}: {str(e)[:160]}"


def _fetch_metadata(url: str) -> dict:
    """
    Fetch metadata via `yt-dlp -J` in a subprocess with a hard timeout.

    This avoids rare cases where in-process extraction can hang indefinitely
    due to network/geo/firewall constraints.
    """
    cmd = [
        "yt-dlp",
        "-J",
        "--no-warnings",
        "--skip-download",
        "--socket-timeout",
        "10",
        url,
    ]
    try:
        cp = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=35,
            check=False,
        )
        if cp.returncode != 0:
            raise RuntimeError((cp.stderr or cp.stdout or "").strip()[:500])
        return json.loads(cp.stdout)
    except subprocess.TimeoutExpired as e:
        raise TimeoutError("yt-dlp metadata fetch timed out") from e


def _fetch_transcript(vid: str) -> tuple[list[dict], str | None]:
    """
    Transcript fetch can hang in restricted networks; we enforce a hard timeout
    by using a subprocess call.
    """
    code = (
        "import json\n"
        "from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled\n"
        "vid=%r\n"
        "lang=None\n"
        "t=[]\n"
        "try:\n"
        "  lst=YouTubeTranscriptApi.list_transcripts(vid)\n"
        "  # Prefer English if available, otherwise pick the first manually created transcript,\n"
        "  # otherwise fall back to the first generated transcript.\n"
        "  tr=None\n"
        "  try:\n"
        "    tr=lst.find_transcript(['en'])\n"
        "  except Exception:\n"
        "    tr=None\n"
        "  if tr is None:\n"
        "    try:\n"
        "      tr=next(iter(lst._manually_created_transcripts.values()))\n"
        "    except Exception:\n"
        "      tr=None\n"
        "  if tr is None:\n"
        "    try:\n"
        "      tr=next(iter(lst._generated_transcripts.values()))\n"
        "    except Exception:\n"
        "      tr=None\n"
        "  if tr is not None:\n"
        "    lang=getattr(tr, 'language_code', None)\n"
        "    t=tr.fetch()\n"
        "except TranscriptsDisabled:\n"
        "  t=[]\n"
        "except Exception:\n"
        "  t=[]\n"
        "print(json.dumps({'language': lang, 'entries': t}))\n"
    ) % vid
    try:
        cp = subprocess.run(
            ["python", "-c", code],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        if cp.returncode != 0:
            return [], None
        payload = json.loads(cp.stdout or "{}")
        if isinstance(payload, dict):
            entries = payload.get("entries") if isinstance(payload.get("entries"), list) else []
            lang = payload.get("language") if isinstance(payload.get("language"), str) else None
            return entries, lang
        return [], None
    except subprocess.TimeoutExpired:
        return [], None


def scrape_youtube(url: str) -> tuple[ScrapedSource, str]:
    vid = _video_id(url)
    meta: dict = {}
    meta_err: str | None = None
    try:
        meta = _fetch_metadata(url)
    except Exception as e:
        meta_err = f"{type(e).__name__}: {str(e)[:180]}"

    channel = meta.get("uploader") or meta.get("channel")
    title = meta.get("title")
    description = meta.get("description")
    published = None

    upload_date = meta.get("upload_date")  # YYYYMMDD
    if upload_date and isinstance(upload_date, str) and len(upload_date) == 8:
        published = _parse_date(f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}")
    if not published:
        published = _parse_date(meta.get("release_date") or meta.get("timestamp"))

    # If yt-dlp failed/blocked, fallback to HTML parsing for channel/title/description/date.
    if (not title and not description and not channel) or meta_err:
        html_meta, html_err = _fetch_metadata_from_html(url)
        if html_meta:
            title = title or html_meta.get("title")
            description = description or html_meta.get("description")
            channel = channel or html_meta.get("channel")
            published = published or _parse_date(html_meta.get("publish_date") or html_meta.get("upload_date"))
            if not vid:
                vid = html_meta.get("id") or vid
        if html_err and not meta_err:
            meta_err = html_err
        elif html_err and meta_err:
            meta_err = f"{meta_err} | {html_err}"

    transcript_entries, transcript_lang = _fetch_transcript(vid) if vid else ([], None)
    transcript_text = " ".join([e.get("text", "").replace("\n", " ").strip() for e in transcript_entries]).strip()

    # Build a "full text" signal for language + scoring/tagging.
    combined_text = "\n\n".join([x for x in [title, description, transcript_text] if x]).strip()
    language = transcript_lang or detect_language(combined_text, fallback=None)
    region = infer_region_from_url(url)
    if not region and channel:
        c = str(channel).lower()
        if "world health organization" in c or c.strip() in {"who", "who (world health organization)"} or "(who)" in c:
            region = "global"
        elif "mayo clinic" in c:
            region = "US"
        elif "cdc" in c:
            region = "US"

    src = ScrapedSource(
        source_url=url,
        source_type="youtube",
        author=str(channel).strip() if channel else None,
        published_date=published,
        language=language,
        region=region,
        title=title,
        description=description,
        raw_metadata={
            "video_id": vid,
            "transcript_language": transcript_lang,
            "view_count": meta.get("view_count"),
            "like_count": meta.get("like_count"),
            "duration": meta.get("duration"),
            "webpage_url": meta.get("webpage_url"),
            "metadata_error": meta_err,
        },
        content_chunks=[],  # filled later
    )
    return src, combined_text