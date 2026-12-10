"""Full-screen info overlay for a single anime title.

Shows all available metadata for the selected show.  Works from any
picker (search, history, AniList lists) or from the action/episode menus.

Usage::

    from .info_screen import show_info_screen
    show_info_screen(show_dict, poster_manager=pm, ui=ui_state)

Press any key to return; arrow keys scroll when the content overflows.
"""

from __future__ import annotations

from .viewport import content_size as _content_size, positioned_lines, layout_signature
import re
import select
import sys
from copy import deepcopy
from typing import TYPE_CHECKING

from ..core.terminal import fit_terminal_line as _fit
from ..domain.metadata import positive_int as _positive_int, resolved_media_status, genre_text, format_rating, format_next_airing
from ..domain.titles import wrap_title as _wrap_title
from ..state.theme import MINT_SCREEN_THEME
from .terminal_runtime import borrow_terminal, terminal_application
from .transition import PreparationCancelled

if TYPE_CHECKING:
    from ..context import UiState
    from .poster import PosterManager

def _style(role):
    return MINT_SCREEN_THEME.prefix(MINT_SCREEN_THEME.resolve_style(role))


RESET = "\033[0m"
BOLD = "\033[1m"
DIM = _style("muted")
LABEL = _style("screen.column")
WHITE = _style("primary")
MUTED = _style("player.text")
CYAN = _style("prompt")
HINT = _style("muted")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _read_key(fd: int) -> str:
    """Read one key from *fd* and return a name string."""
    from .picker_render import get_key
    key = get_key(fd)
    if key == 'CTRL_C':
        raise KeyboardInterrupt
    if key == 'TERMINAL_REPORT':
        return key
    return key if key in {'UP', 'DOWN', 'ESC', 'ENTER', 'CTRL_O'} else 'OTHER'


def _input_ready(fd: int) -> bool:
    return bool(select.select([fd], [], [], 0.1)[0])



def _fmt_fuzzy_date(d: dict | str | None) -> str:
    if not d:
        return ""
    if isinstance(d, str):
        return d
    y = d.get("year")
    d.get("month") or d.get("date") and None  # month key
    # support both {year, month, date} and {year, month, day}
    month = d.get("month")
    day   = d.get("date") or d.get("day")
    if not y:
        return ""
    parts = [str(y)]
    if month:
        parts.append(f"{month:02d}")
    if day:
        parts.append(f"{day:02d}")
    return "-".join(parts)


def _clean_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _section(label: str, value: str, w: int, lines: list) -> None:
    """Append a labelled section to *lines* if *value* is non-empty."""
    if not value:
        return
    heading_style = _style("screen.column") if label in {"Aired", "Studio", "Source"} else LABEL
    lines.append(f"{heading_style}{label}{RESET}")
    for dl in _wrap_title(value, w - 2, 99).splitlines():
        lines.append(f"{MUTED}{dl}{RESET}")
    lines.append("")


