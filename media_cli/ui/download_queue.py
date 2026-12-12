"""Lightweight two-line transfer queue. No system metrics or download ownership."""

from .table_layout import COLUMN_GAP, DATA_ROW, HEADER_ROW, column_gap, content_width, table_padding

import os
import re
import textwrap
from dataclasses import dataclass

from ..core.terminal import display_width, sanitize_terminal_text, truncate_display
from ..state.theme import MINT_SCREEN_THEME
from ..torrents.ranking import decimal_size
from .styled_text import StyledText, TextRun, fit_styled_text

SUMMARY_TAB_GAP = 12
TABS = ("active", "completed", "failed", "all")
ACTIVE = {"downloading", "resolving", "queued", "paused"}
DONE = {"completed", "skipped"}
FAILED = {"failed", "cancelled"}


def text(value, role="secondary"):
    return StyledText((TextRun(sanitize_terminal_text(value), role),))


def spans(*parts):
    return StyledText(tuple(TextRun(value, role) for value, role in parts))


def duration(seconds):
    if seconds < 60:
        return f"{max(1, int(seconds))}s"
    if seconds < 3600:
        return f"{int(seconds) // 60}m"
    return f"{int(seconds) // 3600}h {(int(seconds) % 3600) // 60}m"


def speed_bytes(value):
    match = re.search(r"([\d.]+)\s*([kmgt]?i?b)", str(value), re.I)
    if not match:
        return 0.0
    factors = {
        "b": 1,
        "kb": 1000,
        "mb": 1000**2,
        "gb": 1000**3,
        "tb": 1000**4,
        "kib": 1024,
        "mib": 1024**2,
        "gib": 1024**3,
        "tib": 1024**4,
    }
    return float(match[1]) * factors.get(match[2].lower(), 1)


@dataclass(frozen=True)
class Transfer:
    id: str
    title: str
    status: str
    done: int
    total: int
    progress: float
    speed: float
    upload: float
    uploaded: int
    torrent: bool
    path: str
    engine: str
    error: str
    logs: tuple[str, ...]
    completed_at: float = 0.0

    @property
    def role(self):
        return (
            "success"
            if self.status in DONE or self.status == "seeding"
            else "library.airing"
            if self.status in {"downloading", "resolving"}
            else "torrent.rose"
            if self.status in FAILED
            else "torrent.amber"
            if self.status == "paused"
            else "muted"
        )


def snapshots(worker, log_id=None):
    if worker is None:
        return ()
    with worker.lock:
        result = []
        for index, item in enumerate(worker.items):
            status = getattr(item.status, "value", str(item.status)).lower()
            path = str(getattr(item, "destination_path", ""))
            torrent = getattr(item, "engine", "") == "libtorrent" or bool(getattr(item, "torrent", {}))
            title = os.path.basename(path) if torrent and path else str(item.title)
            episode = str(getattr(item, "episode", ""))
            if not torrent and episode:
                title += " · " + episode
            result.append(
                Transfer(
                    str(getattr(item, "id", index)),
                    sanitize_terminal_text(title),
                    status,
                    int(getattr(item, "downloaded_bytes", 0)),
                    int(getattr(item, "total_bytes", 0)),
                    float(getattr(item, "progress", 0)),
                    speed_bytes(getattr(item, "speed_str", "")) if status == "downloading" else 0,
                    float(getattr(item, "upload_speed", 0)),
                    int(getattr(item, "uploaded_bytes", 0)),
                    torrent,
                    sanitize_terminal_text(path),
                    str(getattr(item, "engine", "auto")),
                    sanitize_terminal_text(getattr(item, "error", "")),
                    tuple(sanitize_terminal_text(line) for line in list(getattr(item, "logs", ()))[-2000:])
                    if str(getattr(item, "id", index)) == log_id
                    else (),
                    getattr(item, "completed_at", 0),
                )
            )
        return tuple(result)


