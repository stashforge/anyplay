"""
Player-screen renderer for Anyplay.

Renders the in-app overlay shown while an episode is loading or playing
through ``mpv``.  Extracted from ``app.py`` so that playback UI logic lives
next to the other ``ui/`` modules.

The module owns the ``_player_ui_state`` dict and the
:class:`PlayerScreen` façade class.  ``app.py`` creates a single
``PlayerScreen`` instance at startup and passes it to playback handlers.
"""

from __future__ import annotations

import hashlib
import logging
import os
from .viewport import content_size as _content_size, positioned_lines, layout_signature
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, TypeVar

from ..playback.rules import startup_loading_status
from ..core.terminal import fit_terminal_line as _fit_terminal_line
from ..domain.metadata import (
    anilist_list_status_label,
    anime_status_label,
    format_next_airing,
    show_years,
)
from ..domain.metadata import (
    positive_int as _positive_int,
)
from ..domain.titles import (
    get_display_titles,
    get_show_display_title,
)
from ..domain.titles import (
    wrap_title as _wrap_title,
)
from . import terminal_images
from .actions import ActionBindings
from .covers import (
    POSTER_HEIGHT,
)
from .covers import (
    poster_symbol_lines as _poster_symbol_lines,
)
from .covers import (
    poster_uses_native_protocol as _poster_uses_native_protocol,
)
from .loading_model import LoadingInteraction, LoadingOwner, LoadingPlacement, LoadingSnapshot, LoadingTaskSpec
from .poster import PosterManager
from .spinner import spinner_frame
from .transition import LoadingInput
from .terminal_output import write_terminal
from ..core.terminal import sanitize_terminal_text

_logger = logging.getLogger(__name__)
T = TypeVar("T")

if TYPE_CHECKING:
    from ..context import UiState

from ..state.theme import MINT_SCREEN_THEME


def _style(role):
    return MINT_SCREEN_THEME.prefix(MINT_SCREEN_THEME.resolve_style(role))


from .cover_summary import summary_title_prefix
TITLE_COLOR = summary_title_prefix()
SECTION_LABEL = _style("player.section")
TEXT_COLOR = _style("player.text")
RESET = "\033[0m"


def _safe_stdout_write(text: str, *, flush: bool = True) -> bool:
    """Best-effort terminal write for redraws; skip frames on EAGAIN."""
    try:
        write_terminal(text, flush=flush)
        return True
    except BlockingIOError:
        _logger.debug("Dropped player-screen redraw because stdout would block")
        return False


# ---------------------------------------------------------------------------
# Shared mutable state (kept as a plain dict to allow _setitem_ callbacks)
# ---------------------------------------------------------------------------

