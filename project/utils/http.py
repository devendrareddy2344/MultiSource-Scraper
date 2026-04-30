from __future__ import annotations

import random
import time
from dataclasses import dataclass

import requests


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    )
}


@dataclass(frozen=True)
class FetchResult:
    url: str
    status_code: int
    text: str
    content_type: str | None


def fetch_text(
    url: str,
    *,
    timeout_s: int = 25,
    max_retries: int = 3,
    backoff_base_s: float = 0.7,
    headers: dict[str, str] | None = None,
) -> FetchResult:
    last_exc: Exception | None = None
    hdrs = dict(DEFAULT_HEADERS)
    if headers:
        hdrs.update(headers)

    for attempt in range(max_retries):
        try:
            resp = requests.get(url, headers=hdrs, timeout=timeout_s)
            ct = resp.headers.get("content-type")
            resp.raise_for_status()
            return FetchResult(
                url=url,
                status_code=resp.status_code,
                text=resp.text,
                content_type=ct,
            )
        except Exception as e:
            last_exc = e
            if attempt >= max_retries - 1:
                break
            sleep_s = backoff_base_s * (2**attempt) + random.random() * 0.25
            time.sleep(sleep_s)

    raise RuntimeError(f"Failed to fetch url={url}: {last_exc}") from last_exc

