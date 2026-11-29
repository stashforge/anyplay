"""Display-only estimates from a provider's confirmed, dated episode catalogue."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
import math

from .episode_dates import episode_map
from .metadata import resolved_media_status


@dataclass(frozen=True)
class ReleasePrediction:
    day: date
    confidence: str
    weekdays: tuple[int, ...] = ()

    def overdue(self, today):
        return self.day < today


def _number(entry):
    try:
        value = float(entry.get('absolute_number') or entry.get('franchise_number') or entry.get('number') or 0)
        return value if math.isfinite(value) and value > 0 and value.is_integer() else None
    except (ValueError, TypeError):
        return None


def _next_weekday(day, weekdays):
    return day + timedelta(days=min((weekday - day.weekday()) % 7 or 7 for weekday in weekdays))


def predict_next_release(show, ttype='sub', *, today=None):
    """Recompute from current data; never move an overdue estimate past today.

    Missing dates, specials and gaps cannot stand in for regular consecutive
    releases. Date kinds and translations are never combined. A few observations
    yield only a tentative estimate; repeated weekday cycles strengthen it.
    """
    if resolved_media_status(show) != 'AIRING':
        return None
    today = today or date.today()
    entries = [(_number(entry), entry) for entry in episode_map(show, ttype).values()
               if entry.get('kind', 'episode') == 'episode']
    entries = sorted(((number, entry) for number, entry in entries if number is not None), key=lambda pair: pair[0])
    if len(entries) < 2:
        return None
    kind = entries[-1][1].get('date_kind')
    days = []
    previous_number = None
    for number, entry in reversed(entries[-16:]):
        if previous_number is not None and previous_number - number != 1:
            break
        if entry.get('date_kind') != kind:
            break
        try:
            day = date.fromisoformat(entry.get('date_iso') or '')
        except (ValueError, TypeError):
            break
        if day > today:
            return None
        days.append(day)
        previous_number = number
    days.reverse()
    if len(days) < 2 or any(a >= b for a, b in zip(days, days[1:])):
        # Same-day multi-episode uploads are not evidence of a daily schedule.
        return None
    if (days[-1] - days[-2]).days > 14:
        return None

    # Prefer the longest consistent recent pattern, but allow a new repeated
    # suffix to replace an older schedule after the provider changes weekdays.
    for count in range(len(days), 2, -1):
        recent = days[-count:]
        if (recent[-1] - recent[0]).days < 7:
            continue
        frequencies = Counter(day.weekday() for day in recent)
        weekdays = tuple(sorted(frequencies))
        if max(frequencies.values()) < 2:
            continue
        if all(_next_weekday(a, weekdays) == b for a, b in zip(recent, recent[1:])):
            confidence = 'observed' if min(frequencies.values()) >= 2 and count >= 4 else 'tentative'
            return ReleasePrediction(_next_weekday(days[-1], weekdays), confidence, weekdays)

    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    if len(days) == 2:
        return ReleasePrediction(days[-1] + timedelta(days=gaps[-1]), 'tentative')
    if gaps[-1] == gaps[-2] and gaps[-1] <= 14:
        confidence = 'observed' if len(gaps) >= 3 and len(set(gaps[-3:])) == 1 else 'tentative'
        return ReleasePrediction(days[-1] + timedelta(days=gaps[-1]), confidence)
    return None


def next_release_text(show, ttype='sub', *, today=None):
    today = today or date.today()
    prediction = predict_next_release(show, ttype, today=today)
    if prediction is None:
        return ''
    if prediction.overdue(today):
        return 'Next expected unknown'
    weekdays = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
    months = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
    day = prediction.day
    value = f'{weekdays[day.weekday()]}, {day.day} {months[day.month - 1]}'
    if day.year != today.year:
        value += f' {day.year}'
    tentative = ' (tentative)' if prediction.confidence == 'tentative' else ''
    return f'Next expected {value}{tentative}'
