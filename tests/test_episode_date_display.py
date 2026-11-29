from datetime import date
import pytest
from media_cli.domain.episode_dates import latest_episode_date, episode_date_text
from media_cli.app.episode_menu_view import EpisodeMenuOption, build_episode_menu_view
from media_cli.app.details_menu_view import build_details_menu_view


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    from media_cli.domain import episode_dates
    class Today(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 27)
    monkeypatch.setattr(episode_dates, 'date', Today)


def show_with_dates():
    return {'_id': 'example', '_provider': 'animexin', 'name': 'Example', 'status': 'RELEASING', '_local_progress': 0,
            '_episode_ids_ttype': 'sub', '_episodes_map_by_ttype': {'sub': {
                'one': {'id': 'one', 'number': 1, 'date': 'November 19, 2026', 'date_iso': '2026-11-19', 'date_kind': 'posted'},
                'two': {'id': 'two', 'number': 2, 'date': 'November 20, 2026', 'date_iso': '2026-11-20', 'date_kind': 'posted'},
            }}}


def test_latest_uses_episode_number_not_dictionary_order_or_date_recency():
    show = show_with_dates()
    episodes = show['_episodes_map_by_ttype']['sub']
    episodes['one']['date_iso'] = '2026-11-25'
    assert latest_episode_date(show) == 'Last release 20 Nov'
    assert latest_episode_date(show, 'dub') == ''


def test_missing_latest_date_does_not_mislabel_an_older_episode():
    show = show_with_dates()
    show['_episodes_map_by_ttype']['sub']['three'] = {'id': 'three', 'number': 3}
    assert latest_episode_date(show) == ''
    assert episode_date_text({'date': 'Unknown', 'date_kind': 'posted'}) == ''


def test_episode_hints_keep_each_date_with_watched_and_download_status():
    view = build_episode_menu_view(show_with_dates(), [EpisodeMenuOption('one', '1', watched=True),
                                                     EpisodeMenuOption('two', '2', downloaded=True)],
                                   view_id='episodes', image_key='cover', ttype='sub', show_cover=False)
    assert view.items[0].hint_text == 'Posted 19 Nov 2026 • watched'
    assert view.items[1].hint_text == 'Posted 20 Nov 2026 • ready to watch'
    assert 'Last release 20 Nov' in view.info_context


def test_details_header_contains_latest_date_without_changing_progress(monkeypatch):
    from media_cli.core import network
    monkeypatch.setattr(network, 'is_confirmed_offline', lambda: False)
    show = show_with_dates()
    view = build_details_menu_view(show, (), view_id='details', image_key='cover', ttype='sub', show_cover=False)
    assert 'Last release 20 Nov' in view.info_context
    assert show['_local_progress'] == 0


def test_date_kind_and_raw_source_date_are_preserved_without_conversion():
    assert episode_date_text({'date': '20 November', 'date_kind': 'aired'}) == 'Aired 20 November'
    assert episode_date_text({'date': '2026-11-20', 'date_kind': 'released'}) == 'Released 2026-11-20'


@pytest.mark.parametrize('iso,expected', [
    ('2026-11-27', 'Last release today'), ('2026-11-26', 'Last release yesterday'),
    ('2026-11-24', 'Last release 3d ago'), ('2026-11-20', 'Last release 20 Nov'),
    ('2025-11-20', 'Last release 20 Nov 2025'), ('2026-11-28', ''),
])
def test_header_relative_dates(iso, expected):
    assert episode_date_text({'date_iso': iso}, latest=True) == expected


def test_finished_title_hides_last_release_but_episode_keeps_absolute_date():
    show = show_with_dates()
    show['status'] = 'FINISHED'
    assert latest_episode_date(show) == ''
    assert episode_date_text(show['_episodes_map_by_ttype']['sub']['two']) == 'Posted 20 Nov 2026'


def test_context_preserves_two_spaces_between_fields():
    from media_cli.ui.library_info import context_content, finish_info_panel
    from media_cli.core.terminal import strip_ansi
    value = 'AnimeXin  Last release 3d ago  Activity 1h ago'
    assert context_content(value).text == value
    lines = finish_info_panel(('Title', 'Alt', 'Meta'), 'Action', value, 160)
    assert strip_ansi(lines[-1]) == value
