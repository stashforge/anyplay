"""Five-slot anime summaries with an isolated, temporary reference palette."""

import re
from dataclasses import dataclass, replace

from ..core.terminal import display_width, sanitize_terminal_text, strip_ansi
from ..domain.metadata import (
    _progress_display_values,
    format_progress,
    format_rating,
    positive_int,
    resolved_media_status,
)
from .cover_summary import REFERENCE_THEME
from .styled_text import ResponsiveText, StyledText, TextRun, render_styled_text, resolve_responsive_text
from .theme import TextStyle

_STYLES = {"library.label": TextStyle((135, 135, 135)), "library.genre": TextStyle((200, 200, 200))}
HEADER_THEME = replace(
    REFERENCE_THEME,
    primary=replace(REFERENCE_THEME.row_normal, bold=False),
    secondary=TextStyle((135, 135, 135)),
    muted=TextStyle((135, 135, 135)),
    extensions=tuple((role, _STYLES.get(role, style)) for role, style in REFERENCE_THEME.extensions),
)


@dataclass(frozen=True)
class SummaryMetadata(ResponsiveText):
    identity: ResponsiveText = ResponsiveText(())
    episodes: StyledText = StyledText(())
    main_title: str = ""
    alternate_title: str = ""


def _joined(fields):
    runs = []
    for field in fields:
        if not field:
            continue
        if runs:
            runs.append(TextRun(" · ", "library.separator"))
        runs.extend(field)
    return StyledText(tuple(runs))


def episode_content(show, ttype="sub", *, local_only=False):
    """Resolve watched/availability without borrowing another translation's count."""
    _progress, total = _progress_display_values(show, local_only, ttype)
    total = positive_int(total) or positive_int(show.get("episodes"))
    watched = strip_ansi(format_progress(show, local_only=local_only, ttype=ttype))
    watched = re.sub(r"^Watched\s+", "", watched)
    watched_full = watched
    watched = re.sub(r"/[^\s]+", "", watched)
    available = show.get("availableEpisodes") or {}
    count = available.get(ttype) if isinstance(available, dict) else None
    if count is None and show.get("_episode_ids"):
        count = len(show["_episode_ids"])
    try:
        count = max(0, int(count)) if count is not None else None
    except (ValueError, TypeError, OverflowError):
        count = None
    if count is not None and total and count > int(total):
        total = None
    finished = resolved_media_status(show) == "FINISHED"
    # Unknown availability does not imply missing episodes, nor claim completeness.
    useful_availability = count is not None and (not finished or not total or count < int(total))
    fields = []
    if watched:
        value = watched_full if finished and total and not useful_availability else watched
        fields.append((TextRun("Watched ", "library.label"), TextRun(value, "library.value")))
    if useful_availability:
        fields.append((TextRun("Avail ", "library.label"), TextRun(f"{count}/{total or '-'}", "library.value")))
    elif not watched and total:
        fields.append((TextRun(f"{total} eps", "library.value"),))
    return _joined(fields)


def summary_metadata(show, ttype="sub", *, local_only=False):
    """Keep legacy facts available while projecting the new two-row arrangement."""
    from .responsive_metadata import _MONTHS, _date, _date_parts, header_metadata

    legacy = header_metadata(show, ttype, local_only=local_only)
    fields = []
    if any(run.text == "OFFLINE" for run in legacy.runs):
        fields.append((TextRun("OFFLINE", "metadata.offline"),))
    status = resolved_media_status(show)
    if status:
        fields.append((TextRun(status, "library.airing" if status == "AIRING" else "library.value"),))
    for value in (show.get("type") or show.get("format"), str(ttype or "").upper()):
        if value and str(value).upper() not in {"UNKNOWN", "UNKNOWN TYPE"}:
            fields.append((TextRun(sanitize_terminal_text(str(value).upper()), "library.value"),))
    duration = show.get("durationMinutes") or show.get("duration")
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0:
        fields.append((TextRun(f"{duration:g}m/ep", "library.value"),))
    from ..domain.metadata import merge_date_precision

    start = merge_date_precision(show.get("airedStart"), show.get("startDate"))
    day, parts = _date(start), _date_parts(start)
    dates = []
    if day:
        dates.append(f"{day.day} {_MONTHS[day.month - 1]} {day.year}")
    if parts.get("year"):
        try:
            month = int(parts.get("month") or 0)
        except (ValueError, TypeError, OverflowError):
            month = 0
        if 1 <= month <= 12:
            dates.append(f"{_MONTHS[month - 1]} {parts['year']}")
        dates.append(str(parts["year"]))
    rating = format_rating(show.get("score"), missing="")
    score = ((TextRun(rating, "metadata.rating"),),) if rating else ()
    variants = tuple(
        _joined((*fields, *(((TextRun(date, "library.value"),),) if date else ()), *score))
        for date in (*dict.fromkeys(dates), "")
    )
    identity = ResponsiveText(variants[-1].runs, variants)
    from ..domain.titles import get_summary_titles

    title, alternate = get_summary_titles(show)
    return SummaryMetadata(
        legacy.runs, legacy.variants, identity, episode_content(show, ttype, local_only=local_only), title, alternate
    )