def _build_content(show: dict, w: int) -> list[str]:
    """Return a list of ANSI-formatted lines for *show*."""
    lines: list[str] = []

    # ── Titles ────────────────────────────────────────────────────────
    from ..domain.titles import get_summary_titles
    romaji, english = get_summary_titles(show)
    native  = show.get("nativeName") or ""
    seen = {str(value).strip().casefold() for value in (romaji, english) if value}
    if native and native.strip().casefold() in seen:
        native = ""
    if native:
        seen.add(native.strip().casefold())
    alts = []
    for value in show.get("altNames") or []:
        if value and str(value).strip().casefold() not in seen:
            seen.add(str(value).strip().casefold())
            alts.append(str(value).strip())

    from .cover_summary import summary_title_prefix
    if romaji:
        for tl in _wrap_title(romaji, w - 2, 2).splitlines():
            lines.append(f"{summary_title_prefix()}{tl}{RESET}")
    if not english or english.casefold() == romaji.casefold():
        english = "No alternative title"
    if english:
        for tl in _wrap_title(english, w - 2, 99).splitlines():
            lines.append(f'{_style("summary.alternate")}{tl}{RESET}')
    lines.append("")

    from .cover_summary import metadata_lines
    lines.extend(metadata_lines(show, width=max(1, w - 2)))
    genres = genre_text(show)
    if genres != "No genres available":
        lines.append("")
        lines.extend(f'{_style("library.genre")}{line}{RESET}' for line in _wrap_title(genres, w - 2, 99).splitlines())
    lines.append("")
    total_eps = _positive_int(show.get("episodeCount")) or _positive_int(show.get("episodes"))
    # ── AniList tracking ──────────────────────────────────────────────
    al_list     = show.get("_anilist_list") or ""
    try:
        al_progress = int(show['_anilist_progress'])
        if al_progress < 0:
            al_progress = None
    except (KeyError, TypeError, ValueError, OverflowError):
        al_progress = None
    if al_list:
        status_label = al_list.replace("_", " ").title()
        status_str = status_label
        if al_progress is not None:
            total_str = f"/{total_eps}" if total_eps else ""
            status_str += f" • {al_progress}{total_str} eps"
        _section("AniList Status", status_str, w, lines)

    # ── Next airing ───────────────────────────────────────────────────
    next_airing = format_next_airing(show)
    if next_airing:
        _section("Next Episode", next_airing.removeprefix('Next '), w, lines)

    # ── Description ───────────────────────────────────────────────────
    desc = _clean_html(str(show.get("description") or "").strip())
    if desc:
        lines.append(f"{LABEL}Description{RESET}")
        for dl in _wrap_title(desc, w - 2, 99).splitlines():
            lines.append(f"{MUTED}{dl}{RESET}")
        lines.append("")

    # ── Dates ─────────────────────────────────────────────────────────
    from .cover_summary import full_air_dates
    _section("Aired", full_air_dates(show), w, lines)

    from .responsive_metadata import _optional
    for value in _optional(show):
        if not value.endswith('m/ep'):
            label, _, text = value.partition(' ')
            _section(label, text, w, lines)

    # ── Native & Synonyms (Moved to bottom) ───────────────────────────
    if (native and native != romaji) or alts:
        lines.append(f"{LABEL}Alternative Titles{RESET}")
        if native and native != romaji:
            for tl in _wrap_title(f"Native: {native}", w - 2, 99).splitlines():
                lines.append(f"{MUTED}{tl}{RESET}")
        if alts:
            for tl in _wrap_title(f"Synonyms: {', '.join(alts)}", w - 2, 99).splitlines():
                lines.append(f"{MUTED}{tl}{RESET}")
        lines.append("")


    return lines



# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

@terminal_application
def show_info_screen(
    show: dict | None,
    *,
    poster_manager: PosterManager | None = None,
    ui: UiState | None = None,
) -> None:
    if not show:
        return

    if (not show.get("description") or not show.get("genres")) and not show.get("_enrichment_attempted"):
        try:
            from ..core.enrichment import enrich_show_if_missing
            from .display import with_loading

            enriched = deepcopy(show)
            with_loading("Loading info...", enrich_show_if_missing, enriched)
        except PreparationCancelled:
            return
        except Exception:
            pass
        else:
            show.update(enriched)

    with borrow_terminal() as runtime:
        if runtime is None:
            return
        runtime.assert_owner_thread()
        _show_info_screen(show, runtime.fileno(), poster_manager=poster_manager, ui=ui)


