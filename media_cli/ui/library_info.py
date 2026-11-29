"""Five fixed library information slots, independent of legacy header fallbacks."""
from ..core.terminal import sanitize_terminal_text, truncate_display, display_width
from ..domain.metadata import prepare_show_display_state, genre_text
from ..domain.episode_dates import with_latest_episode_date
from ..domain.titles import get_display_titles, get_show_display_title
from ..state.theme import MINT_SCREEN_THEME
from .screen_chrome import RESET, role_prefix
from .metadata_styles import metadata_content
from .styled_text import StyledText, TextRun, render_styled_text


def finish_info_panel(base, genres, context, width, *, theme=MINT_SCREEN_THEME):
    """Shared five-slot contract: title, alternative, metadata, genres, context."""
    genres = sanitize_terminal_text(genres) or 'No genres available'
    genre_runs = []
    for index, genre in enumerate(genres.split(' • ')):
        if index:
            genre_runs.append(TextRun(' • ', 'library.separator'))
        genre_runs.append(TextRun(genre, 'muted' if genres == 'No genres available' else 'library.genre'))
    lines = list(base[:3])
    lines.append(render_styled_text(StyledText(tuple(genre_runs)), width=width, theme=theme))
    if context:
        fields = _context_fields(context)
        optional = tuple(field for field in fields if field.startswith(('Studio ', 'Source ')))
        context = "  ".join(field for field in fields if field not in optional)
        budget = width - 1
        if display_width(context) > budget:
            context = context.replace("Last release yesterday", "Last release 1d ago")
        if display_width(context) > budget:
            context = context.replace('Last activity ', 'Activity ').replace('Continue EP ', 'EP ')
        if display_width(context) > budget:
            context = context.replace('Updated ', 'Upd ')
        for field in optional:
            candidate = '  '.join(value for value in (context, field) if value)
            if display_width(candidate) <= budget:
                context = candidate
        lines.append(render_styled_text(context_content(context), width=width, theme=theme))
    return tuple(lines)


def library_info_lines(show, ttype, width, *, theme=MINT_SCREEN_THEME, local_only=True, context=""):
    if not show:
        return []
    if show.get("_torrent"):
        from ..core.storage import get_local_progress
        from .torrent_results import information
        prepared = dict(show, _local_progress=get_local_progress(show, ttype))
        return list(information(prepared, width, theme))
    prepare_show_display_state(show, ttype, prefer_watched_episodes=local_only)
    title = get_show_display_title(show)
    alternative = get_display_titles(show, title) or "No alternative title"
    from .responsive_metadata import header_metadata
    from .styled_text import resolve_responsive_text
    content = resolve_responsive_text(header_metadata(show, ttype, local_only=local_only), max(1, width - 1))
    metadata = render_styled_text(metadata_content((run.text, run.role) for run in content.runs), width=width, theme=theme)
    genres = genre_text(show)
    from .responsive_metadata import with_production_context
    context = with_production_context(with_latest_episode_date(context, show, ttype), show)
    def line(value, role):
        return role_prefix(theme, role) + truncate_display(sanitize_terminal_text(value), max(1, width - 1)) + RESET
    return list(finish_info_panel((line(title, 'primary'), line(alternative, 'muted' if alternative == 'No alternative title' else 'secondary'),
                                  metadata), genres, context, width, theme=theme))


def _context_fields(context):
    import re
    return tuple(value for field in re.split(r'\s{2,}|\s+[·•]\s+', str(context or ''))
                 if (value := sanitize_terminal_text(field)))


def context_content(context):
    """Quiet field labels with secondary values; no extra accent colors."""
    import re
    runs = []
    for index, field in enumerate(_context_fields(context)):
        if not field:
            continue
        if runs:
            runs.append(TextRun('  ', 'library.separator'))
        match = re.match(r'^(Last release|Next expected|Studio|Source|Updated|Upd|Last activity|Activity|Continue EP|EP) (.+)$', field)
        downloaded = re.fullmatch(r'(\d+) (downloaded|downloads?)', field)
        if match:
            runs.extend((TextRun(match[1] + ' ', 'library.label'), TextRun(match[2], 'secondary')))
        elif downloaded:
            runs.extend((TextRun(downloaded[1] + ' ', 'secondary'), TextRun(downloaded[2], 'library.label')))
        else:
            runs.append(TextRun(field, 'secondary'))
    return StyledText(tuple(runs))
