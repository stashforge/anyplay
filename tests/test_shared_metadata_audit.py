"""Cross-screen metadata decisions remain independent of provider spelling."""
import pytest

from media_cli.core.terminal import strip_ansi
from media_cli.domain.metadata import anime_status_label, resolved_media_status, show_years
from media_cli.ui.info_panel import buildEpStr, buildYearStr
from media_cli.ui.metadata_styles import metadata_content


@pytest.mark.parametrize('source,expected', [
    ('ONGOING', 'AIRING'), ('Currently Airing', 'AIRING'),
    ('Finished Airing', 'FINISHED'), ('NOT_YET_AIRED', 'UPCOMING'),
    ('NOT_YET_RELEASED', 'UPCOMING'), ('CANCELED', 'CANCELLED'),
])
def test_status_aliases_keep_label_and_role_consistent(source, expected):
    show = {'status': source}
    assert resolved_media_status(show) == expected
    assert strip_ansi(anime_status_label(show)) == expected
    assert metadata_content(((expected, 'metadata.status'),)).runs[0].role != 'secondary'


def test_provider_authority_is_shared_by_info_header_and_years():
    from media_cli.ui.info_screen import _build_content
    show = {'name': 'Example', '_provider': 'lucifer', 'type': 'ONA',
            'status': 'RELEASING', '_anilist_status': 'FINISHED',
            'airedStart': '2026-01-03'}
    assert strip_ansi(anime_status_label(show)) == 'AIRING'
    assert show_years(show) == buildYearStr(show) == '2026 -'
    info = strip_ansi('\n'.join(_build_content(show, 100)))
    assert 'AIRING' in info
    assert 'Finished' not in info


def test_anilist_authority_is_shared_by_header_and_years():
    show = {'status': 'FINISHED', '_anilist_status': 'RELEASING',
            'airedStart': {'year': 2026}}
    assert strip_ansi(anime_status_label(show)) == 'AIRING'
    assert show_years(show) == '2026 -'


def test_progress_helper_uses_requested_translation_catalogue():
    show = {'_local_progress': 2, 'episodeCount': 12,
            'availableEpisodes': {'sub': 24, 'dub': 12}}
    assert strip_ansi(buildEpStr(show, 'dub')) == 'Watched 2/12'
    assert strip_ansi(buildEpStr(show, 'sub')) == 'Watched 2'


def test_info_reuses_provider_genres_fallback():
    from media_cli.ui.info_screen import _build_content
    text = strip_ansi('\n'.join(_build_content({'name': 'Example', '_provider_genres': ['Action', 'Martial Arts']}, 100)))
    assert 'Action • Martial Arts' in text


def test_header_cache_tracks_title_alternate_genres_and_provider(monkeypatch):
    from media_cli.ui import info_panel
    from unittest.mock import Mock
    info_panel.invalidate_panel_cache()
    monkeypatch.setattr(info_panel, 'prepare_show_display_state', lambda *a, **kw: None)
    monkeypatch.setattr(info_panel, 'get_show_display_title', lambda s: s['name'])
    monkeypatch.setattr(info_panel, 'get_display_titles', lambda s, title: s.get('englishName', ''))
    render = Mock(side_effect=lambda show, **kw: [show['name'], show.get('englishName') or str(show.get('genres')), 'meta'])
    monkeypatch.setattr(info_panel, 'render_header_card', render)
    show = {'_id': 'same', '_provider': 'one', 'name': 'Old', 'genres': ['Action'], '_local_progress': 0}
    def panel():
        result = []
        info_panel.build_info_panel(show, 'sub', 100, result)
        return result
    assert panel()[0] == 'Old'
    panel()
    assert render.call_count == 1
    show['name'] = 'New'
    assert panel()[0] == 'New'
    show['genres'] = ['Magic']
    assert 'Magic' in panel()[1]
    show['englishName'] = 'Alternate'
    assert panel()[1] == 'Alternate'
    show['_provider'] = 'two'
    panel()
    assert render.call_count == 5
    info_panel.invalidate_panel_cache()


@pytest.mark.parametrize('score,expected', [('8.28', '⋆ 8.3'), (8.28, '⋆ 8.3'), ('unknown', ''), (True, ''), (float('nan'), '')])
def test_info_rating_matches_shared_header_and_handles_missing_scores(score, expected):
    from media_cli.ui.info_screen import _build_content
    from media_cli.domain.metadata import format_info_metadata_line
    row = {'name': 'Example', 'score': score}
    info = strip_ansi('\n'.join(_build_content(row, 100)))
    assert '★' not in info
    if expected:
        assert expected in info
        assert expected in strip_ansi(format_info_metadata_line(row))
    else:
        assert '⋆' not in info


def test_iso_provider_dates_have_same_rich_header_as_normalized_dates():
    from media_cli.ui.responsive_metadata import date_choices, header_metadata
    from media_cli.ui.styled_text import resolve_responsive_text
    iso = {'status': 'FINISHED', 'airedStart': '2021-07-06', 'airedEnd': '2021-09-21'}
    normalized = dict(iso, airedStart={'year': 2021, 'month': 7, 'date': 6},
                      airedEnd={'year': 2021, 'month': 9, 'date': 21})
    assert date_choices(iso) == date_choices(normalized)
    for width in (40, 60, 80, 120, 200):
        assert resolve_responsive_text(header_metadata(iso), width).text == resolve_responsive_text(header_metadata(normalized), width).text


