"""Project prepared provider search records into shared, immutable UI data."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import replace
from typing import Any

from ..core.terminal import sanitize_terminal_text, truncate_display
from ..domain.titles import get_show_display_title
from ..ui.footer import StatusKind
from ..ui.help import picker_help
from ..ui.poster import PosterManager
from ..ui.view_model import (
    Blank,
    Content,
    DetailLines,
    ImageSpec,
    LabelValue,
    SelectionPolicy,
    ViewAction,
    ViewItem,
    ViewSpec,
    ViewState,
)
from .title_filter_data import TITLE_FIELDS, title_filter_values
from .show_view_data import build_show_detail_lines


def _torrent_filter_values(show):
    from ..ui.torrent_results import filter_values
    return filter_values(show)


def _result_item(show: dict[str, Any], provider_id: str, ttype: str, cache=None) -> ViewItem:
    identity = show.get("_id") if show.get("_id") is not None else show.get("id")
    if identity is None or not str(identity).strip():
        raise ValueError("Search result requires provider identity")
    item_id = f"{provider_id}:{identity}"
    title = get_show_display_title(show)
    # Compare raw metadata before constructing responsive summaries for every
    # row. Cover delivery is independent and must not invalidate the list.
    from ..core.network import is_confirmed_offline
    snapshot = {key: value for key, value in show.items()
                if not key.startswith('_poster') and key not in ('_image_key', '_torrent_sources')}
    signature = (ttype, title, is_confirmed_offline(), snapshot)
    previous = cache.get(item_id) if cache is not None else None
    if previous is not None and previous[0] == signature:
        item = previous[1]
        if item.reference is not show:
            item = replace(item, reference=show)
            cache[item_id] = (previous[0], item)
        return item
    # Keep the existing header's primary title and genre fallback decisions.
    url = PosterManager._get_cover_url(show)
    if provider_id == 'torrent':
        from ..torrents.formatting import release_details
        data = show.get('_torrent') or {}
        release = release_details(data.get('name') or show.get('name') or title, data.get('group') or '')
        # Full five-line presentation belongs to the focused item only. Every
        # result still has meaningful plain-mode details without formatting it.
        details = DetailLines(
            Content(sanitize_terminal_text(data.get('name') or show.get('name') or title)),
            Content(' '.join(release['technical'])) if release['technical'] else Blank,
            Content(summary) if (summary := sanitize_terminal_text(
                show.get('_torrent_summary') or show.get('description') or '')) else Blank,
        )
    else:
        details = build_show_detail_lines(show, ttype, primary=show.get("name") or title)
    information = sanitize_terminal_text(show.get("description") or "")
    values = _torrent_filter_values(show) if provider_id == "torrent" else tuple(title_filter_values(show).items())
    item = ViewItem(
        item_id,
        title,
        kind="submenu",
        details=details,
        image=ImageSpec(item_id, "available", url) if url else ImageSpec(item_id, "unavailable"),
        info=information,
        reference=show,
        filter_values=values,
    )
    if cache is not None:
        cache[item_id] = (deepcopy(signature), item)
    return item


def build_search_results_view(
    shows: Sequence[dict[str, Any]],
    *,
    provider_id: str,
    provider_name: str,
    query: str,
    ttype: str,
    prompt: str,
    auto_single: bool = False,
    loading: bool = False,
    message: str = "",
    error: str = "",
    badges: tuple[str, ...] = (),
    item_cache=None,
) -> ViewSpec:
    """No fetching or rendering: callers retain ownership of prepared records."""
    if provider_id not in {"torrent", "animethemes"}:
        from ..domain.franchise import group_franchise_results
        shows = group_franchise_results(shows)
    items = tuple(_result_item(show, provider_id, ttype, item_cache) for show in shows)
    if item_cache is not None:
        present = {item.id for item in items}
        for key in tuple(item_cache):
            if key not in present:
                del item_cache[key]
    clean_query = sanitize_terminal_text(query)
    provider_name = sanitize_terminal_text(provider_name)
    state: ViewState = "failed" if error else "loading" if loading else "ready" if items else "empty"
    status = sanitize_terminal_text(error or message)
    if not items and not status and not loading:
        status = f'No results for "{truncate_display(clean_query, 20)}"'
    return ViewSpec(
        f"search:{provider_id}",
        prompt,
        items,
        filter_schema=_torrent_filter_schema() if provider_id == "torrent" else TITLE_FIELDS,
        screen_title="Results · " + clean_query,
        screen_badge=provider_name,
        details=DetailLines(
            Blank,
            Content("Use Up/Down to browse previous searches.") if loading and not items else Blank,
            Content(LabelValue("Provider", provider_name)) if provider_name else Blank,
        ),
        state=state,
        message=status,
        message_kind=StatusKind.ERROR if error else StatusKind.INFO,
        context=tuple(
            part
            for part in (
                provider_name,
                f'"{truncate_display(clean_query, 16)}"' if clean_query else "",
                *(sanitize_terminal_text(badge) for badge in badges),
            )
            if part
        ),
        actions=(
            ViewAction("select", "select", ("ENTER", "RIGHT")),
            ViewAction("help", "Help", ("?",)),
            ViewAction("back", "search", ("ESC", "LEFT")),
            ViewAction("information", "Information", ("CTRL_O",), footer=False),
        ),
        help=tuple(picker_help("Select anime", "New search", "New search", info_label="Title information").items()) + ((
            ("Filters", 'title:"oshi no ko" seeds:>20 size:<8GB res:1080p'),
            ("Fields", "title size seeds leechers res source codec audio subs trusted"),
            ("Combine", "All conditions must match; optional and; quote phrases"),
        ) if provider_id == "torrent" else (
            ("Filters", 'title:"oshi no ko" year:>=2008 genre:magic'),
            ("Fields", ' '.join(field.name for field in TITLE_FIELDS)),
            ("Combine", 'Space/and combines conditions; commas select alternatives; quote phrases'),
        )),
        selection_policy=SelectionPolicy(auto_single=auto_single),
    )


def _torrent_filter_schema():
    from ..ui.smart_filter import TORRENT_FIELDS
    return TORRENT_FIELDS