def _show_info_screen(
    show: dict,
    tty_fd: int,
    *,
    poster_manager: PosterManager | None,
    ui: UiState | None,
) -> None:
    from . import terminal_images

    first_frame_pending = True
    can_scroll = False
    last_geometry = None
    try:
        scroll = 0

        # fetch poster once (may be empty string if unavailable)
        if poster_manager is not None and ui is not None:
            ui.hovered_show_id  = show.get("_id") or show.get("id")
            ui.hovered_show_obj = show
        poster_raw = (poster_manager.get(show) if poster_manager else None) or ""

        from .covers import (
            POSTER_HEIGHT,
        )
        from .covers import (
            poster_symbol_lines as _poster_symbol_lines,
        )
        from .covers import (
            poster_uses_native_protocol as _poster_uses_native_protocol,
        )

        def _render(scroll_offset: int = 0) -> int:
            try:
                w, h = _content_size(tty_fd)
            except Exception:
                w, h = 80, 24

            nonlocal poster_raw, first_frame_pending, can_scroll, last_geometry
            # Refresh poster in case it just finished downloading
            if poster_manager and not poster_raw:
                poster_raw = poster_manager.get(show) or ""

            geometry = layout_signature(tty_fd)
            resized = geometry != last_geometry
            last_geometry = geometry
            visible_poster = poster_raw if h >= 24 and w >= 40 else ""
            native = visible_poster if _poster_uses_native_protocol(visible_poster) else ""
            from .cover_summary import summary_indent, cover_summary
            indent = summary_indent(w, bool(visible_poster))
            content = _build_content(show, w)
            from .cover_summary import metadata_lines
            def split_summary(lines):
                boundary = next((i for i, line in enumerate(lines) if line in {LABEL + name + RESET for name in ("AniList Status", "Next Episode", "Description", "Aired", "Studio", "Source", "Alternative Titles")}), len(lines))
                return lines[:boundary], lines[boundary:]
            from .screen_chrome import detail_header, shortcut_footer, place_footer
            out = detail_header("Info", show, w)
            if indent:
                narrow = _build_content(show, w - indent)
                summary, _ = split_summary(narrow)
                _, content = split_summary(content)
                block, _, _ = cover_summary(summary, visible_poster, w, indent=indent)
                out.extend("\033[2K" + line for line in block)
                out.append("\033[2K")
            elif visible_poster:
                block, _, _ = cover_summary([], visible_poster, w)
                out.extend("\033[2K" + line for line in block)
                out.append("\033[2K")

            # scrollable content
            visible_h = max(1, h - len(out) - 2)
            total_lines = len(content)
            max_scroll  = max(0, total_lines - visible_h)
            clamped     = max(0, min(scroll_offset, max_scroll))

            visible = content[clamped: clamped + visible_h]
            for line in visible:
                out.append(f"\033[2K{_fit(line, w)}")

            can_scroll = max_scroll > 0
            # footer hint
            scroll_hint = f"  {clamped + 1}-{min(clamped + visible_h, total_lines)}/{total_lines}" \
                          if total_lines > visible_h else ""
            shortcuts = [("↑↓", "scroll"), ("Esc", "back")] if can_scroll else [("Esc", "back")]
            footer = shortcut_footer(w, shortcuts)
            if scroll_hint:
                footer[1] = _fit(footer[1] + HINT + scroll_hint + RESET, w)
            out = ["\033[2K" + line for line in place_footer(out, h, footer)]

            clear_sig = terminal_images.replace_for_frame(has_image=bool(native))
            overlay   = f"\033[3;1H{native}" if native else ""
            from .terminal_output import write_terminal
            write_terminal(
                clear_sig + ("\033[2J" if first_frame_pending or resized else "")
                + "\033[H" + positioned_lines(out)
                + overlay + "\033[?25l"
            )
            sys.stdout.flush()
            first_frame_pending = False
            return clamped

        scroll = _render(scroll)

        while True:
            redraw = layout_signature(tty_fd) != last_geometry
            # Cover completion and resize must repaint even while paused on Info.
            if poster_manager is not None and not poster_raw:
                ready = poster_manager.get(show)
                if ready:
                    poster_raw = ready
                    redraw = True
            if redraw:
                scroll = _render(scroll)
            if not _input_ready(tty_fd):
                continue
            key = _read_key(tty_fd)
            if key == "TERMINAL_REPORT":
                continue
            if can_scroll and key == "DOWN":
                scroll += 1
                scroll = _render(scroll)
            elif can_scroll and key == "UP":
                scroll = max(0, scroll - 1)
                scroll = _render(scroll)
            else:
                break

    finally:
        try:
            from .picker import invalidate_screen_buffer
            invalidate_screen_buffer()
        except Exception:
            pass
        # Clear any native-protocol image we drew before returning to the picker,
        # so the picker can render its own image on the next redraw.
        from .terminal_output import write_terminal
        from .display import is_alt_screen_active
        cursor = "\033[?25l" if is_alt_screen_active() else "\033[?25h"
        write_terminal(terminal_images.clear_now() + cursor)
        sys.stdout.flush()
