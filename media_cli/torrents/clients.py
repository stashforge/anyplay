"""Small HTTP clients for torrent search APIs."""

from __future__ import annotations

import json
import logging
import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..services.requirements import optional_curl_requests


TSUKIHIME_SEARCH_URL = "https://api.tsukihime.org/v1/search/torrents"
TSUKIHIME_TORRENT_URL = "https://api.tsukihime.org/v1/torrents/{id}"
TORRENTS_CSV_SEARCH_URL = "https://torrents-csv.com/service/search"
NYAA_RSS_URL = "https://nyaa.si/"
NYAA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}
_log = logging.getLogger(__name__)


def fetch_json(url: str, *, timeout: float = 20.0) -> Any:
    req = Request(url, headers={"User-Agent": "AnyPlay torrent backend"})
    with urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", errors="replace"))


def fetch_tsukihime_search(query: str, limit: int, offset: int) -> list[dict[str, Any]]:
    params = urlencode({"q": query, "limit": limit, "offset": offset})
    data = fetch_json(f"{TSUKIHIME_SEARCH_URL}?{params}")
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        return data["results"]
    return []


def fetch_tsukihime_detail(tsukihime_id: int) -> dict[str, Any]:
    data = fetch_json(TSUKIHIME_TORRENT_URL.format(id=int(tsukihime_id)))
    return data if isinstance(data, dict) else {}


def fetch_torrents_csv(query: str, limit: int, after: int) -> list[dict[str, Any]]:
    params = urlencode({"q": query, "size": limit, "after": after})
    data = fetch_json(f"{TORRENTS_CSV_SEARCH_URL}?{params}")
    if isinstance(data, dict) and isinstance(data.get("torrents"), list):
        return data["torrents"]
    return []


def fetch_nyaa_rss(query: str, limit: int, offset: int) -> str:
    # Match the working RSS request used by Tork. Explicit default category /
    # filter parameters can cause this endpoint to reset the connection.
    params = urlencode({"page": "rss", "q": query})
    url = f"{NYAA_RSS_URL}?{params}"
    # Retry only transport resets, once, within the original request budget.
    # HTTP responses (including rate limits) never trigger this fallback.
    curl_requests = optional_curl_requests()
    if curl_requests is not None:
        deadline = time.monotonic() + 20.0
        try:
            response = curl_requests.get(url, headers=NYAA_HEADERS, impersonate="chrome", timeout=20.0)
        except Exception as error:
            from curl_cffi import CurlHttpVersion
            from curl_cffi.curl import CurlError
            remaining = deadline - time.monotonic()
            if not isinstance(error, CurlError) or error.code not in (35, 55, 56) or remaining <= .25:
                raise
            _log.debug('Nyaa transport reset; retrying once with HTTP/1.1')
            time.sleep(.2)
            response = curl_requests.get(url, headers=NYAA_HEADERS, impersonate="chrome",
                                         http_version=CurlHttpVersion.V1_1, timeout=deadline - time.monotonic())
        response.raise_for_status()
        return response.text
    req = Request(url, headers=NYAA_HEADERS)
    with urlopen(req, timeout=20.0) as response:
        return response.read().decode("utf-8", errors="replace")