_player_ui_state: dict = {
    "active": False,
    "show": None,
    "current_ep": 0,
    "current_ep_label": "",
    "total_eps": 0,
    "status_lines": [],
    "stream_info": {},
    "mpv_props": None,
}
"""Module-level state dict for the currently active player overlay.

``app.py`` passes a lambda that calls :func:`update_stream_info` so that
``desktop_playback.play_desktop`` can update stream metadata without a
circular import.
"""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fmt_time(sec: float | None) -> str:
    """Format *sec* seconds as ``MM:SS`` or ``HH:MM:SS``."""
    if not sec:
        return "00:00"
    m, s = divmod(int(sec), 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _thin_progress_bar(position: float, duration: float, width: int) -> str:
    """Return a low-height colored progress bar."""
    bar_width = max(10, min(40, width))
    ratio = 0
    if duration > 0:
        ratio = max(0, min(1, position / duration))
    filled = int(ratio * bar_width)
    filled_char = "\u2501"
    empty_char = "\u2500"
    return (
        f"{_style('player.progress')}{filled_char * filled}\033[0m"
        f"{_style('player.progress_empty')}{empty_char * (bar_width - filled)}\033[0m"
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def update_stream_info(info: dict) -> None:
    """Store stream metadata (mirror name, quality, preferred flag) for display."""
    _player_ui_state["stream_info"] = info


def activate(show: dict, current_ep: object, total_eps: int) -> None:
    """Mark the player screen as active and set the episode context.

    Call this before launching the player process.
    """
    _loading_cancel_event.clear()
    _player_ui_state.update({
        "active": True,
        "show": show,
        "current_ep": current_ep,
        "current_ep_label": "",
        "content_title": None,
        "content_secondary": None,
        "content_label": None,
        "content_metadata": None,
        "content_stream": None,
        "total_eps": total_eps,
        "status_lines": [],
        "stream_info": {},
        "mpv_props": None,
        "loading_cancel_requested": False,
        "_cleared_terminal_image": False,
        "_last_poster_key": None,
        "_poster_manager": None,
        "_ui": None,
        # partial-render bookkeeping
        "_cached_w": 0,
        "_cached_h": 0,
        "_row_state": None,
        "_row_bar": None,
        "_row_time": None,
    })
    try:
        from .picker import invalidate_screen_buffer
        invalidate_screen_buffer()
    except Exception:
        pass


_loading_cancel_event: threading.Event = threading.Event()
_loading_quit_event: threading.Event = threading.Event()


def reset_loading_cancel() -> None:
    """Clear any previous loading cancellation request."""
    _loading_cancel_event.clear()
    _loading_quit_event.clear()
    _player_ui_state["loading_cancel_requested"] = False


def request_loading_cancel() -> None:
    """Ask the current loading flow to stop and return to details."""
    _player_ui_state["loading_cancel_requested"] = True
    _loading_cancel_event.set()


def _handle_loading_key(key: str) -> bool:
    if key in ("q", "Q", "ESC"):
        _logger.debug("Player loading cancel requested key=%r", key)
        request_loading_cancel()
        return True
    return False


def loading_cancel_requested() -> bool:
    """Inspect cancellation state only; input belongs to the active UI owner."""
    if _loading_quit_event.is_set():
        raise KeyboardInterrupt
    requested = bool(_player_ui_state.get("loading_cancel_requested")) or _loading_cancel_event.is_set()
    if requested:
        _logger.debug("Player loading cancel flag observed")
    return requested


def _loading_attempt(state: dict) -> tuple[object, object]:
    return state.get("loading_provider_name", ""), state.get("loading_start_time")


def _loading_message(state: dict) -> str:
    provider = state.get("loading_provider_name", "")
    provider_text = f" from {provider}" if provider else ""
    return f"Loading stream{provider_text}..."


def _loading_cancel_hint(snapshot: LoadingSnapshot | None) -> str:
    from .actions import ActionAvailability

    if snapshot is None:
        return "q/Esc cancel and return to details"
    back = next((item for item in snapshot.actions.items
                 if item.action.id == "back" and item.availability is ActionAvailability.AVAILABLE), None)
    if back is not None:
        return f"{'/'.join(back.key_labels)} cancel and return to details"
    return "Ctrl+C stops Anyplay"


def _loading_status_line(state: dict, snapshot: LoadingSnapshot | None = None) -> str:
    """Render the current pump's snapshot without retaining task state."""
    message = _loading_message(state)
    started = state.get("loading_start_time")
    elapsed = f" ({int(time.time() - started)}s)" if started else ""
    if snapshot is not None:
        message = snapshot.message
        elapsed = f" ({int(snapshot.elapsed)}s)" if started else ""
    try:
        from .display import _spinner_style
        indicator = spinner_frame(_spinner_style)
    except Exception:
        indicator = spinner_frame()
    return f"{_style('player.status')}{indicator} {message}{elapsed}\033[0m"


@contextmanager
def playback_input_scope() -> Iterator[bool]:
    from ..context import FLAGS
    from .terminal_runtime import borrow_terminal
    from .transition import PreparationCancelled

    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Player handoff requires the main UI thread")
    if loading_cancel_requested():
        raise PreparationCancelled
    if getattr(FLAGS, "plain_mode", False) or not sys.stdin.isatty() or not sys.stdout.isatty():
        yield False
        return
    with borrow_terminal() as runtime:
        yield runtime is not None


@contextmanager
def prompt_input_scope() -> Iterator[None]:
    from .terminal_runtime import current_runtime

    with playback_input_scope() as managed:
        if not managed:
            yield
            return
        check_loading_handoff_input()
        runtime = current_runtime()
        if runtime is None:
            raise RuntimeError("Prompt handoff requires the active terminal owner")
        with runtime.line_input():
            yield


def check_loading_handoff_input() -> None:
    """Honor queued loading keys before a caller commits an external action."""
    from .terminal_runtime import current_runtime
    from .transition import PreparationCancelled

    runtime = current_runtime()
    if runtime is None:
        return
    runtime.assert_owner_thread()
    keys = LoadingInput(runtime.fileno(), on_key=_handle_loading_key, cancel_keys=())
    deadline = time.monotonic() + 0.15
    while True:
        action = keys.poll()
        if action == "quit":
            raise KeyboardInterrupt
        if loading_cancel_requested():
            raise PreparationCancelled
        if not keys.has_pending_sequence or time.monotonic() >= deadline:
            return
        time.sleep(0.01)


def run_loading_work(
    prepare: Callable[[], T], *, poster_manager=None, ui=None,
    task: LoadingTaskSpec | None = None,
) -> T:
    """Borrow the shared UI pump for one blocking player preparation step."""
    from ..context import FLAGS
    from .actions import ResolvedAction
    from .display import is_alt_screen_active
    from .player_preparation import run_player_preparation
    from .terminal_runtime import borrow_terminal
    from .transition import PreparationCancelled
    from .view_model import ViewAction

    if task is not None:
        if not isinstance(task, LoadingTaskSpec):
            raise TypeError("Player preparation task requires LoadingTaskSpec")
        if task.placement is not LoadingPlacement.PLAYER_STATUS or task.interaction is not LoadingInteraction.BLOCKING or task.transition:
            raise ValueError("Player preparation requires a blocking player status task")
    if getattr(FLAGS, "plain_mode", False) or not sys.stdin.isatty() or not sys.stdout.isatty():
        return prepare()
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Player preparation requires the main UI thread")

    if loading_cancel_requested():
        raise PreparationCancelled
    state = _player_ui_state
    identity = _loading_attempt(state)
    started = state.get("loading_start_time")
    elapsed_offset = max(0.0, time.time() - started) if started else 0.0

    def active() -> bool:
        return bool(
            state is _player_ui_state and state.get("active") and not state.get("mpv_props")
            and _loading_attempt(state) == identity and is_alt_screen_active()
        )

    def paint(snapshot: LoadingSnapshot) -> None:
        render(
            poster_manager=poster_manager, ui=ui,
            loading_snapshot=replace(snapshot, elapsed=snapshot.elapsed + elapsed_offset),
        )

    def report(message: str, color: str) -> None:
        _store_status(state, message, color)

    spec = task if task is not None else LoadingTaskSpec(
        "episode-data", LoadingOwner("player", 0), _loading_message(state),
        LoadingInteraction.BLOCKING, LoadingPlacement.PLAYER_STATUS,
        ActionBindings((ResolvedAction(ViewAction("back", "Cancel", ("q", "Q", "ESC"))),)),
        delay=0,
    )
    try:
        with borrow_terminal() as runtime:
            if runtime is None:
                result = prepare()
            else:
                result = run_player_preparation(
                    spec, lambda status: prepare(), fd=runtime.fileno(),
                    render=paint, report=report, active=active,
                )
    except PreparationCancelled:
        request_loading_cancel()
        raise
    return result


def deactivate(close_alt: bool = False) -> None:
    """Tear down the player overlay.

    Parameters
    ----------
    close_alt:
        If ``True``, also restore the normal terminal screen (leave
        alt-screen mode).  Pass ``True`` when fully leaving the player,
        ``False`` when transitioning to the action menu.
    """
    try:
        from .picker import invalidate_screen_buffer
        invalidate_screen_buffer()
    except Exception:
        pass
    clear_images = ""
    try:
        clear_images = terminal_images.clear_now()
    except Exception:
        pass
    from ..context import FLAGS
    if close_alt:
        from .display import restore_terminal
        if clear_images:
            _safe_stdout_write(clear_images)
        restore_terminal()
        _player_ui_state["active"] = False
        return
    if getattr(FLAGS, "plain_mode", False) or not sys.stdin.isatty():
        _player_ui_state["active"] = False
        return
    _safe_stdout_write(clear_images + "\033[2J\033[H\033[?25l")
    _player_ui_state["active"] = False


def add_status_line(message: str, color: str | None = None) -> bool:
    """Retain intentional player progress; only the UI owner may redraw."""
    s = _player_ui_state
    if not s["active"]:
        return False
    from ..context import FLAGS
    if getattr(FLAGS, "plain_mode", False):
        return False
    _store_status(s, message, color or _style("player.log"))
    if threading.current_thread() is threading.main_thread():
        render()
    return True


def _store_status(state: dict, message: str, color: str) -> None:
    clean = sanitize_terminal_text(message).strip()
    if clean:
        state["status_lines"].append(f"{color}{clean}\033[0m")
        del state["status_lines"][:-8]


def get_player_poster(show: dict | None, ui: UiState | None = None) -> str:
    """Return the poster string for *show*, updating the hover state if *ui* is given."""
    if not show:
        return ""
    if ui is not None:
        ui.hovered_show_id = show.get("_id") or show.get("id")
    return ""  # Poster fetching is handled by PosterManager in app.py


def _playback_episode_summary(show: dict | None, player_state: dict, ttype: str = "sub") -> str:
    if not isinstance(show, dict):
        return ""

    fmt = str(show.get("format") or show.get("type") or "").upper()
    total = _positive_int(show.get("episodeCount"))

    # Hide episode count for movies or single-episode titles
    if fmt == "MOVIE" or total == 1:
        return ""

    available = None
    try:
        available = int((show.get("availableEpisodes") or {}).get(ttype))
    except (TypeError, ValueError):
        available = None
    if available is None:
        next_ep = _positive_int(show.get("_next_airing_ep"))
        if next_ep:
            available = max(0, next_ep - 1)
    if available is None:
        available = _positive_int(player_state.get("total_eps"))

    if available is not None:
        return f"Episodes {available}/{total if total else '?'}"
    if total:
        return f"Total {total}"
    return ""


def _player_shortcuts(show, state, width):
    groups = [("Q", "Quit"), ("M", "Quality/Mirrors")]
    if show.get("_provider") == "animethemes":
        if state.get("versions_available"):
            groups.append(("V", "Versions"))
        groups.append(("R", f"Repeat: {state.get('repeat_mode') or 'Off'}"))
        if state.get("audio_only"):
            groups.extend([("Space", "Pause"), ("Left/Right", "Seek 5s")])
    groups.append(("Shift+Left/Right", "Previous/Next"))
    rows = [[]]
    used = 0
    for key, label in groups:
        length = len(key) + len(label) + 1
        if rows[-1] and used + length + 3 > max(1, width - 4):
            rows.append([])
            used = 0
        rows[-1].append((key, label))
        used += length + 3
    return rows


def render(
    poster_manager: PosterManager | None = None,
    ui: UiState | None = None,
    enter_alt_screen_fn=None,
    *,
    loading_snapshot: LoadingSnapshot | None = None,
) -> None:
    """Render (or refresh) the player overlay on the terminal.

    Parameters
    ----------
    poster_manager:
        The app's :class:`~media_cli.ui.poster.PosterManager` instance.
        If supplied, the poster is fetched and rendered.
    ui:
        Current :class:`~media_cli.context.UiState`; used to update
        ``hovered_show_id`` for the poster manager.
    enter_alt_screen_fn:
        Callable that switches to the alternate terminal screen.  If
        ``None``, the switch is skipped (caller is responsible).
    """
    s = _player_ui_state
    if not s["active"]:
        return

    from ..context import FLAGS
    if getattr(FLAGS, "plain_mode", False) or not sys.stdin.isatty():
        return

    # Fall back to cached poster_manager / ui if caller didn't pass them
    if poster_manager is None:
        poster_manager = s.get("_poster_manager")
    else:
        s["_poster_manager"] = poster_manager
    if ui is None:
        ui = s.get("_ui")
    else:
        s["_ui"] = ui

    if enter_alt_screen_fn is not None:
        enter_alt_screen_fn()

    try:
        w, h = _content_size(sys.stdin.fileno())
    except Exception:
        w, h = 80, 24

    show = s["show"]
    from ..domain.titles import get_summary_titles
    summary_title, summary_alternate = get_summary_titles(show) if show else ("Unknown", "")
    title = s.get("content_title") or summary_title
    alt_title = (s["content_secondary"] if s.get("content_secondary") is not None
                 else get_display_titles(show, title) if s.get("content_title") else summary_alternate)

    # Target episode: e.g. "EP 1" or "EP 1/12"
    target_ep = s.get("current_ep_label") or str(s.get("current_ep", "") or "")
    from ..domain.episodes import clean_episode_identifier, episode_index_for_id
    clean_target_ep = clean_episode_identifier(target_ep) if target_ep else ""
    total = _positive_int(show.get("episodeCount")) if isinstance(show, dict) else None
    if clean_target_ep and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", clean_target_ep) and isinstance(show, dict):
        position = episode_index_for_id(show.get("_episode_ids") or [], target_ep,
                                        labels=show.get("_episode_labels"))
        if position is not None:
            clean_target_ep = str(position + 1)
        elif total == 1:
            clean_target_ep = "1"

    if clean_target_ep:
        target_ep_str = f"EP {clean_target_ep}/{total}" if total else f"EP {clean_target_ep}"
    else:
        target_ep_str = f"EP {total}" if total else ""
    if s.get("content_label"):
        target_ep_str = str(s["content_label"])

    ttype = s.get("ttype") or (getattr(ui, "ui_ttype_ctx", None) if ui else None) or "sub"

    meta_parts = []
    if isinstance(show, dict):
        status_lbl = anilist_list_status_label(show) or anime_status_label(show)
        if status_lbl:
            meta_parts.append(status_lbl)

    anime_type = str(show.get("type") or show.get("format") or "").upper() if isinstance(show, dict) else ""
    if anime_type and anime_type != "UNKNOWN":
        meta_parts.append(anime_type)

    if ttype:
        meta_parts.append(str(ttype).upper())

    if target_ep_str:
        meta_parts.append(f"{_style('player.episode')}{target_ep_str}{_style('player.metadata')}")

    if isinstance(show, dict):
        from ..domain.metadata import format_available_episodes
        avail_str = format_available_episodes(show, ttype)
        if avail_str:
            meta_parts.append(avail_str)

    if isinstance(show, dict):
        years = show_years(show)
        if years:
            meta_parts.append(years)
        score = show.get("score")
        if score:
            meta_parts.append(f"★ {score}")

    meta_line = " \u2022 ".join(meta_parts)
    if s.get("content_metadata") is not None:
        meta_line = s["content_metadata"]
    next_air = format_next_airing(show) if isinstance(show, dict) else ""
    next_air_line = f"{_style('player.airing')}{next_air}\033[0m" if next_air else ""

    si = s.get("stream_info", {})
    mirror = si.get("mirror")
    stream_str = ""
    if mirror and str(mirror).casefold() != "unknown":
        pref_star = f" \u2022 {_style('player.preferred')}Preferred \u2605" if si.get("is_pref") else ""
        stream_str = f"{mirror}{pref_star}\033[0m"

    props = s.get("mpv_props")
    is_playing = props is not None

    # ── Check for terminal resize — invalidates cached row positions ──
    try:
        w, h = _content_size(sys.stdin.fileno())
    except Exception:
        w, h = 80, 24
    geometry = layout_signature()
    resized = (w != s.get("_cached_w") or h != s.get("_cached_h")
               or geometry != s.get("_cached_geometry")
               or is_playing != s.get("_cached_playing"))
    if resized:
        s["_row_state"] = None  # force full render
    compact = h < 24

    # --- Poster ---
    poster_raw = ""
    if h >= 32 and w >= 40 and poster_manager is not None and show and getattr(poster_manager, "enabled", lambda: True)():
        if ui is not None:
            ui.hovered_show_id = show.get("_id") or show.get("id")
            ui.hovered_show_obj = show
        poster_raw = poster_manager.get(show) or ""

    from .cover_summary import summary_indent, cover_summary
    indent = summary_indent(w, bool(poster_raw))
    summary_width = w - indent
    native_poster = poster_raw if _poster_uses_native_protocol(poster_raw) else ""
    poster_key = (
        hashlib.sha256(poster_raw.encode("utf-8", errors="ignore")).hexdigest()
        if poster_raw
        else None
    )
    poster_changed = resized or poster_key != s.get("_last_poster_key")

    from .screen_chrome import detail_header, shortcut_footer, place_footer
    chrome = detail_header("Playing", show, w)
    s["_download_indicator"] = _download_indicator()
    footer = []
    if is_playing:
        shortcut_lines = _player_shortcuts(show, s, w)
        # Small windows retain progress and the primary controls first.
        if h < 16:
            shortcut_lines = [[("Q", "Quit"), ("M", "Mirrors")]]
        footer = shortcut_footer(w, shortcut_lines[0])
        for row in shortcut_lines[1:]:
            footer.append(shortcut_footer(w, row)[1])
    else:
        hint_key, _, hint_label = _loading_cancel_hint(loading_snapshot).partition(' ')
        footer = shortcut_footer(w, [(hint_key, hint_label)])
    content = []

    try:
        from ..core.storage import is_incognito as is_incognito_fn  # lazy import to avoid circular
        if is_incognito_fn():
            content.append("")
            content.append(f"{_style('player.incognito')}INCOGNITO{RESET}")
    except Exception:
        pass

    # ── Unified Header ──
    if not compact and not indent:
        content.append("")
    for tl in _wrap_title(title, max(1, summary_width - 4), 1 if compact else 2).splitlines():
        content.append(f"{TITLE_COLOR}{tl}{RESET}")
    if not compact:
        alt_title = alt_title if alt_title and alt_title.casefold() != title.casefold() else "No alternative title"
        for atl in _wrap_title(alt_title, summary_width - 4, 2).splitlines():
            content.append(f'{_style("summary.alternate")}{atl}\033[0m')
    if not compact:
        from .cover_summary import summary_heading
        content.append("")
    if meta_line and h >= 14:
        if s.get("content_metadata") is None:
            from .cover_summary import metadata_lines
            content.extend(metadata_lines(show, ttype, width=max(1, summary_width - 1)))
        else:
            content.append(f"{TEXT_COLOR}{meta_line}\033[0m")
    if next_air_line and not compact:
        content.append(next_air_line)
    if indent:
        from ..domain.metadata import genre_text as summary_genres
        genres_line = summary_genres(show)
        if genres_line != 'No genres available':
            if not compact:
                content.append('')
            content.extend(f'{_style("library.genre")}{line}{RESET}' for line in
                           _wrap_title(genres_line, max(1, summary_width - 4), 2).splitlines())

    summary_end = len(content)

    if is_playing:
        pt_sec = props.get("playback-time", 0) or 0
        dur_sec = props.get("duration", 0) or 0
        rem_sec = dur_sec - pt_sec if dur_sec > 0 else 0

        bar = _thin_progress_bar(pt_sec, dur_sec, w - 4)
        time_line = f"{_fmt_time(pt_sec)} / {_fmt_time(dur_sec)}"
        if dur_sec > 0:
            time_line += f"  •  -{_fmt_time(rem_sec)}"

        from .cover_summary import summary_heading
        if not compact:
            content.append("")
            content.append(summary_heading("Currently"))
        _idx_state = len(content)
        s["_playback_stream"] = stream_str
        playback_rows = _playback_lines(s, props, w)
        content.extend(_paint_playback_line(line) for line in playback_rows)
        s["_playback_line_count"] = len(playback_rows)
        _idx_bar = len(content)
        content.append(bar)
        _idx_time = len(content)
        content.append(f"{TEXT_COLOR}{time_line}\033[0m")
        poster_rows = max(0, POSTER_HEIGHT - summary_end) if indent else POSTER_HEIGHT if poster_raw else 0
        # Shared chrome owns the bottom rows; descriptions use the remaining space.
        detail_budget = max(0, h - len(chrome) - len(footer) - poster_rows - len(content) - 1)
        detail_lines = []
        genres = show.get("genres") if isinstance(show, dict) else None
        if not genres and isinstance(show, dict):
            genres = show.get("_provider_genres")
        if isinstance(genres, list):
            genre_text = ", ".join(str(item) for item in genres[:5] if item)
        else:
            genre_text = str(genres or "").strip()
        if genre_text and detail_budget >= 3 and not indent:
            from .cover_summary import summary_heading
            detail_lines.append(summary_heading("genres"))
            detail_lines.append(f"{TEXT_COLOR}" + genre_text.replace(", ", " • ") + "\033[0m")
        description = str(show.get("description") or "").strip() if isinstance(show, dict) else ""
        from .responsive_metadata import _optional
        from .cover_summary import full_air_dates
        detailed = []
        dates = full_air_dates(show)
        if dates:
            detailed.append("Aired " + dates)
        detailed.extend(value for value in _optional(show) if not value.endswith("m/ep"))
        from .cover_summary import detail_field_line
        detailed_rows = [detail_field_line(line) for value in detailed
                         for line in _wrap_title(value, max(1, w - 4), 99).splitlines()]
        if len(detailed_rows) + 5 > detail_budget - len(detail_lines):
            detailed_rows = []
        if description:
            import html
            description = html.unescape(description)
            description = re.sub(r"<[^>]+>", " ", description)
            description = re.sub(r"\s+", " ", description).strip()

            max_desc_lines = detail_budget - len(detail_lines) - (2 if detail_lines else 1) - 1 - (len(detailed_rows) + 1 if detailed_rows else 0)

            if max_desc_lines > 0:
                if detail_lines:
                    detail_lines.append("")
                detail_lines.append(summary_heading("Description"))
                detail_lines.extend(
                    f"{TEXT_COLOR}{line}\033[0m"
                    for line in _wrap_title(description, max(1, w - 4), max_desc_lines).splitlines()
                )
        if detailed_rows:
            if detail_lines:
                detail_lines.append("")
            detail_lines.extend(detailed_rows)
        if detail_lines:
            content.append("")
            content.extend(detail_lines)
    else:
        content.append("")
        content.append(f"{SECTION_LABEL}Status{RESET}")

        content.append(_loading_status_line(s, loading_snapshot))
        content.append("")
        log_budget = max(0, h - len(chrome) - len(footer) - (max(0, POSTER_HEIGHT - summary_end) if indent else POSTER_HEIGHT if poster_raw else 0) - len(content))
        if log_budget:
            content.extend(s["status_lines"][-log_budget:])

    if is_playing and h < 12:
        chrome = chrome[:2]
        content = content[_idx_state:_idx_time + 1]
        _idx_state, _idx_bar, _idx_time = 0, 1, 2
    elif not is_playing and h < 12:
        chrome = chrome[:2]
        content = [_loading_status_line(s, loading_snapshot)]

    if indent:
        summary = content[:summary_end]
        rest = content[summary_end:]
    else:
        summary, rest = content, []
    block, summary_row, summary_column = cover_summary(
        summary, poster_raw, w, indent=indent,
        cover_lines=_poster_symbol_lines(poster_raw, POSTER_HEIGHT, w) if poster_raw else [],
    )
    out = list(chrome) + ["\033[2K" + _fit_terminal_line(line, w) for line in block + rest]

    if footer:
        out = ["\033[2K" + line for line in place_footer(out, h, footer)]

    if out:
        clear_images = ""
        if not s.get("_cleared_terminal_image") or poster_changed:
            clear_images = terminal_images.replace_for_frame(has_image=bool(native_poster))
            s["_cleared_terminal_image"] = True
        s["_last_poster_key"] = poster_key
        overlay = f"\033[{len(chrome) + 1};1H{native_poster}" if native_poster and poster_changed else ""
        _safe_stdout_write(
            clear_images + ("\033[H\033[2J" if resized else "\033[H") + positioned_lines(out) + "\033[J"
            + overlay + "\033[1;1H\033[?25l"
        )

    # ── Cache terminal size and dynamic row positions for partial render ──
    s["_cached_w"] = w
    s["_cached_h"] = h
    s["_cached_geometry"] = geometry
    s["_cached_playing"] = is_playing
    s["_summary_column"] = 0
    s["_summary_width"] = w
    if indent:
        content_start = len(chrome) + len(block) - summary_end + 1
    else:
        content_start = len(chrome) + summary_row + 1
    if is_playing and content_start + _idx_time <= h - len(footer):
        s["_row_state"] = content_start + _idx_state
        s["_row_bar"]   = content_start + _idx_bar
        s["_row_time"]  = content_start + _idx_time
    else:
        s["_row_state"] = None
        s["_row_bar"]   = None
        s["_row_time"]  = None


def _paint_playback_line(line):
    """Accent only the actual playback state; episode/stream text stays neutral."""
    for status in ('Playing', 'Paused'):
        if line == status or line.startswith(status + ' ·'):
            return _style('player.status') + status + RESET + TEXT_COLOR + line[len(status):] + RESET
    return TEXT_COLOR + line + RESET


def _playback_lines(state, props, width):
    """Keep live status and episode/stream identity together at every width."""
    from ..domain.episodes import episode_label
    from ..core.terminal import strip_ansi, sanitize_terminal_text
    status = strip_ansi(_playback_status_text(props, audio_only=bool(state.get("audio_only"))))
    # The neutral status text leaves emphasis to the progress fill.
    status = status.removeprefix("▶ ").removeprefix("⏸ ")
    label = episode_label(state.get("current_ep_label") or str(state.get("current_ep", "")))
    stream = state.get("content_stream")
    if stream is None:
        stream = state.get("_playback_stream", "")
    detail = " · ".join(str(value) for value in (label, stream) if value)
    text = sanitize_terminal_text(status + (" · " + detail if detail else ""))
    return _wrap_title(text, max(1, width - 4), 99).splitlines()


def _playback_status_text(props: dict, *, audio_only=False) -> str:
    if props.get('_mirror_wait_message'):
        return props['_mirror_wait_message']
    elapsed = props.get("_startup_elapsed")
    if elapsed is not None:
        return startup_loading_status(elapsed, audio_only=audio_only)
    return "\u23f8 Paused" if props.get("pause") else "\u25b6 Playing"


def update_mpv_props(props: dict | None) -> None:
    """Store the latest mpv property snapshot and trigger a redraw.

    Called from the ``MpvIpc`` redraw callback.
    """
    s = _player_ui_state
    s["mpv_props"] = props
    if _download_indicator() != s.get("_download_indicator", ""):
        render()
        return

    # ── Attempt a cheap partial render first ──────────────────────────
    row_state = s.get("_row_state")
    row_bar   = s.get("_row_bar")
    row_time  = s.get("_row_time")
    w         = s.get("_cached_w", 0)

    if props is not None and row_state and row_bar and row_time and w:
        # Check terminal hasn't been resized since the last full render
        try:
            cur_w, cur_h = _content_size(sys.stdin.fileno())
        except Exception:
            cur_w, cur_h = w, s.get("_cached_h", 0)

        if (cur_w == w and cur_h == s.get("_cached_h", 0)
                and layout_signature() == s.get("_cached_geometry")):
            playback_rows = _playback_lines(s, props, w)
            if len(playback_rows) != s.get("_playback_line_count", 1):
                render()
                return
            pt_sec  = props.get("playback-time", 0) or 0
            dur_sec = props.get("duration", 0) or 0
            rem_sec = dur_sec - pt_sec if dur_sec > 0 else 0
            text_width = s.get("_summary_width", w)
            column = s.get("_summary_column", 0) + 1
            clear = "\033[K" if column > 1 else "\033[2K"
            bar = _thin_progress_bar(pt_sec, dur_sec, text_width - 4)
            time_line = f"{_fmt_time(pt_sec)} / {_fmt_time(dur_sec)}"
            if dur_sec > 0:
                time_line += f"  \u2022  -{_fmt_time(rem_sec)}"

            status_output = "".join(
                f"\033[{row_state + index};{column}H{clear}{_fit_terminal_line(_paint_playback_line(line), text_width)}\033[0m"
                for index, line in enumerate(playback_rows)
            )
            _safe_stdout_write(
                status_output
                + f"\033[{row_bar};{column}H{clear}{_fit_terminal_line(bar, text_width)}"
                f"\033[{row_time};{column}H{clear}{_style('player.time')}{_fit_terminal_line(time_line, text_width)}\033[0m"
                "\033[?25l"
            )
            return

    # Fall back to full render (resize, first tick, or no cached rows)
    render()


def _download_indicator():
    from .screen_chrome import download_indicator
    return download_indicator()