def filtered(items, tab):
    """Presentation order only; queue ownership and identities stay unchanged."""
    import math
    indexed = list(enumerate(items))
    if tab == "active":
        indexed = [(i, item) for i, item in indexed if item.status in ACTIVE]
    elif tab == "completed":
        indexed = [(i, item) for i, item in indexed if item.status in DONE or item.status == "seeding"]
    elif tab == "failed":
        indexed = [(i, item) for i, item in indexed if item.status in FAILED]
    def order(pair):
        index, item = pair
        if item.status in ACTIVE:
            rank = 0 if item.status in {"downloading", "resolving"} else 1 if item.status == "queued" else 2
            return rank, 0, index
        try:
            stamp = float(item.completed_at or 0)
            stamp = stamp if math.isfinite(stamp) and stamp > 0 else 0
        except (TypeError, ValueError):
            stamp = 0
        return 3, -stamp, -index
    return tuple(item for _i, item in sorted(indexed, key=order))


def queue_shortcuts(width, selected=None):
    """Choose complete hints by priority, without truncating lower-value hints."""
    priority = [("enter", "open"), ("tab", "next"), ("?", "help"), ("esc", "back")]
    if selected:
        if selected.status in ACTIVE:
            priority.append(("p", "resume" if selected.status == "paused" else "pause"))
        elif selected.status in FAILED:
            priority.append(("r", "retry"))
        if selected.status in ACTIVE - {"paused"}:
            priority.append(("s", "cancel"))
        priority.append(("x", "remove"))
    priority.extend((("↑↓", "move"), ("1–4", "tabs"), ("+−", "concurrency"), ("q", "quit")))
    from .screen_chrome import prioritized_shortcuts
    return prioritized_shortcuts(width, priority)


def progress_bar(percent, width):
    filled = min(width, max(0, round(width * percent / 100)))
    return StyledText((TextRun("█" * filled, "success"), TextRun("░" * (width - filled), "muted")))


@dataclass(frozen=True)
class DownloadTableRow(StyledText):
    selected: bool = True


def table_size(item):
    if item.status in DONE or item.status == "seeding":
        return rounded_size(item.done or item.total) if item.done or item.total else "—"
    return rounded_size(item.done) + ("/" + rounded_size(item.total) if item.total else "") if item.done or item.total else "—"


def table_reason(item):
    return item.error or ("Cancelled" if item.status == "cancelled" else "—")


class TableColumns(list):
    """Column widths travel with their shared separator width."""
    def __init__(self, values, gap):
        super().__init__(values)
        self.gap = gap


