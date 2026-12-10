"""Project prepared application menu choices into shared immutable UI data."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock
from typing import Any

from ..core.network import is_confirmed_offline
from ..core.terminal import sanitize_terminal_text
from ..domain.episode_dates import with_latest_episode_date
from ..domain.metadata import genre_text
from ..domain.titles import get_cached_title_language
from ..ui.footer import Footer, FooterStatus, StatusKind
from ..ui.help import picker_help
from ..ui.poster import PosterManager
from ..ui.styled_text import TextRun
from ..ui.view_model import ImageSpec, Inherit, ViewAction, ViewItem, ViewSpec
from .footer import provider_label
from .show_view_data import build_show_detail_lines

_view_cache = OrderedDict()
_view_cache_lock = Lock()


@dataclass(frozen=True)
class DetailsMenuOption:
    action_id: str
    label: str
    hint: str = ""
    opens_menu: bool = False
    enabled: bool = True

    def __post_init__(self) -> None:
        for name, value in (("action_id", self.action_id), ("label", self.label), ("hint", self.hint)):
            TextRun(value, "details")
            if name != "hint" and not value.strip():
                raise ValueError(f"DetailsMenuOption.{name} requires a nonblank string")
        if not isinstance(self.opens_menu, bool):
            raise TypeError("DetailsMenuOption.opens_menu requires a boolean")
        if not isinstance(self.enabled, bool):
            raise TypeError("DetailsMenuOption.enabled requires a boolean")


@lru_cache(maxsize=128)
def details_options(choices):
    """Freeze unchanged action labels/hints once, not on every loading tick."""
    return tuple(DetailsMenuOption(*choice) for choice in choices)


def build_details_menu_view(
    show: dict[str, Any],
    options: Sequence[DetailsMenuOption],
    *,
    view_id: str,
    image_key: str,
    ttype: str,
    context: tuple[str, ...] = (),
    local_only: bool = False,
    feedback: str = "",
    show_cover: bool = True,
    refresh_enabled: bool = False,
    loading_message: str = '',
    loading_indicator: str = '',
) -> ViewSpec:
    options = tuple(options)
    settings = dict(view_id=view_id, image_key=image_key, ttype=ttype, context=context,
                    local_only=local_only, feedback=feedback, show_cover=show_cover,
                    refresh_enabled=refresh_enabled, loading_message=loading_message)
    signature = (options, tuple(settings.items()), get_cached_title_language(), is_confirmed_offline())
    key = (id(show), view_id)
    with _view_cache_lock:
        cached = _view_cache.get(key)
        if cached is not None and cached[0] is show and cached[1] == show and cached[2] == signature:
            _view_cache.move_to_end(key)
            view = cached[3]
        else:
            view = None
    if view is None:
        try:
            snapshot = deepcopy(show)
        except (TypeError, ValueError):
            return _build_details_menu_view(show, options, **settings, loading_indicator=loading_indicator)
        view = _build_details_menu_view(snapshot, options, **settings, loading_indicator='')
        with _view_cache_lock:
            _view_cache[key] = (show, snapshot, signature, view)
            _view_cache.move_to_end(key)
            while len(_view_cache) > 32:
                _view_cache.popitem(last=False)
    statuses = ((FooterStatus(loading_message, StatusKind.LOADING, indicator=loading_indicator),)
                if loading_message and not feedback else ())
    return view.with_footer_statuses(statuses)


def _build_details_menu_view(show, options, *, view_id, image_key, ttype, context, local_only,
                             feedback, show_cover, refresh_enabled, loading_message, loading_indicator):
    """Callers supply identity, choices and context; no fetching or action decisions."""
    if not isinstance(show_cover, bool):
        raise TypeError("Details menu show_cover requires a boolean")
    if not isinstance(refresh_enabled, bool):
        raise TypeError("Details menu refresh_enabled requires a boolean")
    items = tuple(
        ViewItem(
            f"action:{option.action_id}",
            option.label,
            kind="submenu" if option.opens_menu else "item",
            hint=option.hint,
            details=Inherit,
            reference=option.action_id,
            enabled=option.enabled,
        )
        for option in options
    )
    show_cover = show_cover and not bool(show.get("_torrent"))
    url = PosterManager._get_cover_url(show) if show_cover else None
    image = (
        (ImageSpec(image_key, "available", url) if url else ImageSpec(image_key, "unavailable")) if show_cover else None
    )
    from ..ui.responsive_metadata import with_production_context
    from ..ui.torrent_results import information_content
    return ViewSpec(
        view_id,
        "Select action",
        items,
        screen_title=" · ".join(part for part in ((context[0] if context else ""), "Details") if part),
        screen_badge=sanitize_terminal_text(provider_label(show, include_unlinked=True)),
        extra_details=sanitize_terminal_text(genre_text(show)),
        info_context=with_production_context(sanitize_terminal_text(with_latest_episode_date(provider_label(show, include_unlinked=True), show, ttype)), show),
        info_lines=information_content(show) if show.get("_torrent") else (),
        details=build_show_detail_lines(show, ttype, local_only=local_only),
        image=image,
        context=tuple(sanitize_terminal_text(part) for part in context),
        state="ready" if items else "empty",
        footer=Footer(
            statuses=(FooterStatus(sanitize_terminal_text(feedback), StatusKind.WARNING),),
            include_cover_status=False,
        )
        if feedback
        else (Footer(include_cover_status=False)
              if loading_message else None),
        footer_statuses=(FooterStatus(loading_message, StatusKind.LOADING, indicator=loading_indicator),)
                        if loading_message and not feedback else (),
        actions=(
            ViewAction("select", "select", ("ENTER", "RIGHT")),
            ViewAction("translation", "Sub/Dub", ("TAB",)),
            ViewAction("translation", "Sub/Dub", ("BTAB", "CTRL_N", "CTRL_P"), footer=False),
            ViewAction("help", "Help", ("?",)),
            ViewAction("back", "back", ("ESC", "LEFT")),
            ViewAction("information", "Information", ("CTRL_O",), footer=False),
        ) + ((ViewAction("refresh", "Refresh title", ("CTRL_R",), footer=False),) if refresh_enabled else ()),
        help=tuple(
            picker_help(
                "Select action",
                "Go back",
                "Go back",
                tab_label="Toggle Sub/Dub",
                info_label="Title information",
            ).items()
        ) + ((("Ctrl+R", "Refresh title"),) if refresh_enabled else ()),
    )
