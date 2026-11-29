"""Show information panel builders, metadata line formatters, and picker callbacks."""

from __future__ import annotations

from typing import Any, Callable

from ..domain.metadata import (
    format_available_episodes,
    format_info_metadata_line,
    format_progress,
    show_years,
    prepare_show_display_state,
)
from .panels import render_header_card
from .responsive_metadata import header_metadata
from ..domain.titles import get_show_display_title, get_display_titles
from ..domain.metadata import genre_text


def buildEpStr(show: dict, ttype: str) -> str:
    return format_progress(show, ttype=ttype) or format_available_episodes(show, ttype)


def buildYearStr(show: dict) -> str:
    return show_years(show)


def buildInfoMetadataLine(
    show: dict,
    ttype: str,
    override_ep_str: str | None = None,
    local_only: bool = False,
    hide_anilist_status: bool | None = None,
) -> str:
    return format_info_metadata_line(
        show,
        ttype,
        override_ep_str=override_ep_str,
        local_only=local_only,
        hide_anilist_status=hide_anilist_status,
    )


_panel_cache: dict[tuple, list[str]] = {}


def _header_identity(show, main_title):
    title = main_title or get_show_display_title(show)
    return (str(show.get("_provider") or show.get("provider") or ""), title,
            get_display_titles(show, title) or genre_text(show))


def invalidate_panel_cache() -> None:
    _panel_cache.clear()


def build_info_panel(
    show: dict,
    ttype: str,
    w: int,
    parts: list[str],
    override_ep_str: str | None = None,
    main_title: str | None = None,
    local_only: bool = False,
    hide_anilist_status: bool | None = None,
) -> None:
    if not isinstance(show, dict) or not show:
        return

    cache_key = (
        str(show.get("_id") or id(show)),
        _header_identity(show, main_title),
        ttype,
        w,
        override_ep_str,
        main_title,
        local_only,
        hide_anilist_status,
        show.get("_local_progress"),
        show.get("_anilist_progress"),
        show.get("_anilist_list"),
        show.get("_sync_enabled"),
        tuple(str(ep) for ep in show.get("watched_episodes", [])),
        header_metadata(show, ttype, override_ep_str=override_ep_str,
                                   local_only=local_only, hide_anilist_status=hide_anilist_status),
    )
    cached = _panel_cache.get(cache_key)
    if cached is not None:
        parts.extend(cached)
        return

    prepare_show_display_state(
        show,
        ttype,
        show.get("_sync_enabled") if "_sync_enabled" in show else None,
        prefer_watched_episodes=local_only,
    )

    cache_key_updated = (
        str(show.get("_id") or id(show)),
        _header_identity(show, main_title),
        ttype,
        w,
        override_ep_str,
        main_title,
        local_only,
        hide_anilist_status,
        show.get("_local_progress"),
        show.get("_anilist_progress"),
        show.get("_anilist_list"),
        show.get("_sync_enabled"),
        tuple(str(ep) for ep in show.get("watched_episodes", [])),
        header_metadata(show, ttype, override_ep_str=override_ep_str,
                                   local_only=local_only, hide_anilist_status=hide_anilist_status),
    )
    cached = _panel_cache.get(cache_key_updated)
    if cached is not None:
        _panel_cache[cache_key] = cached
        parts.extend(cached)
        return

    card_lines = render_header_card(
        show,
        ttype=ttype,
        width=w,
        footer_text=None,
        override_ep_str=override_ep_str,
        main_title=main_title,
        local_only=local_only,
        hide_anilist_status=hide_anilist_status,
    )
    res = card_lines[:3]
    if len(_panel_cache) > 200:
        _panel_cache.clear()
    _panel_cache[cache_key_updated] = res
    _panel_cache[cache_key] = res
    parts.extend(res)


def make_info_fn(shows_getter: Callable[[], list[dict]], ui: Any) -> Callable[[int], str]:
    """Return an ``info_fn`` callback suitable for passing to ``tui_pick``."""
    return make_shows_info_fn(shows_getter, ui)


def make_shows_info_fn(shows_getter: Callable[[], list[dict]], ui: Any) -> Callable[[int], str]:
    from ..core.enrichment import enrich_show_if_missing
    from ..ui import display
    from ..ui.modals import make_shows_info_fn as _make_shows_info_fn
    return _make_shows_info_fn(
        shows_getter,
        ui,
        poster_manager=display._poster_manager,
        enrich_fn=enrich_show_if_missing,
    )


def make_single_show_info_fn(show: dict, ui: Any) -> Callable[[int], str]:
    from ..core.enrichment import enrich_show_if_missing
    from ..ui import display
    from ..ui.modals import make_single_show_info_fn as _make_single_show_info_fn
    return _make_single_show_info_fn(
        show,
        ui,
        poster_manager=display._poster_manager,
        enrich_fn=enrich_show_if_missing,
    )