def test_info_countdown_uses_absolute_airing_and_hides_available_episode(monkeypatch):
    from media_cli.ui.info_screen import _build_content
    monkeypatch.setattr('media_cli.domain.metadata.time.time', lambda: 10000)
    row = {'name': 'Example', '_next_airing_ep': 3, '_next_airing_time': 86400,
           '_next_airing_at': 13600, 'availableEpisodes': {'sub': 2}}
    text = strip_ansi('\n'.join(_build_content(row, 100)))
    assert 'in 1h' in text and 'in 1d' not in text
    row['availableEpisodes']['sub'] = 3
    assert 'Next Episode' not in strip_ansi('\n'.join(_build_content(row, 100)))


def test_info_retains_zero_anilist_progress():
    from media_cli.ui.info_screen import _build_content
    row = {'name': 'Example', '_anilist_list': 'CURRENT', '_anilist_progress': 0, 'episodeCount': 12}
    assert '0/12 eps' in strip_ansi('\n'.join(_build_content(row, 100)))


@pytest.mark.parametrize('status', ['RELEASING', 'ONGOING', 'Currently Airing', 'AIRING'])
def test_airing_aliases_share_availability_and_untrusted_total_policy(status):
    from media_cli.domain.metadata import format_available_episodes, format_progress
    row = {'_provider': 'animexin', 'type': 'ONA', 'status': status, 'episodeCount': 35,
           'availableEpisodes': {'sub': 35}, '_local_progress': 34}
    assert strip_ansi(format_available_episodes(row)) == 'Avail 35'
    assert strip_ansi(format_progress(row)) == 'Watched 34'


def test_history_metadata_refresh_copies_production_without_touching_progress():
    from copy import deepcopy
    from media_cli.domain.metadata import apply_provider_metadata_to_history_show
    row = {'name': 'Example', '_local_progress': 5, 'watched_episodes': ['1', '2'], 'durationMinutes': 20}
    incoming = {'durationMinutes': 24, 'studios': ['Studio'], 'sourceMaterial': 'LIGHT_NOVEL'}
    assert apply_provider_metadata_to_history_show(row, incoming)
    assert all(row[key] == value for key, value in incoming.items())
    assert row['_local_progress'] == 5 and row['watched_episodes'] == ['1', '2']
    incoming['studios'].append('Other')
    assert row['studios'] == ['Studio']
    snapshot = deepcopy(row)
    assert not apply_provider_metadata_to_history_show(row, {key: row[key] for key in ('durationMinutes', 'studios', 'sourceMaterial')})
    assert row == snapshot


@pytest.mark.parametrize('ttype', ['sub', 'dub'])
def test_search_history_details_episodes_and_downloads_share_prepared_metadata(monkeypatch, ttype):
    from copy import deepcopy
    from media_cli.app.search_results_view import build_search_results_view
    from media_cli.app.history_menu_view import build_history_items
    from media_cli.app.details_menu_view import build_details_menu_view, DetailsMenuOption
    from media_cli.app.episode_menu_view import build_episode_menu_view, EpisodeMenuOption
    from media_cli.ui.styled_text import resolve_responsive_text
    from media_cli.ui import library_info
    monkeypatch.setattr(library_info, 'prepare_show_display_state', lambda *a, **kw: None)
    row = {'_id': 'same', '_provider': 'anipm', 'name': 'Example', 'englishName': 'Alternate',
           '_local_progress': 3, '_sync_enabled': False, 'episodeCount': 12,
           'status': 'Finished Airing', 'type': 'TV', 'score': '8.28',
           'airedStart': '2021-07-06', 'airedEnd': '2021-09-21', 'durationMinutes': 24,
           'genres': ['Comedy'], 'availableEpisodes': {'sub': 12, 'dub': 12}}
    for progress in (3, 4):
        row['_local_progress'] = progress
        before = deepcopy(row)
        search = build_search_results_view([row], provider_id='anipm', provider_name='AniPM',
            query='Example', ttype=ttype, prompt='Results').items[0].details
        history = build_history_items([{'show': row, 'translation_type': ttype, 'has_new_release': False}])[0].details
        details = build_details_menu_view(row, [DetailsMenuOption('play', 'Play')],
            view_id='details', image_key='same', ttype=ttype).details
        episodes = build_episode_menu_view(row, [EpisodeMenuOption('1', 'Episode 1')],
            view_id='episodes', image_key='same', ttype=ttype).details
        downloads = build_details_menu_view(row, [DetailsMenuOption('play', 'Play')],
            view_id='downloads', image_key='same', ttype=ttype, local_only=True).details
        texts = [resolve_responsive_text(value.metadata, 199).text for value in (search, history, details, episodes, downloads)]
        assert len(set(texts)) == 1
        for expected in (f'Watched {progress}/12', '⋆ 8.3', '6 Jul - 21 Sep 2021', '24m/ep', ttype.upper()):
            assert expected in texts[0]
        assert row == before
        library = strip_ansi(' '.join(library_info.library_info_lines(row, ttype, 200)[2:4]))
        assert library == strip_ansi(' '.join(library_info.library_info_lines(row, ttype, 200, local_only=False)[2:4]))
        for expected in (f'{progress}/12', '⋆ 8.3', '6 Jul 2021', '24m'):
            assert expected in library


def test_iso_month_precision_matches_fuzzy_dates_without_invented_day():
    from media_cli.ui.responsive_metadata import date_choices
    row = {'status': 'FINISHED', 'airedStart': '2020-10', 'airedEnd': '2021-03'}
    assert date_choices(row) == ('Oct 2020 - Mar 2021',)
