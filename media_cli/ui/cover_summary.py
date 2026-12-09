"""Responsive cover/summary composition shared by player and Info screens."""
from ..core.terminal import display_width, truncate_display
from .covers import POSTER_WIDTH, POSTER_HEIGHT, poster_symbol_lines


# Temporary reference palette. Keep isolated until shared metadata themes are revised.
def _reference_theme():
    from dataclasses import replace
    from ..state.theme import MINT_SCREEN_THEME
    from .theme import TextStyle
    styles = {
        'library.value': TextStyle((200, 200, 200)),
        'library.separator': TextStyle((135, 135, 135)),
        'metadata.rating': TextStyle((226, 197, 127)),
        'library.airing': TextStyle((132, 199, 231)),
        'library.finished': TextStyle((200, 200, 200)),
        'library.pending': TextStyle((200, 200, 200)),
        'library.cancelled': TextStyle((200, 200, 200)),
    }
    return replace(MINT_SCREEN_THEME, extensions=tuple(
        (role, styles.get(role, style)) for role, style in MINT_SCREEN_THEME.extensions))


REFERENCE_THEME = _reference_theme()
def summary_title_prefix(theme=None):
    """Use the same foreground and normal weight as list options."""
    from dataclasses import replace
    from ..state.theme import MINT_SCREEN_THEME
    theme = theme or MINT_SCREEN_THEME
    return theme.reset + theme.prefix(replace(theme.row_normal, bold=False))


REFERENCE_TITLE = summary_title_prefix()
REFERENCE_ALT = '\033[38;2;135;135;135m'
REFERENCE_TEXT = '\033[38;2;200;200;200m'


def metadata_lines(show, translation=None, *, width=80):
    """Pack whole semantic fields using their terminal-cell widths."""
    from ..domain.metadata import resolved_media_status, format_rating, positive_int, show_years
    from ..domain.titles import wrap_title
    from .responsive_metadata import _optional
    from .styled_text import StyledText, TextRun, render_styled_text
    from ..core.terminal import sanitize_terminal_text

    show = show or {}
    width = max(1, width)
    def field(value, label='', role='library.value'):
        return (str(value), label, role)
    status = resolved_media_status(show)
    kind = show.get('type') or show.get('format') or ''
    identity = [field(str(value).replace('_', ' ').upper(), role=role)
                for value, role in ((status, 'metadata.status'), (kind, 'library.value'),
                                    (translation, 'library.value')) if value]
    episodes = positive_int(show.get('episodeCount')) or positive_int(show.get('episodes'))
    available = show.get('availableEpisodes') or {}
    available = available.get(translation or 'sub') if isinstance(available, dict) else None
    if available is None and show.get('_episode_ids'):
        available = len(show['_episode_ids'])
    try:
        available = max(0, int(available)) if available is not None else None
    except (ValueError, TypeError, OverflowError):
        available = None
    if available is not None:
        total = str(episodes) if episodes and episodes >= available else '-'
        progress = [field(f'{available}/{total} episodes available')]
    else:
        progress = [field(f'{episodes} episodes')] if episodes else []
    for value in _optional(show):
        if value.endswith('m/ep'):
            progress.append(field(value))
    import re
    match = re.search(r'\b\d{4}\b', show_years(show))
    dates = match[0] if match else ''
    rating = format_rating(show.get('score'), missing='')
    identity = identity[:1] + ([field(dates)] if dates else []) + identity[1:]
    identity += [field(rating, role='rating')] if rating else []

    def plain(item):
        value, label, _role = item
        return sanitize_terminal_text((label + ' ' if label else '') + value)

    def paint(item, text=None):
        value, label, role = item
        if text is not None:
            return (TextRun(text, 'library.value'),)
        value = sanitize_terminal_text(value)
        if role == 'metadata.status':
            status_role = {'AIRING':'library.airing', 'FINISHED':'library.finished'}.get(value, 'library.value')
            return (TextRun(value, status_role),)
        if role == 'rating':
            symbol, _, score = value.partition(' ')
            return (TextRun(symbol, 'metadata.rating'), TextRun(' ' + score, 'metadata.rating'))
        if label:
            return (TextRun(label + ' ', 'secondary'), TextRun(value, role))
        if value.endswith('/ep'):
            return (TextRun(value, role),)
        return (TextRun(value, role),)

    lines = []
    for group, separator in ((identity, ' · '), (progress, ' · ')):
        runs, used = [], 0
        def flush():
            if runs:
                lines.append(render_styled_text(StyledText(tuple(runs)), width=width + 1, theme=REFERENCE_THEME))
        for item in group:
            text = plain(item)
            size = display_width(text)
            if runs and used + display_width(separator) + size > width:
                flush()
                runs, used = [], 0
            if size > width:
                for line in wrap_title(text, width, 99).splitlines():
                    lines.append(render_styled_text(StyledText(paint(item, line)), width=width + 1, theme=REFERENCE_THEME))
                continue
            if runs:
                runs.append(TextRun(separator, 'library.separator'))
                used += display_width(separator)
            runs.extend(paint(item))
            used += size
        flush()
    return lines


def summary_indent(width, has_cover):
    indent = POSTER_WIDTH + 2
    return indent if has_cover and width - indent >= 52 else 0


def cover_summary(summary, poster, width, *, indent=0, cover_lines=None):
    """Return rows and the row/column offset of summary text within the block."""
    if not poster:
        return list(summary), 0, 0
    cover = cover_lines if cover_lines is not None else poster_symbol_lines(poster, POSTER_HEIGHT, width)
    if not indent:
        return list(cover[:POSTER_HEIGHT]) + [''] * max(0, POSTER_HEIGHT - len(cover)) + list(summary), POSTER_HEIGHT, 0
    rows = []
    for index in range(max(POSTER_HEIGHT, len(summary))):
        image = truncate_display(cover[index], POSTER_WIDTH) if index < len(cover) else ''
        text = truncate_display(summary[index], max(1, width - indent - 1)) if index < len(summary) else ''
        rows.append(image + ' ' * max(0, indent - display_width(image)) + text)
    return rows, 0, indent


def summary_heading(label):
    """Use the same quiet heading style as list/table columns."""
    from ..state.theme import MINT_SCREEN_THEME as theme
    return theme.prefix(theme.resolve_style('screen.column')) + label.capitalize() + '\033[0m'


def detail_field_line(value):
    """Separate a detailed field label from its value semantically."""
    from ..state.theme import MINT_SCREEN_THEME as theme
    from ..core.terminal import sanitize_terminal_text
    label, _, text = sanitize_terminal_text(value).partition(' ')
    return (theme.prefix(theme.resolve_style('screen.column')) + label + ' '
            + '\033[0m' + theme.prefix(theme.resolve_style('library.value')) + text + '\033[0m')


def full_air_dates(show):
    """Full ISO dates for details, preserving available partial precision."""
    from ..domain.metadata import merge_date_precision
    from .responsive_metadata import _date_parts
    def formatted(primary, fallback):
        value = _date_parts(merge_date_precision(show.get(primary), show.get(fallback)))
        if not value.get('year'):
            return ''
        text = str(value['year'])
        if value.get('month'):
            text += f"-{int(value['month']):02d}"
            day = value.get('day') or value.get('date')
            if day:
                text += f"-{int(day):02d}"
        return text
    start, end = formatted('airedStart', 'startDate'), formatted('airedEnd', 'endDate')
    return start + (' - ' + end if end and end != start else '') if start else end
