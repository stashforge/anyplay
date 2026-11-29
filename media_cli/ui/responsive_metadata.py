"""Width-aware header metadata using only fields already attached to a title."""
from datetime import date
from functools import lru_cache
import re

from ..core.terminal import sanitize_terminal_text
from ..domain.metadata import format_info_metadata_parts, show_years, resolved_media_status
from .styled_text import ResponsiveText, StyledText, TextRun

_MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def _date_parts(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        match = re.fullmatch(r'(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?', value)
        if match:
            return dict(zip(('year', 'month', 'day'), (int(part) if part else None for part in match.groups())))
    return {}


def _date(value):
    value = _date_parts(value)
    try:
        return date(int(value['year']), int(value['month']), int(value.get('day') or value.get('date')))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def date_choices(show):
    start = _date(show.get('airedStart') or show.get('startDate'))
    end = _date(show.get('airedEnd') or show.get('endDate')) if resolved_media_status(show) == 'FINISHED' else None
    choices = []
    def month_date(value):
        value = _date_parts(value)
        return _date(dict(value, day=1, date=1)) if value else None
    month_start = month_date(show.get('airedStart') or show.get('startDate'))
    month_end = month_date(show.get('airedEnd') or show.get('endDate')) if resolved_media_status(show) == 'FINISHED' else None
    if not (start and end) and month_start and month_end and month_end >= month_start:
        choices.append(f'{_MONTHS[month_start.month - 1]} {month_start.year} - {_MONTHS[month_end.month - 1]} {month_end.year}'
                       if month_start.year != month_end.year else f'{_MONTHS[month_start.month - 1]} - {_MONTHS[month_end.month - 1]} {month_start.year}')
    if start:
        first = f'{start.day} {_MONTHS[start.month - 1]}'
        if end and end >= start:
            last = f'{end.day} {_MONTHS[end.month - 1]} {end.year}'
            choices.append(f'{first} - {last}' if start.year == end.year else f'{first} {start.year} - {last}')
            short = f'{_MONTHS[start.month - 1]} {start.year} - {_MONTHS[end.month - 1]} {end.year}'
            choices.append(short if start.year != end.year else f'{_MONTHS[start.month - 1]} - {_MONTHS[end.month - 1]} {start.year}')
        else:
            choices.append(f'{first} {start.year}')
    season = show.get('season') or {}
    if isinstance(season, dict):
        quarter = str(season.get('quarter') or season.get('name') or '').strip().title()
        year = season.get('year') or (start.year if start else None)
        if quarter in {'Spring', 'Summer', 'Fall', 'Winter'} and year:
            choices.append(f'{quarter} {year}')
    return tuple(dict.fromkeys(choices))


def _optional(show):
    values = []
    duration = show.get('durationMinutes') or show.get('duration')
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0:
        values.append(f'{duration:g}m/ep')
    studios = show.get('studios') or []
    if isinstance(studios, dict):
        studios = studios.get('nodes') or [edge.get('node') for edge in studios.get('edges') or [] if edge.get('isMain', True)]
    if isinstance(studios, str):
        studios = [studios]
    if not isinstance(studios, (list, tuple)):
        studios = []
    names = [value.get('name') if isinstance(value, dict) else value for value in studios if value]
    if names:
        values.append('Studio ' + ', '.join(str(name) for name in names if name))
    source = show.get('sourceMaterial') or show.get('source')
    if isinstance(source, str) and source and source.upper() not in {'UNKNOWN', 'OTHER'} and '://' not in source:
        values.append('Source ' + source.replace('_', ' ').title())
    return tuple(sanitize_terminal_text(value) for value in values)


def header_metadata(show, ttype='sub', **kwargs):
    parts = format_info_metadata_parts(show, ttype, **kwargs)
    years = show_years(show)
    choices = date_choices(show)
    season = next((value for value in choices if value.startswith(('Spring ', 'Summer ', 'Fall ', 'Winter '))), '')
    rich_dates = tuple(f"{value}  {season.split()[0]}" for value in choices if season and value != season)
    start = _date_parts(show.get('airedStart') or show.get('startDate'))
    end_date = _date_parts(show.get('airedEnd') or show.get('endDate'))
    first_year = str(start.get('year') or '') if isinstance(start, dict) else ''
    last_year = str(end_date.get('year') or '') if isinstance(end_date, dict) else ''
    compact_years = first_year
    if first_year.isdecimal() and last_year.isdecimal() and int(last_year) > int(first_year) and resolved_media_status(show) == 'FINISHED':
        compact_years += '-' + (last_year[-2:] if first_year[:2] == last_year[:2] else last_year)
    dates = tuple(dict.fromkeys((*rich_dates, *choices, compact_years, first_year)))
    dates = tuple(value for value in dates if value)
    if not dates:
        dates = (years,)
    extras = tuple(value for value in _optional(show) if not value.startswith(("Studio ", "Source ")))
    return _header_variants(parts, years, dates, extras)


@lru_cache(maxsize=256)
def _header_variants(parts, years, dates, extras):
    """Keyed by immutable rendered facts, not mutable title identity or width."""
    run_cache = {}
    def run(text, role):
        key = (text, role)
        if key not in run_cache:
            run_cache[key] = TextRun(text, role)
        return run_cache[key]
    base = tuple(run(text, role) for text, role in parts)
    labels = ('Watched', 'Seen', '') if any(role == 'muted' and text == 'Watched' for text, role in parts) else ('Watched',)
    variants = []
    for dates_text in (*dates, ''):
        for label in labels:
            for duration in (*extras, ''):
                runs = []
                skip_separator = False
                for text, role in parts:
                    if role == 'details' and text == years and years:
                        if dates_text:
                            runs.append(run(dates_text, role))
                        elif runs and runs[-1].role == 'metadata.separator':
                            runs.pop()
                        continue
                    if role == 'muted' and text == 'Watched':
                        if label:
                            runs.append(run(label, role))
                        else:
                            skip_separator = True
                        continue
                    if skip_separator and role == 'details':
                        text = text.lstrip()
                        skip_separator = False
                    runs.append(run(text, role))
                if duration:
                    anchor = next((index for index, run in enumerate(runs)
                                   if run.role == 'muted' and run.text in {'Watched', 'Seen', 'EP', 'AL EP', 'Local EP'}), None)
                    if anchor is None:
                        anchor = next((index for index, run in enumerate(runs)
                                       if run.role == 'details' and '/' in run.text and any(char.isdigit() for char in run.text)), None)
                    if anchor is None:
                        anchor = next((index for index, run in enumerate(runs) if run.text in {'SUB', 'DUB', 'RAW'}), len(runs) - 1)
                    end = next((index for index in range(anchor + 1, len(runs))
                                if runs[index].role == 'metadata.separator'), len(runs))
                    amount, suffix = duration.split('/', 1)
                    runs[end:end] = [run('  ', 'metadata.separator'), run(amount, 'details'), run('/' + suffix, 'muted')]
                variants.append(StyledText(tuple(runs)))
    return ResponsiveText(base, tuple(variants))


def with_production_context(context, show):
    """Quiet fifth-row additions; rendering drops whole optional fields if needed."""
    fields = [value for value in _optional(show) if value.startswith(('Studio ', 'Source '))]
    return '  '.join((context, *fields)) if context else '  '.join(fields)
