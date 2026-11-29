"""Release estimates follow observations, never become release evidence."""
from copy import deepcopy
from datetime import date

import pytest

from media_cli.domain.release_prediction import predict_next_release, next_release_text


def title(days, *, status='RELEASING'):
    episodes = {str(i): {'id': str(i), 'number': i, 'kind': 'episode',
                         'date_iso': day, 'date_kind': 'posted'}
                for i, day in enumerate(days, 1)}
    return {'_provider': 'animexin', 'status': status, 'type': 'ONA',
            '_episodes_map_by_ttype': {'sub': episodes}}


def test_consecutive_weekdays_repeat_one_then_six_day_gaps():
    show = title(['2026-11-12', '2026-11-13', '2026-11-19', '2026-11-20'])
    estimate = predict_next_release(show, today=date(2026, 11, 20))
    assert estimate.day == date(2026, 11, 26)
    assert estimate.weekdays == (3, 4)
    assert estimate.confidence == 'observed'
    show['_episodes_map_by_ttype']['sub']['5'] = {'id': '5', 'number': 5, 'date_iso': '2026-11-26', 'date_kind': 'posted'}
    assert predict_next_release(show, today=date(2026, 11, 26)).day == date(2026, 11, 27)


def test_tentative_early_estimate_is_replaced_after_next_confirmed_episode():
    show = title(['2026-11-12', '2026-11-13'])
    assert predict_next_release(show, today=date(2026, 11, 13)).day == date(2026, 11, 14)
    assert 'tentative' in next_release_text(show, today=date(2026, 11, 13))
    assert next_release_text(show, today=date(2026, 11, 18)) == 'Next expected unknown'
    show['_episodes_map_by_ttype']['sub']['3'] = {'id': '3', 'number': 3, 'date_iso': '2026-11-19', 'date_kind': 'posted'}
    assert predict_next_release(show, today=date(2026, 11, 19)).day == date(2026, 11, 20)


def test_next_date_does_not_roll_forward_after_it_passes():
    show = title(['2026-11-05', '2026-11-12', '2026-11-19', '2026-11-26'])
    estimate = predict_next_release(show, today=date(2026, 12, 9))
    assert estimate.day == date(2026, 12, 3)
    assert next_release_text(show, today=date(2026, 12, 9)) == 'Next expected unknown'


@pytest.mark.parametrize('days,next_day', [
    (['2026-11-03', '2026-11-06', '2026-11-10', '2026-11-13'], '2026-11-17'),
    (['2026-11-01', '2026-11-08', '2026-11-15', '2026-11-22'], '2026-11-29'),
    (['2026-11-01', '2026-11-02', '2026-11-03', '2026-11-04'], '2026-11-05'),
])
def test_other_repeat_patterns(days, next_day):
    estimate = predict_next_release(title(days), today=date.fromisoformat(days[-1]))
    assert estimate.day == date.fromisoformat(next_day)
    assert estimate.confidence == 'observed'


@pytest.mark.parametrize('days', [
    [], ['2026-11-19'], ['2026-11-19', '2026-11-19'],
    ['2026-11-12', '2026-11-13', '2026-11-19', '2026-11-21'],
    ['2026-11-20', '2026-11-19'], ['2026-10-01', '2026-11-19'],
    ['2026-11-19', 'invalid'], ['2026-11-19', '2026-12-10'],
])
def test_incomplete_batch_irregular_and_future_dates_are_not_predictions(days):
    assert predict_next_release(title(days), today=date(2026, 11, 27)) is None


@pytest.mark.parametrize('status', ['FINISHED', 'HIATUS', 'CANCELLED', 'NOT_YET_RELEASED'])
def test_non_airing_titles_never_predict(status):
    assert predict_next_release(title(['2026-11-12', '2026-11-19'], status=status)) is None


def test_translation_and_date_kind_are_separate_and_source_is_unchanged():
    show = title(['2026-11-12', '2026-11-19'])
    before = deepcopy(show)
    assert predict_next_release(show, 'dub') is None
    assert predict_next_release(show, today=date(2026, 11, 19)) is not None
    assert show == before
    show['_episodes_map_by_ttype']['sub']['1']['date_kind'] = 'aired'
    assert predict_next_release(show, today=date(2026, 11, 19)) is None


def test_missing_episode_or_date_breaks_a_contiguous_series():
    show = title(['2026-11-05', '2026-11-12', '2026-11-19'])
    del show['_episodes_map_by_ttype']['sub']['2']
    assert predict_next_release(show, today=date(2026, 11, 19)) is None


def test_new_repeated_weekdays_can_replace_an_old_pattern():
    show = title(['2026-10-29', '2026-10-30', '2026-11-05', '2026-11-06',
                  '2026-11-12', '2026-11-14', '2026-11-19', '2026-11-21'])
    prediction = predict_next_release(show, today=date(2026, 11, 21))
    assert prediction.weekdays == (3, 5)
    assert prediction.day == date(2026, 11, 26)


def test_estimate_is_added_to_header_context_without_notification_state():
    from media_cli.domain.episode_dates import with_latest_episode_date
    from unittest.mock import patch
    show = title(['2026-11-12', '2026-11-13', '2026-11-19', '2026-11-20'])
    with patch('media_cli.domain.release_prediction.date') as clock:
        clock.today.return_value = date(2026, 11, 20)
        clock.fromisoformat.side_effect = date.fromisoformat
        context = with_latest_episode_date('AnimeXin', show)
    assert 'Next expected Thu, 26 Nov' in context
    assert '_release_notification' not in show
