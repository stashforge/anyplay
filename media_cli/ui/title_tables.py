"""Responsive anime tables projected only from already-loaded title snapshots."""

from .table_layout import COLUMN_GAP, content_width

import re

from ..core.terminal import display_width, sanitize_terminal_text, strip_ansi
from ..domain.metadata import (
    _progress_display_values,
    format_progress,
    format_rating,
    positive_int,
    resolved_media_status,
    show_years,
)
from .styled_text import StyledText, TextRun
from .table import Column, Table
from .view_model import resolve_details


def table_facts(show, ttype="sub", *, local_only=False):
    """Freeze small table values without fetching or modifying provider records."""
    _watched, total = _progress_display_values(show, local_only, ttype)
    total = positive_int(total) or positive_int(show.get("episodes"))
    watched = re.sub(r"^Watched\s+", "", strip_ansi(format_progress(show, local_only=local_only, ttype=ttype)))
    available = show.get("availableEpisodes") or {}
    available = available.get(ttype) if isinstance(available, dict) else None
    if available is None and show.get("_episode_ids"):
        available = len(show["_episode_ids"])
    try:
        available = max(0, int(available)) if available is not None else None
    except (ValueError, TypeError, OverflowError):
        available = None
    if total and available is not None and available > total:
        total = None
    year = re.search(r"\b\d{4}\b", show_years(show))
    rating = format_rating(show.get("score"), missing="").partition(" ")[2]
    return tuple(
        (key, sanitize_terminal_text(value))
        for key, value in dict(
            year=year[0] if year else "-",
            type=str(show.get("type") or show.get("format") or "-").upper(),
            episodes=str(total) if total else f"{available}/-" if available is not None else "-",
            rating=rating or "-",
            watched=watched or "-",
            available=f"{available}/{total or '-'}" if available is not None else "-",
            status=resolved_media_status(show) or "-",
        ).items()
    )


def make_table(items, width, kind="search"):
    rows = []
    for item in items:
        fields = resolve_details(item.details)
        values = dict(getattr(fields.metadata, "table_values", ()))
        filters = dict(item.filter_values)
        provider = filters.get("provider")
        if isinstance(provider, (list, tuple)):
            provider = provider[-1] if provider else ""
        values["provider"] = sanitize_terminal_text(provider or getattr(item.reference, "provider_id", "") or "-")
        prefix = item.prefix
        runs = (
            list(prefix.runs) if isinstance(prefix, StyledText) else [TextRun(prefix, "row_normal")] if prefix else []
        )
        runs.append(TextRun(item.label_text, "row_normal"))
        values.update(title=StyledText(tuple(runs)), _prefix_in_title=True)
        status = values.get("status", "-")
        values["status"] = {
            "FINISHED": "Finished",
            "AIRING": "Airing",
            "UPCOMING": "Soon",
            "NOT_YET_RELEASED": "Soon",
            "HIATUS": "Hiatus",
            "CANCELLED": "Cancelled",
        }.get(status, status.title())
        if kind == "history":
            values["available"] = values.get("available", "-").removesuffix("/-")
            values["watched"] = re.sub(r"/[^\s]+", "", values.get("watched", "-"))
            role = {
                "AIRING": "library.airing",
                "FINISHED": "library.finished",
                "UPCOMING": "library.pending",
                "CANCELLED": "library.cancelled",
            }.get(status, "table.secondary")
            values["status"] = StyledText((TextRun(values["status"], role),))
        rows.append(values)
    budget = content_width(width)
    title_min = min(budget, max(28, min(48, int(budget * 0.6))))
    if kind == "history":
        gap = COLUMN_GAP

        def cell_width(key, minimum):
            return max(
                minimum,
                max(
                    (display_width(row[key].text if isinstance(row[key], StyledText) else row[key]) for row in rows),
                    default=0,
                ),
            )

        watched_width = cell_width("watched", 7)
        available_width = cell_width("available", 9)
        status_width = cell_width("status", 6)
        pair_space = watched_width + available_width + 2 * gap
        has_pair = budget >= 28 + pair_space
        has_status = has_pair and budget >= title_min + pair_space + gap + status_width
        if has_pair:
            title_min = min(title_min, budget - pair_space - (gap + status_width if has_status else 0))
        columns = [Column("title", "Title", title_min, optional=False)]
        if has_pair:
            columns.extend(
                (
                    Column("watched", "Watched", watched_width, role="table.watched", optional=False, align="right"),
                    Column(
                        "available", "Available", available_width, role="table.secondary", optional=False, align="right"
                    ),
                )
            )
        if has_status:
            columns.append(Column("status", "Status", status_width, role="table.secondary", optional=False, align="right"))
        return Table(columns, rows, budget, stretch="title"), rows

    columns = [Column("title", "Title", title_min, optional=False)]
    used = title_min
    for key, label, minimum, align in (("year", "Year", 4, "right"),
                                       ("type", "Type", 4, "left"),
                                       ("episodes", "Episodes", 8, "right")):
        value_width = max((display_width(row.get(key, "-")) for row in rows), default=1)
        size = max(minimum, value_width)
        if key == "episodes" and used + size + COLUMN_GAP + 10 > budget:
            label, size = "Eps", max(3, value_width)
        if used + size + COLUMN_GAP > budget:
            break
        columns.append(Column(key, label, size, role="table.secondary", align=align))
        used += size + COLUMN_GAP
    if width >= 110 and used + 6 + COLUMN_GAP <= budget:
        columns.append(Column("rating", "Rating", 6, role="table.secondary", align="right"))
    return Table(columns, rows, budget, stretch="title"), rows


def table_factory(read_items, kind="search"):
    """Reuse full-list column widths while filtering or moving the selection."""
    previous = None

    def current(width):
        nonlocal previous
        items = read_items()
        if previous is None or previous[0] is not items or previous[1] != width:
            if kind == "torrent":
                from .torrent_results import make_table as torrent_table
                result = torrent_table([item.reference for item in items], width)
            else:
                result = make_table(items, width, kind)
            previous = (items, width, result)
        return previous[2]

    return current
