"""Read-only Chiaki release-order lookup; no tracking or provider matching writes."""
from dataclasses import dataclass, asdict
import json
import re
import time
from threading import Lock
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from bs4 import BeautifulSoup

from ..core.terminal import sanitize_terminal_text


class WatchOrderError(ValueError):
    def __init__(self, message, *, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def retry_duration(seconds):
    from ..domain.metadata import format_time
    seconds = max(1, int(seconds))
    return format_time(seconds) if seconds >= 60 else f'{seconds}s'



@dataclass(frozen=True)
class OrderEntry:
    mal_id: int
    anilist_id: int | None
    title: str
    aired: str
    format: str
    episodes: str
    alternate_title: str = ""
    cover: str = ""
    score: float | None = None
    duration_minutes: float | None = None
    episode_count: int | None = None


@dataclass(frozen=True)
class WatchOrder:
    title: str
    entries: tuple[OrderEntry, ...]


class AmbiguousTitle(WatchOrderError):
    def __init__(self, matches):
        super().__init__('More than one title matches. Choose an explicit ID:')
        self.matches = matches


def _positive(value):
    try:
        value = int(value)
        return value if value > 0 else None
    except (ValueError, TypeError):
        return None


def _get(url):
    try:
        with urlopen(Request(url, headers={'User-Agent': 'Anyplay/0.11 (anime release-order lookup)'}), timeout=15) as response:
            body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            raise WatchOrderError('Watch-order response is too large.')
        return body.decode('utf-8', errors='replace')
    except HTTPError as exc:
        if exc.code == 429:
            retry = exc.headers.get('Retry-After', '') if exc.headers else ''
            seconds = int(retry) if retry.isdecimal() else None
            delay = f' Retry after {retry_duration(seconds)}.' if seconds is not None else ' Try again later.'
            raise WatchOrderError(f'Watch-order data source is rate limiting requests (HTTP 429).{delay}', retry_after=seconds) from exc
        raise WatchOrderError(f'Watch-order data source returned HTTP {exc.code}. Try again later.') from exc
    except (OSError, ValueError) as exc:
        if isinstance(exc, WatchOrderError):
            raise
        raise WatchOrderError(f'Could not reach the watch-order data source ({exc}). Try again later.') from exc


def parse_order(markup, requested_id):
    soup = BeautifulSoup(markup, 'html.parser')
    entries, seen = [], set()
    for name in soup.select('.wo_title'):
        row = name.find_parent('tr')
        if row is None:
            continue
        mal = _positive(row.get('data-id'))
        if mal is None or mal in seen:
            continue
        meta = row.select_one('.wo_meta')
        fields = [sanitize_terminal_text(part) for part in (meta.get_text(' ', strip=True) if meta else '').split('|')]
        title = sanitize_terminal_text(name.get_text(' ', strip=True))
        if not title:
            continue
        seen.add(mal)
        alternate = name.parent.select_one('span.uk-text-small')
        avatar = row.select_one('.wo_avatar_big')
        image = re.search(r"url\(['\"]?([^'\")]+)", avatar.get('style', '')) if avatar else None
        cover = urljoin('https://chiaki.site/', image[1]) if image else ''
        if not cover.startswith('https://chiaki.site/'):
            cover = ''
        rating = row.select_one('.wo_rating')
        score = re.search(r'[★⋆]\s*(\d+(?:\.\d+)?)', rating.get_text() if rating else '')
        entries.append(OrderEntry(mal, _positive(row.get('data-anilist-id')), title,
                                  fields[0].replace('–', '-') if fields and fields[0] != 'Period unknown' else '', fields[1] if len(fields) > 1 else '',
                                  fields[2] if len(fields) > 2 else '',
                                  sanitize_terminal_text(alternate.get_text(' ', strip=True)) if alternate else '',
                                  cover, float(score[1]) if score and 0 < float(score[1]) <= 10 else None,
                                  _positive(row.get('data-duration')) / 60 if _positive(row.get('data-duration')) else None,
                                  _positive(row.get('data-eps'))))
    if not entries or requested_id not in seen:
        raise WatchOrderError('Chiaki has no usable release order for this title, or its page format changed.')
    heading = soup.select_one('h2')
    title = sanitize_terminal_text(heading.get_text(' ', strip=True) if heading else entries[0].title)
    return WatchOrder(title.removesuffix(' Watch Order'), tuple(entries))


_cache = {}
_cache_lock = Lock()


def fetch_order(mal_id):
    mal_id = _positive(mal_id)
    if mal_id is None:
        raise WatchOrderError('A positive MAL anime ID is required.')
    with _cache_lock:
        cached = _cache.get(mal_id)
        if cached and time.monotonic() - cached[0] < 3600:
            return cached[1]
    from ..core.storage import franchise_metadata_cache
    cache = franchise_metadata_cache()
    key = f'chiaki:v3:order:{mal_id}'
    saved = cache.get(key, {}).get('data')
    if isinstance(saved, str):
        record = cache.get(saved, {}).get('data')
        if isinstance(record, dict):
            try:
                result = WatchOrder(record['title'], tuple(OrderEntry(**row) for row in record['entries']))
                if any(entry.mal_id == mal_id for entry in result.entries):
                    return result
            except (KeyError, TypeError, ValueError):
                pass
    cooldown = cache.get('chiaki:cooldown', {})
    if cooldown:
        raise WatchOrderError(f"Chiaki is rate limiting requests. Retry after {retry_duration(cooldown['expires'] - time.time())}.")
    try:
        markup = _get(f'https://chiaki.site/?/tools/watch_order/id/{mal_id}')
    except WatchOrderError as exc:
        if 'HTTP 429' in str(exc):
            delay = exc.retry_after if exc.retry_after is not None else 3600
            franchise_metadata_cache({'chiaki:cooldown': {'expires': time.time() + max(1, delay), 'data': None}})
        raise
    result = parse_order(markup, mal_id)
    expires = time.time() + 3600
    # Store normalized franchise data once; season aliases are small references.
    franchise_key = f'chiaki:v3:franchise:{result.entries[0].mal_id}'
    updates = {f'chiaki:v3:order:{entry.mal_id}': {'expires': expires, 'data': franchise_key}
               for entry in result.entries}
    updates[franchise_key] = {'expires': expires, 'data': asdict(result)}
    franchise_metadata_cache(updates)
    with _cache_lock:
        if len(_cache) >= 32:
            _cache.pop(next(iter(_cache)))
        _cache[mal_id] = (time.monotonic(), result)
    return result


def _anilist(**query):
    from .anilist import fetch
    from .http import anilist_urlopen
    from ..core.api import read_json_response
    try:
        return fetch(anilist_urlopen, read_json_response, '', fields='id idMal title { romaji english native }', **query)
    except Exception as exc:
        raise WatchOrderError('Could not look up this title on AniList. Try an explicit mal:<id>.') from exc


def resolve_target(query):
    """Explicit IDs are unambiguous; never silently choose among title matches."""
    query = str(query or '').strip()
    if not query:
        raise WatchOrderError('Enter an anime title, mal:<id>, or anilist:<id>.')
    match = re.fullmatch(r'(mal|anilist):(.+)', query, re.I)
    source, value = (match[1].lower(), match[2].strip()) if match else ('anilist', query)
    if not match and query.isdecimal():
        raise WatchOrderError('Numeric IDs need a prefix: mal:<id> or anilist:<id>.')
    if re.fullmatch(r"[+-]?\d+", value):
        identity = _positive(value)
        if identity is None:
            raise WatchOrderError('Anime IDs must be positive.')
        if source == 'mal':
            return identity
        results = _anilist(anilist_id=identity)
    elif source == 'mal':
        try:
            payload = json.loads(_get('https://api.tenrai.org/v1/anime?' + urlencode({'q': value, 'limit': 10})))
            results = [{'idMal': row.get('mal_id'), 'title': {'romaji': row.get('title'), 'english': row.get('title_english')}}
                       for row in payload.get('data') or ()]
        except (ValueError, TypeError) as exc:
            raise WatchOrderError('Could not search MAL titles. Try an explicit mal:<id>.') from exc
    else:
        results = _anilist(search=value)
    matches = []
    for row in results:
        if not _positive(row.get('idMal')):
            continue
        titles = row.get('title') or {}
        matches.append({'mal': int(row['idMal']), 'anilist': _positive(row.get('id')),
                        'title': sanitize_terminal_text(titles.get('romaji') or titles.get('english') or titles.get('native') or 'Unknown'),
                        'names': tuple(str(name).casefold() for name in titles.values() if name)})
    if value.isdecimal():
        if matches:
            return matches[0]['mal']
        raise WatchOrderError('This AniList title has no known MAL ID.')
    exact = [row for row in matches if value.casefold() in row['names']]
    if len(exact) == 1:
        return exact[0]['mal']
    if len(matches) == 1:
        return matches[0]['mal']
    if matches:
        raise AmbiguousTitle(matches)
    raise WatchOrderError('No matching anime with a MAL ID was found.')


def _episode_summary(value):
    parts = re.split(r"\s*×\s*", value)
    known = []
    for part in parts:
        part = part.strip()
        if not part or '?' in part or re.fullmatch(r"0\s*ep", part, re.I):
            continue
        known.append(part)
    return ' × '.join(known)


def entry_metadata(entry):
    """One summary shared by the terminal command and watch-order card."""
    if entry.episode_count or entry.duration_minutes:
        episode = f'EP {entry.episode_count}' if entry.episode_count else ''
        duration = f'{entry.duration_minutes:g}m/ep' if entry.duration_minutes else ''
        summary = '  '.join(value for value in (episode, duration) if value)
    else:
        summary = _episode_summary(entry.episodes)
    return ' · '.join(value for value in (
        entry.format, summary, f'⋆ {entry.score:.1f}' if entry.score else '') if value)


def order_lines(order, *, color=False):
    muted = lambda text: f'\033[38;5;240m{text}\033[0m' if color else text
    lines = [f'{order.title} — Watch order (release order)',
             muted('Source: Chiaki · ordered by original air date.'), '']
    for index, entry in enumerate(order.entries, 1):
        lines.append(f'{index}. {entry.title}')
        if entry.alternate_title and entry.alternate_title != entry.title:
            lines.append(muted(f'   {entry.alternate_title}'))
        detail = ' · '.join(value for value in (entry.aired, entry_metadata(entry)) if value)
        ids = f'MAL {entry.mal_id}' + (f'  AniList {entry.anilist_id}' if entry.anilist_id else '')
        lines.append(muted(f'   {detail}  {ids}'))
    return lines
