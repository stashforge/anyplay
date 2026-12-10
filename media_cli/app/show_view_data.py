"""Project already-prepared title fields into shared semantic detail lines."""

from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from threading import Lock
from typing import Any

from ..core.network import is_confirmed_offline
from ..core.terminal import sanitize_terminal_text
from ..domain.titles import get_cached_title_language, get_display_titles, get_show_display_title
from ..ui.view_model import Content, DetailLines

_details_cache = OrderedDict()
_details_cache_lock = Lock()


def build_show_detail_lines(
    show: dict[str, Any],
    ttype: str,
    *,
    primary: str | None = None,
    local_only: bool = False,
) -> DetailLines:
    """Read prepared values only; enrichment/progress preparation stays with callers."""
    key = (id(show), ttype, primary, local_only, get_cached_title_language(), is_confirmed_offline())
    with _details_cache_lock:
        cached = _details_cache.get(key)
        if cached is not None and cached[0] is show and cached[1] == show:
            _details_cache.move_to_end(key)
            return cached[2]
    # Snapshot all prepared fields, including nested progress and episode labels.
    # Never key only on title identity: catalog completion mutates that same title.
    try:
        snapshot = deepcopy(show)
    except (TypeError, ValueError):
        return _build_show_detail_lines(show, ttype, primary=primary, local_only=local_only)
    details = _build_show_detail_lines(snapshot, ttype, primary=primary, local_only=local_only)
    with _details_cache_lock:
        _details_cache[key] = (show, snapshot, details)
        _details_cache.move_to_end(key)
        while len(_details_cache) > 32:
            _details_cache.popitem(last=False)
    return details


def _build_show_detail_lines(show, ttype, *, primary, local_only):
    title = sanitize_terminal_text(primary if primary is not None else get_show_display_title(show))
    secondary = get_display_titles(show, title)
    from ..ui.compact_header import summary_metadata
    metadata = summary_metadata(show, ttype, local_only=local_only)
    return DetailLines(
        Content(title),
        Content(sanitize_terminal_text(secondary) or "No alternative title"),
        metadata,
    )