def render_summary(primary, secondary, metadata, genres, context, width, *, theme=None):
    from ..state.theme import MINT_SCREEN_THEME
    from .library_info import _context_fields

    theme = theme or MINT_SCREEN_THEME
    palette = replace(HEADER_THEME, primary=replace(theme.row_normal, bold=False), background=theme.background)
    budget = max(1, width - 1)

    def render(content):
        return render_styled_text(content, width=width, theme=palette)

    def plain(text, role):
        return StyledText((TextRun(sanitize_terminal_text(text), role),))

    identity = resolve_responsive_text(metadata.identity, budget)
    fields = _context_fields(context)
    downloads = tuple(dict.fromkeys(field for field in fields if re.fullmatch(r"\d+ (?:downloaded|downloads?)", field)))
    fields = tuple(field for field in fields if field not in downloads)
    episode_runs = list(metadata.episodes.runs)
    for field in downloads:
        count, _label = field.split(" ", 1)
        if episode_runs:
            episode_runs.append(TextRun(" · ", "library.separator"))
        episode_runs.extend((TextRun("Downloaded ", "library.label"), TextRun(count, "library.value")))
    progress_runs = tuple(episode_runs)
    genre_text = sanitize_terminal_text(genres)
    if genre_text and genre_text != "No genres available":
        if episode_runs:
            episode_runs.append(TextRun(" · ", "library.separator"))
        for index, genre in enumerate(genre_text.replace(" • ", " · ").split(" · ")):
            if index:
                episode_runs.append(TextRun(" · ", "library.separator"))
            episode_runs.append(TextRun(genre, "library.genre"))
    elif not episode_runs:
        episode_runs.append(TextRun("No genres available", "secondary"))
    if display_width("".join(run.text for run in episode_runs)) > budget:
        episode_runs = [TextRun("DL ", run.role) if run.text == "Downloaded " else run for run in episode_runs]
        progress_runs = tuple(TextRun("DL ", run.role) if run.text == "Downloaded " else run for run in progress_runs)
    if display_width("".join(run.text for run in episode_runs)) > budget:
        episode_runs = [TextRun("Seen ", run.role) if run.text == "Watched " else run for run in episode_runs]
        compact_progress = [TextRun("Seen ", run.role) if run.text == "Watched " else run for run in progress_runs]
        if display_width("".join(run.text for run in compact_progress)) > budget:
            episode_runs = [run for run in episode_runs if run.text != "Seen "]
    optional = [f for f in fields if f.startswith(("Studio ", "Source "))]
    fields = [
        f.replace("Last release ", "Released ").replace("Next expected ", "Next ") for f in fields if f not in optional
    ]
    if any(f.startswith("Released ") for f in fields):
        fields = [f for f in fields if not f.startswith(("Activity ", "Last activity "))]
    context = " · ".join(dict.fromkeys(fields))
    if display_width(context) > budget:
        context = context.replace("Released yesterday", "Released 1d ago").replace("Updated ", "Upd ")
    for field in optional:
        candidate = " · ".join(filter(None, (context, field)))
        if display_width(candidate) <= budget:
            context = candidate
    primary, secondary = metadata.main_title or primary, metadata.alternate_title
    return (
        render(plain(primary, "primary")),
        render(plain(secondary or "No alternative title", "secondary")),
        render(identity),
        render(StyledText(tuple(episode_runs))),
        render(plain(context, "secondary")),
    )