def table_columns(width, tab="active", items=None, *, busy=None):
    if busy is None:
        busy = items is None or any(item.status in ACTIVE - {"paused"} for item in items)
    items = () if items is None else items
    if tab == "completed":
        columns = [("size", 10), ("completed_at", 16)] if width >= 70 else [("size", 10)] if width >= 26 else []
    elif tab == "failed":
        reason_width = max(16, min(40, width // 3))
        columns = [("reason", reason_width), ("failed_at", 16)] if width >= 80 else [("reason", reason_width)] if width >= 40 else [("reason", 10)] if width >= 24 else []
    elif width >= 100:
        columns = [("status", 11), ("progress", 17), ("size", 19), ("speed", 10), ("eta", 6)]
    elif width >= 76:
        columns = [("status", 11), ("progress", 15), ("speed", 10)]
    elif width >= 50:
        columns = [("status", 8), ("progress", 12), ("speed", 9)]
    elif width >= 36:
        columns = [("progress", 10), ("status", 7)]
    elif width >= 24:
        columns = [("progress", 4), ("status", 5)]
    elif width >= 10:
        columns = [("progress", 4)]
    else:
        columns = []
    if tab == "all":
        columns = [(field, 4 if field == "progress" else size) for field, size in columns]
    if not busy:
        compact = {
            "status": max(6, max((display_width(item.status.title()) for item in items), default=0)),
            "progress": 4,
            "size": max(4, max((display_width(table_size(item)) for item in items), default=0)),
            "speed": 5,
            "eta": 3,
        }
        columns = [(field, min(size, compact[field]) if field in compact else size)
                   for field, size in columns]
    # Static columns have no changing live-stat values to reserve space for.
    static_widths = {
        "completed_at": max(12, max((display_width(transfer_date(item.completed_at)) for item in items), default=0)),
        "failed_at": max(9, max((display_width(transfer_date(item.completed_at)) for item in items), default=0)),
        "reason": max(6, max((display_width(table_reason(item)) for item in items), default=0)),
    }
    if tab == "completed":
        static_widths["size"] = max(4, max((display_width(table_size(item)) for item in items), default=0))
    columns = [(field, min(size, static_widths[field]) if field in static_widths else size)
               for field, size in columns]
    gap = column_gap(width, [28, *(size for _, size in columns)])
    title_width = max(1, width - sum(size + gap for _, size in columns))
    return TableColumns([("title", title_width), *columns], gap)


def transfer_date(value, *, now=None):
    """Use only recorded finish times, including the worker's failure timestamps."""
    from datetime import datetime, timedelta
    try:
        if isinstance(value, bool) or not value or float(value) <= 0:
            return "—"
        stamp = datetime.fromtimestamp(float(value))
    except (TypeError, ValueError, OverflowError, OSError):
        return "—"
    today = datetime.fromtimestamp(now).date() if now is not None else datetime.now().date()
    if stamp.date() == today:
        return "Today " + stamp.strftime("%H:%M")
    if stamp.date() == today - timedelta(days=1):
        return "Yesterday"
    return f"{stamp.day} {stamp.strftime('%b %Y')}"


def _table_title(title, width):
    match = re.match(r"^(.*) · (?:Episode|EP) (.+)$", title)
    if match:
        name, episode = match.groups()
        for label in ("Episode", "EP"):
            value = name + " · " + label + " " + episode
            if display_width(value) <= width:
                return value
        suffix = " · EP " + episode
        if display_width(suffix) + 1 <= width:
            return truncate_display(name, width - display_width(suffix)) + suffix
        # Preserve the episode identity even when no title text can fit.
        compact = "EP " + episode
        if display_width(compact) <= width:
            return compact
        return truncate_display(episode, width)
    return truncate_display(title, width)


def rounded_size(size):
    value = max(0, size or 0)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if value < 999.5 or unit == "PB":
            return f"{int(value + 0.5)} {unit}"
        value /= 1000


def table_line(columns, item=None):
    labels = {"title": "Title / Episode", "status": "Status", "progress": "Progress",
              "size": "Size", "speed": "Speed", "eta": "ETA", "reason": "Reason",
              "completed_at": "Completed at", "failed_at": "Failed at"}
    runs = []
    for index, (field, width) in enumerate(columns):
        if index:
            runs.append(TextRun(" " * getattr(columns, "gap", COLUMN_GAP), "screen.table_header" if item is None else "secondary"))
        if item is None:
            label = labels[field]
            if display_width(label) > width:
                label = {"title": "Title", "status": "State", "progress": "Prog"}.get(field, label)
            value = truncate_display(label, width)
            runs.append(TextRun(value.ljust(width) if field in {"title", "status", "progress", "reason"} else value.rjust(width), "screen.table_header"))
            continue
        role = "table.secondary"
        if field == "title":
            value, role = _table_title(item.title, width), "row_normal"
        elif field == "status":
            value, role = item.status.title(), item.role
            if display_width(value) > width:
                value = {"downloading": "Down", "resolving": "Resolve", "completed": "Done",
                         "cancelled": "Stop", "seeding": "Seed", "paused": "Pause", "queued": "Queue",
                         "skipped": "Skip"}.get(item.status, value)
        elif field == "progress":
            if item.status in DONE or item.status == "seeding":
                runs.append(TextRun("100%".rjust(width), "secondary"))
                continue
            known = bool(item.total or item.progress > 0 or item.status in DONE)
            percent = 100 if item.status in DONE else min(100, max(0, item.progress))
            label = f"{percent:.0f}%" if known else "—"
            if width >= 8:
                gauge = progress_bar(percent if known else 0, width - 5)
                runs.extend(gauge.runs)
                runs.append(TextRun(" " + label.rjust(4), "secondary"))
            else:
                runs.append(TextRun(label.rjust(width), "secondary"))
            continue
        elif field == "size":
            value = table_size(item)
        elif field == "reason":
            value = table_reason(item)
            role = item.role
        elif field in {"completed_at", "failed_at"}:
            value = transfer_date(item.completed_at)
        elif field == "speed":
            value = decimal_size(item.speed) + "/s" if item.status == "downloading" and item.speed > 0 else "—"
        else:
            value = duration((item.total - item.done) / item.speed) if item.status == "downloading" and item.speed > 0 and item.total > item.done else "—"
        value = truncate_display(value, width)
        padding = " " * max(0, width - display_width(value))
        runs.append(TextRun(value + padding if field in {"title", "status", "reason"} else padding + value, role))
    return StyledText(tuple(runs))


def fixed_size(value):
    """Reserve 999.9 and a two-cell unit, independent of changing magnitudes."""
    value = max(0, float(value))
    units = ("B", "KB", "MB", "GB", "TB", "PB", "EB")
    index = 0
    while value >= 999.95 and index < len(units) - 1:
        value /= 1000
        index += 1
    return f"{value:5.1f} {units[index]:<2}"


def transfer_progress(percent, done, total, width, *, speed=None, eta=None, indent=0, metrics=True):
    """Fill the row; numeric slots keep the bar's endpoint stable."""
    percent_text = f"{min(100, max(0, percent)):.1f}%".ljust(6)
    details = ""
    reserved = 0
    if width >= 38:
        reserved = 19  # 999.9 MB / 999.9 MB, even before total is known
        details = fixed_size(done).strip()
        if total:
            details += " / " + fixed_size(total).strip()
    if metrics and width >= 72:
        reserved += 14
        details += "  ↓ " + fixed_size(speed or 0).strip() + "/s"
    if metrics and width >= 90:
        reserved += 9
        details += "  " + (duration(eta) if eta is not None else "--")
    budget = max(1, width - indent - display_width(percent_text) - 1 - reserved)
    bar = progress_bar(percent, budget)
    return spans(
        (" " * indent, "secondary"),
        *((run.text, run.role) for run in bar.runs),
        (" " + percent_text, "secondary"),
        (details.rjust(reserved), "tab_inactive"),
    )


def queue_frame(
    items,
    *,
    tab="active",
    selected=None,
    scroll=0,
    width=80,
    height=24,
    speed=None,
    concurrency=None,
    log_item=None,
    log_scroll=0,
    help_view=False,
    notice="",
):
    """Pure semantic rows. The curses adapter paints only changed rows."""
    width = max(1, width - 1)
    lines = [text("") for _ in range(max(1, height))]
    top = 0
    footer = max(top + 3, height - 2)

    def put(row, value):
        if 0 <= row < len(lines):
            lines[row] = fit_styled_text(value if isinstance(value, StyledText) else text(value), columns=width)

    suffix = " · Logs" if log_item else " · Keys" if help_view else ""
    from .screen_chrome import screen_header

    heading, divider = screen_header("Download Manager" + suffix, width=width)
    put(top, heading)
    put(top + 1, divider)
    put(footer, text("─" * width, "separator"))
    if help_view:
        groups = (
            "queue",
            "↑↓ / j k       Select download",
            "tab / shift+tab Switch category",
            "space / p       Pause or resume selected",
            "s               Stop selected download",
            "x               Remove queue entry (keep files)",
            "r               Retry failed download",
            "+ / -           Change download slots",
            "enter / l       Open full-screen logs",
            "esc / q         Back (q exits standalone manager)",
            "",
            "logs",
            "↑↓ / page up/down  Scroll messages",
            "home / end          First/latest messages",
            "esc / enter         Return to queue",
            "",
            "application",
            "ctrl+c             Quit with active-download choices",
        )
        for offset, line in enumerate(groups[: max(0, footer - top - 3)]):
            put(top + 3 + offset, text(line, "success" if line in {"queue", "logs", "application"} else "secondary"))
        put(footer + 1, text("esc back", "screen.key"))
        return tuple(lines), scroll
    if log_item:
        details = (
            log_item.title,
            f"{log_item.status} · {log_item.engine}",
            f"{decimal_size(log_item.done)} / {decimal_size(log_item.total)} · ↓ {decimal_size(log_item.speed)}/s",
            (f"Progress {log_item.progress:.0f}%" if log_item.total or log_item.progress else "Progress —")
            + " · ETA " + (duration((log_item.total - log_item.done) / log_item.speed)
                             if log_item.speed > 0 and log_item.total > log_item.done else "—")
            + (f" · ↑ {decimal_size(log_item.upload)}/s · Uploaded {decimal_size(log_item.uploaded)}" if log_item.torrent else ""),
            "Save: " + log_item.path,
            *((f"{'Failed at' if log_item.status in FAILED else 'Completed at'}: {transfer_date(log_item.completed_at)}",)
              if log_item.status in DONE | FAILED | {"seeding"} else ()),
        )
        for offset, line in enumerate(details):
            put(top + 3 + offset, text(line, "row_normal" if offset == 0 else "secondary"))
        start = top + 9
        log_lines = []
        for message in (*((log_item.error,) if log_item.error else ()), *log_item.logs):
            log_lines.extend(textwrap.wrap(message, max(1, width), replace_whitespace=False) or [""])
        capacity = max(0, footer - start)
        end = max(0, len(log_lines) - log_scroll)
        visible = log_lines[max(0, end - capacity) : end] if capacity else []
        for offset, line in enumerate(visible):
            put(start + offset, text(line, "secondary"))
        put(
            footer + 1,
            spans(("↑↓", "screen.key"), (" scroll   ", "secondary"), ("esc", "screen.key"), (" queue", "secondary")),
        )
        return tuple(lines), scroll
    from .navigation_tabs import NavigationTabs
    from .view_model import ViewTab

    number = len(filtered(items, tab))
    paused = sum(item.status == "paused" for item in items)
    def summary_content(compact=False, count_number=None):
        value = number if count_number is None else count_number
        count = f"DL {value}" if compact else f"{value} Download" + ("s" if value != 1 else "")
        runs = [TextRun(count, "success")]
        if paused:
            runs.extend((TextRun(" · ", "secondary"),
                         TextRun(f"P {paused}" if compact else f"{paused} Paused", "torrent.amber")))
        if concurrency is not None:
            runs.extend((TextRun(" · ", "secondary"),
                         TextRun(f"L {concurrency}" if compact else f"Limit {concurrency}", "loading")))
        return StyledText(tuple(runs))
    counts = {name: len(filtered(items, name)) for name in TABS}
    short = {"active": "Active", "completed": "Done", "failed": "Fail", "all": "All"}
    from .navigation_tabs import responsive_tab_variants
    tabs = NavigationTabs(tuple(ViewTab(name, f"{name.title()} ({counts[name]})") for name in TABS), tab)
    variants = responsive_tab_variants(tabs, short)
    summary = summary_content()
    chosen = None
    # Preserve full summary first, then shorten it before adding another row.
    for compact, candidates in ((False, variants), (True, variants[-1:])):
        widest_summary = max(display_width(summary_content(compact, count).text) for count in counts.values())
        for tabs, separator in candidates:
            if widest_summary + SUMMARY_TAB_GAP + display_width(tabs.content(separator=separator).text) <= width:
                summary, chosen = summary_content(compact), (tabs, separator)
                break
        if chosen:
            break
    wrap_tabs = chosen is None
    if wrap_tabs:
        summary = summary_content()
        if max(display_width(summary_content(False, count).text) for count in counts.values()) > width:
            summary = summary_content(True)
        put(top + 2, summary)
        tabs, separator = variants[-1]
        for candidate_tabs, candidate_separator in variants:
            if display_width(candidate_tabs.content(separator=candidate_separator).text) <= width:
                tabs, separator = candidate_tabs, candidate_separator
                break
        put(top + 3, tabs.window_content(width, separator=separator, full_active=True))
    else:
        tabs, separator = chosen
        labels = tabs.right_content(width - display_width(summary.text) - SUMMARY_TAB_GAP,
                                    separator=separator, full_active=True)
        put(top + 2, StyledText(summary.runs + (TextRun(" " * SUMMARY_TAB_GAP, "muted"),) + labels.runs))
    table_offset = int(wrap_tabs)
    shown = filtered(items, tab)
    gutter, inset = table_padding(width + 1)
    columns = table_columns(content_width(width + 1), tab, shown,
                            busy=any(item.status in ACTIVE - {"paused"} for item in items))
    heading = table_line(columns)
    put(top + HEADER_ROW + table_offset, StyledText((TextRun(" " * gutter, "screen.table_header"),) + heading.runs
                          + (TextRun(" " * inset, "screen.table_header"),)))
    start = top + DATA_ROW + table_offset
    capacity = max(1, footer - start - bool(notice))
    index = next((i for i, item in enumerate(shown) if item.id == selected), 0)
    scroll = min(max(0, scroll), max(0, len(shown) - capacity))
    if index < scroll:
        scroll = index
    if index >= scroll + capacity:
        scroll = index - capacity + 1
    if not shown:
        put(start, text("No downloads queued." if not items else "No downloads in this category.", "secondary"))
    for offset, item in enumerate(shown[scroll : scroll + capacity]):
        row = start + offset
        content = table_line(columns, item)
        marker = "▍" if item.id == selected else " "
        put(row, StyledText((TextRun(marker * gutter, "success"),) + content.runs
                           + (TextRun(" " * inset, "secondary"),)))
        if item.id == selected:
            lines[row] = DownloadTableRow(lines[row].runs)
    if notice:
        put(footer - 1, text(notice, "torrent.amber"))
    from .screen_chrome import shortcut_content

    put(
        footer + 1,
        shortcut_content(
            width, queue_shortcuts(width, next((item for item in shown if item.id == selected), None)), min_gap=3
        ),
    )
    return tuple(lines), scroll


def run_queue(stdscr, worker, *, backend, standalone=False, resize_pending=None, auto_quit=False):
    """Curses/input adapter; worker remains sole owner of download actions."""
    import curses
    import time
    from enum import Enum

    for operation in (
        ()
        if hasattr(stdscr, "render_frame")
        else (
            lambda: curses.raw(),
            lambda: curses.curs_set(0),
            lambda: curses.use_default_colors(),
            lambda: curses.set_escdelay(25),
        )
    ):
        try:
            operation()
        except (AttributeError, curses.error):
            pass
    stdscr.nodelay(True)
    stdscr.timeout(150)
    try:
        stdscr.leaveok(True)
    except (AttributeError, curses.error):
        pass
    pairs = {}

    def attribute(role):
        style = MINT_SCREEN_THEME.resolve_style(role)
        fg = style.foreground
        if isinstance(fg, Enum):
            fg = fg.value - 30 if 30 <= fg.value <= 37 else 7
        if isinstance(fg, tuple):
            fg = 16 + 36 * round(fg[0] / 51) + 6 * round(fg[1] / 51) + round(fg[2] / 51)
        if fg is None:
            fg = -1
        if getattr(curses, "COLORS", 0) < 256 and fg >= 8:
            fg = 2 if role in {"success", "screen.brand", "screen.key", "tab_active"} else 7
        if fg not in pairs:
            pair = len(pairs) + 1
            try:
                curses.init_pair(pair, fg, -1)
                pairs[fg] = curses.color_pair(pair)
            except curses.error:
                pairs[fg] = 0
        return pairs[fg] | (curses.A_BOLD if style.bold else 0)

    saved_view = getattr(worker, "_queue_view_state", {}) if worker is not None else {}
    tab = saved_view.get("tab", "active")
    if tab not in TABS:
        tab = "active"
    selected = saved_view.get("selected")
    scroll = saved_view.get("scroll", 0)
    memories = dict(saved_view.get("memories", {}))
    log_id = None
    log_scroll = 0
    help_view = False
    previous = None
    previous_size = None
    smooth = None
    last_sample = time.monotonic()
    notice = ""
    notice_owner = None
    notice_time = 0.0
    remove_id = None
    if auto_quit and worker and hasattr(worker, "resume_paused_items"):
        worker.resume_paused_items()
    while True:
        if resize_pending and resize_pending.get("value"):
            resize_pending["value"] = False
            if not hasattr(stdscr, "render_frame"):
                backend._handle_resize_event(stdscr)
            previous = None
        height, width = backend._current_terminal_size(stdscr)
        items = snapshots(worker, log_id)
        active = sum(item.status in {"downloading", "resolving"} for item in items)
        pending = sum(item.status == "queued" for item in items)
        paused = sum(item.status == "paused" for item in items)
        if auto_quit and not active and not pending and not paused:
            if any(item.status in FAILED for item in items):
                auto_quit = False
                notice = "Auto-quit paused: a download failed or stopped."
            else:
                return "QUIT"
        shown = filtered(items, tab)
        if selected not in {item.id for item in shown}:
            selected = shown[0].id if shown else None
        if worker is not None:
            memories[tab] = (selected, scroll)
            worker._queue_view_state = dict(tab=tab, selected=selected, scroll=scroll, memories=dict(memories))
        now = time.monotonic()
        if notice_owner is not None and (notice_owner != selected or (remove_id is None and now - notice_time > 4)):
            notice = ""
            notice_owner = None
            remove_id = None
        rate = sum(item.speed for item in items)
        if smooth is None or not rate:
            smooth = rate
        elif now - last_sample >= 0.5:
            smooth = 0.75 * smooth + 0.25 * rate
            last_sample = now
        log_item = next((item for item in items if item.id == log_id), None)
        if log_id and not log_item:
            log_id = None
        frame, scroll = queue_frame(
            items,
            tab=tab,
            selected=selected,
            scroll=scroll,
            width=width,
            height=height,
            speed=smooth,
            concurrency=getattr(worker, "max_concurrent", None),
            log_item=log_item,
            log_scroll=log_scroll,
            help_view=help_view,
            notice=notice,
        )
        if hasattr(stdscr, "render_frame"):
            if frame != previous or previous_size != (height, width):
                stdscr.render_frame(frame)
                previous_size = (height, width)
        else:
            changed = False
            if previous_size != (height, width):
                stdscr.erase()
                previous = None
                previous_size = (height, width)
            for row, line in enumerate(frame):
                if previous is not None and row < len(previous) and line == previous[row]:
                    continue
                changed = True
                backend.safe_addstr(stdscr, row, 0, " " * max(0, width - 1))
                x = 0
                for run in line.runs:
                    attr = attribute(run.role) | (curses.A_REVERSE if getattr(line, "selected", False) else 0)
                    backend.safe_addstr(stdscr, row, x, run.text, attr)
                    x += display_width(run.text)
            if changed:
                stdscr.refresh()
        previous = frame
        key, resized = backend._read_input_key(stdscr)
        if resized:
            if not hasattr(stdscr, "render_frame"):
                backend._handle_resize_event(stdscr)
            previous = None
        if key == -1:
            continue
        if remove_id is not None:
            target = remove_id
            remove_id = None
            notice = ""
            notice_owner = None
            if key in (ord("y"), ord("Y")):
                worker.cancel_item(target)
                worker.discard_finished_item(target)
                continue
            if key in (27, ord("n"), ord("N")):
                continue
            # Other shortcuts dismiss confirmation and retain their usual action.
        if help_view:
            help_view = False
            previous = None
            continue
        if key == ord("?"):
            help_view = True
            continue
        if log_id:
            if key in (27, ord("q"), 10, 13, curses.KEY_LEFT):
                log_id = None
            elif key in (curses.KEY_UP, ord("k")):
                log_scroll += 1
            elif key in (curses.KEY_DOWN, ord("j")):
                log_scroll = max(0, log_scroll - 1)
            elif key == curses.KEY_PPAGE:
                log_scroll += 10
            elif key == curses.KEY_NPAGE:
                log_scroll = max(0, log_scroll - 10)
            elif key == curses.KEY_HOME:
                log_scroll = max(0, len(log_item.logs) - 1)
            elif key == curses.KEY_END:
                log_scroll = 0
            if key != 3:
                continue
        if key in (3, ord("q"), ord("Q"), 27):
            if key == 27:
                if not active and not pending and worker and hasattr(worker, "dismiss_when_idle"):
                    worker.dismiss_when_idle()
                return "BACK"
            if active or pending:
                choice = (
                    backend.prompt_download_exit_cli(active, pending, tty_fd=stdscr.runtime.fileno())
                    if hasattr(stdscr, "render_frame")
                    else backend.show_download_exit_dialog(stdscr, active, pending)
                )
                previous = None
                stdscr.erase()
                if choice == "STOP_QUIT":
                    worker.stop()
                    return "QUIT"
                if choice == "FINISH_QUIT":
                    if hasattr(worker, "resume_paused_items"):
                        worker.resume_paused_items()
                    auto_quit = True
                continue
            return "QUIT"
        if key in (9, curses.KEY_BTAB, ord("1"), ord("2"), ord("3"), ord("4")):
            memories[tab] = (selected, scroll)
            if ord("1") <= key <= ord("4"):
                tab = TABS[key - ord("1")]
            else:
                tab = TABS[(TABS.index(tab) + (-1 if key == curses.KEY_BTAB else 1)) % len(TABS)]
            selected, scroll = memories.get(tab, (None, 0))
            continue
        index = next((i for i, item in enumerate(shown) if item.id == selected), 0)
        if key in (curses.KEY_UP, ord("k"), curses.KEY_DOWN, ord("j")) and shown:
            selected = shown[(index + (-1 if key in (curses.KEY_UP, ord("k")) else 1)) % len(shown)].id
        elif key in (curses.KEY_HOME, ord("g")) and shown:
            selected = shown[0].id
        elif key in (curses.KEY_END, ord("G")) and shown:
            selected = shown[-1].id
        elif key in (curses.KEY_PPAGE, curses.KEY_NPAGE) and shown:
            selected = shown[max(0, min(len(shown) - 1, index + (-5 if key == curses.KEY_PPAGE else 5)))].id
        elif key in (10, 13, curses.KEY_RIGHT, ord("l")) and selected:
            log_id, log_scroll = selected, 0
        elif worker and key in (ord("+"), ord("="), ord("-")):
            worker.set_concurrency(worker.max_concurrent + (-1 if key == ord("-") else 1))
        elif worker and selected:
            selected_row = next((item for item in shown if item.id == selected), None)
            if key in (ord(" "), ord("p")) and selected_row:
                if selected_row.status == "paused":
                    if worker.resume_item(selected) is False:
                        notice = "Cannot resume: saved entry lacks provider identity. Reselect this file once."
                        notice_owner, notice_time = selected, time.monotonic()
                elif selected_row.status in {"downloading", "resolving", "queued"}:
                    worker.pause_item(selected)
            elif key == ord("s"):
                worker.cancel_item(selected)
            elif key == ord("x"):
                remove_id = selected
                notice_owner, notice_time = selected, time.monotonic()
                notice = "Remove selected entry? Files will be kept. y confirm · n/Esc cancel"
            elif key == ord("r"):
                if worker.retry_item(selected) is False:
                    notice = "Cannot resume: saved entry lacks provider identity. Reselect this file once."
                    notice_owner, notice_time = selected, time.monotonic()
