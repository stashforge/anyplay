from types import SimpleNamespace

import pytest

from media_cli.services import watch_order as service


MARKUP = '''<h2>Example Watch Order</h2><table>
<tr data-id="10" data-anilist-id="20"><td><span class="wo_title">Example &amp; Friends</span>
<span class="wo_meta">Jan 1, 2000 | TV | 12ep × 24min. | ★8.1</span></td></tr>
<tr data-id="11"><td><span class="wo_title">Example Special</span>
<span class="wo_meta">Feb 1, 2000 | Special | 1ep × 10min.</span></td></tr>
<tr data-id="10"><td><span class="wo_title">Duplicate</span></td></tr></table>'''


def test_chiaki_page_preserves_release_order_and_distinct_database_ids():
    order = service.parse_order(MARKUP, 10)
    assert order.title == 'Example'
    assert [entry.mal_id for entry in order.entries] == [10, 11]
    assert order.entries[0].anilist_id == 20
    assert order.entries[1].anilist_id is None
    assert order.entries[0].title == 'Example & Friends'
    assert order.entries[0].aired == 'Jan 1, 2000'
    assert 'release order' in service.order_lines(order)[0]


@pytest.mark.parametrize('markup', ['', '<h1>Access denied</h1>', MARKUP.replace('data-id="10"', 'data-id="12"')])
def test_invalid_unrelated_or_blocked_pages_are_not_valid_orders(markup):
    with pytest.raises(service.WatchOrderError):
        service.parse_order(markup, 10)


@pytest.mark.parametrize('query', ['1', 'mal:0', 'mal:-1', 'anilist:0', ''])
def test_invalid_and_ambiguous_numeric_inputs_do_not_fetch(monkeypatch, query):
    monkeypatch.setattr(service, '_get', lambda *a: pytest.fail('Invalid ID made a request'))
    monkeypatch.setattr(service, '_anilist', lambda **kw: pytest.fail('Invalid ID made a request'))
    with pytest.raises(service.WatchOrderError):
        service.resolve_target(query)


def test_mal_id_is_direct_and_anilist_id_is_mapped(monkeypatch):
    calls = []
    monkeypatch.setattr(service, '_anilist', lambda **kw: calls.append(kw) or [{'id': 20, 'idMal': 10, 'title': {'romaji': 'Example'}}])
    assert service.resolve_target('mal:10') == 10
    assert calls == []
    assert service.resolve_target('anilist:20') == 10
    assert calls == [{'anilist_id': 20}]


def test_title_query_requires_choice_when_ambiguous(monkeypatch):
    monkeypatch.setattr(service, '_anilist', lambda **kw: [
        {'id': 20, 'idMal': 10, 'title': {'romaji': 'Example TV'}},
        {'id': 21, 'idMal': 11, 'title': {'romaji': 'Example Movie'}},
    ])
    with pytest.raises(service.AmbiguousTitle) as exc:
        service.resolve_target('Example')
    assert len(exc.value.matches) == 2
    assert service.resolve_target('Example TV') == 10


def test_success_cache_never_fetches_twice(monkeypatch):
    service._cache.clear()
    calls = []
    monkeypatch.setattr(service, '_get', lambda url: calls.append(url) or MARKUP)
    assert service.fetch_order(10) == service.fetch_order(10)
    assert len(calls) == 1
    service._cache.clear()


def test_cli_parses_without_starting_media_application():
    from media_cli.cli.args import parse_cli_args
    args, _ = parse_cli_args(['order', 'mal:10'])
    assert args.command == 'order' and args.order_query == ['mal:10']


def test_cli_prints_order_and_ambiguity_safely(monkeypatch, capsys):
    from media_cli.cli import watch_order as command
    monkeypatch.setattr(command, 'resolve_target', lambda _: 10)
    monkeypatch.setattr(command, 'fetch_order', lambda _: service.parse_order(MARKUP, 10))
    assert command.handle_order_command(SimpleNamespace(order_query=['mal:10'])) == 0
    assert '1. Example & Friends' in capsys.readouterr().out
    def ambiguous(_):
        raise service.AmbiguousTitle([{'mal': 10, 'anilist': 20, 'title': 'Example'}])
    monkeypatch.setattr(command, 'resolve_target', ambiguous)
    assert command.handle_order_command(SimpleNamespace(order_query=['Example'])) == 2
    assert 'Example\n  anilist:20\n' in capsys.readouterr().out


def test_ui_view_keeps_release_order_and_return_actions():
    from media_cli.app.watch_order import build_order_view
    view = build_order_view(service.parse_order(MARKUP, 10))
    assert view.screen_title == 'Watch order · release order'
    assert [item.id for item in view.items] == ['order:10', 'order:11']
    assert [item.label_text for item in view.items] == ['1. Example & Friends', '2. Example Special']
    assert any(action.id == 'back' for action in view.actions)


def test_details_action_uses_copy_and_returns_without_tracking_changes(monkeypatch):
    from media_cli import app_core
    from media_cli.app.watch_order import open_watch_order
    show = {'_id': 'provider-id', 'name': 'Example', '_local_progress': 4}
    def mal(copy):
        copy['malId'] = 10
        return 10
    monkeypatch.setattr(app_core, 'get_show_mal_id', mal)
    monkeypatch.setattr(app_core, 'with_loading', lambda msg, fn: fn())
    monkeypatch.setattr('media_cli.app.watch_order.fetch_order', lambda _: service.parse_order(MARKUP, 10))
    monkeypatch.setattr('media_cli.ui.view_picker.run_view_session', lambda *a, **kw: None)
    assert open_watch_order(SimpleNamespace(plain_mode=False), SimpleNamespace(), show) == 'DETAILS'
    assert show == {'_id': 'provider-id', 'name': 'Example', '_local_progress': 4}


def test_real_terminal_watch_order_returns_to_caller_with_selection(tmp_path):
    from test_ui_view_terminal import Terminal
    script = f'''
from media_cli.services.watch_order import parse_order
from media_cli.app.watch_order import build_order_view
from media_cli.ui.view_session import ViewSession, ExitSession
order = parse_order({MARKUP!r}, 10)
session = ViewSession(build_order_view(order), lambda event: ExitSession('back') if event.kind in ('back', 'quit') else None)
result = run_view_session(flags, ui, session, poster_manager=manager)
finish(dict(result=result, selected=session.position.selected_id))
'''
    with Terminal(tmp_path, script) as terminal:
        terminal.send_after(b'Jan 1, 2000', b'\x1b[B\x1b')
        assert terminal.result() == {'result': 'back', 'selected': 'order:11'}


def test_real_details_menu_opens_order_and_returns_without_changing_episode(tmp_path):
    from test_ui_view_terminal import Terminal
    from test_details_menu_terminal import menu_script
    script = menu_script().replace('_local_progress=0)', '_local_progress=0, malId=10)')
    script = script.replace('state = handle_action_menu_state(', f'''
from media_cli.services.watch_order import parse_order
import media_cli.app.watch_order as order_menu
order_menu.fetch_order = lambda mal: parse_order({MARKUP!r}, mal)
state = handle_action_menu_state(''')
    with Terminal(tmp_path, script) as terminal:
        terminal.send_after(b'OP/ED Songs', b'/Watch order\r')
        terminal.send_after(b'Jan 1, 2000', b'\x1b')
        result = terminal.result()
        assert result['state'] == 'DETAILS'
        assert result['episode'] == '1'


def test_colon_in_anime_title_is_not_mistaken_for_database_prefix(monkeypatch):
    requests = []
    monkeypatch.setattr(service, '_anilist', lambda **kw: requests.append(kw) or [
        {'idMal': 10, 'title': {'romaji': 'Example: Movie'}}])
    assert service.resolve_target('Example: Movie') == 10
    assert requests == [{'search': 'Example: Movie'}]


def test_order_output_mutes_only_details_and_omits_unknown_episode_values():
    order = service.WatchOrder('Example', (
        service.OrderEntry(1, None, 'Upcoming', '2027', 'TV', '0ep × ? min.'),
        service.OrderEntry(2, None, 'Known', '2026', 'TV', '12ep × ? min.'),
    ))
    plain = '\n'.join(service.order_lines(order))
    assert '0ep' not in plain and '?' not in plain and '12ep' in plain
    assert '\033' not in plain
    colored = service.order_lines(order, color=True)
    assert colored[3] == '1. Upcoming'
    assert colored[1].startswith('\033[38;5;240m')
    assert colored[4].startswith('\033[38;5;240m')


def test_rate_limit_reports_http_status_and_retry_delay(monkeypatch):
    from urllib.error import HTTPError
    def limited(*args, **kwargs):
        raise HTTPError('https://chiaki.site/', 429, 'Too Many Requests', {'Retry-After': '32400'}, None)
    monkeypatch.setattr(service, 'urlopen', limited)
    with pytest.raises(service.WatchOrderError, match='HTTP 429.*9h'):
        service._get('https://chiaki.site/')


def test_order_menu_has_no_duplicate_hint_or_filler():
    from media_cli.app.watch_order import build_order_view
    from media_cli.ui.view_model import Blank
    view = build_order_view(service.parse_order(MARKUP, 10))
    assert not view.info_context and not view.extra_details
    for item in view.items:
        assert not item.hint
        assert item.details.secondary is Blank
        assert item.extra_details == item.reference.aired
        assert item.footer_context[0].startswith('MAL ')


def test_saved_real_page_fields_without_network():
    from pathlib import Path
    order = service.parse_order(Path(__file__).with_name('fixtures').joinpath('chiaki/grand_blue.html').read_text(), 37105)
    released, upcoming = order.entries[0], order.entries[-1]
    assert released.alternate_title == 'Grand Blue Dreaming'
    assert released.cover == 'https://chiaki.site/media/a/09/37105.jpg'
    assert released.score == 8.44
    assert released.duration_minutes == 24 and released.episode_count == 12
    assert upcoming.alternate_title == 'Grand Blue Dreaming Season 4'
    assert upcoming.score is None and upcoming.duration_minutes is None and upcoming.episode_count is None
    assert upcoming.aired == ''
    from media_cli.app.watch_order import build_order_view
    view = build_order_view(order)
    assert view.items[0].image.url == released.cover
    assert view.items[0].details.secondary.parts == ('Grand Blue Dreaming',)
    assert any(action.id == 'information' for action in view.actions)


def test_persistent_order_reuses_franchise_for_other_season(monkeypatch):
    service._cache.clear()
    calls = []
    monkeypatch.setattr(service, '_get', lambda url: calls.append(url) or MARKUP)
    first = service.fetch_order(10)
    service._cache.clear()  # Simulate another process/session.
    assert service.fetch_order(11) == first
    assert len(calls) == 1
    service._cache.clear()


def test_persistent_cooldown_prevents_followup_network(monkeypatch):
    service._cache.clear()
    calls = []
    def limited(url):
        calls.append(url)
        raise service.WatchOrderError('HTTP 429. Retry after 9h.', retry_after=32400)
    monkeypatch.setattr(service, '_get', limited)
    with pytest.raises(service.WatchOrderError, match='429'):
        service.fetch_order(10)
    with pytest.raises(service.WatchOrderError, match='rate limiting'):
        service.fetch_order(11)
    assert len(calls) == 1


def test_info_fetches_on_demand_and_caches_without_tracking(monkeypatch):
    from media_cli.app.watch_order import load_entry_info
    from media_cli.core import anilist
    calls = []
    monkeypatch.setattr(anilist, 'fetch_anilist_by_ids', lambda *a, **kw: calls.append(kw) or [
        {'_id': '20', 'aniListId': 20, 'malId': 10, 'description': 'Full synopsis', 'genres': ['Comedy']}])
    entry = service.parse_order(MARKUP, 10).entries[0]
    assert load_entry_info(entry)['description'] == 'Full synopsis'
    assert load_entry_info(entry)['genres'] == ['Comedy']
    assert len(calls) == 1
    assert calls[0]['anilist_ids'] == [20]


def test_info_falls_back_to_mal_when_anilist_unavailable(monkeypatch):
    from media_cli.app.watch_order import load_entry_info
    from media_cli.core import anilist
    from media_cli.services import tenrai
    monkeypatch.setattr(anilist, 'fetch_anilist_by_ids', lambda *a, **kw: [])
    calls = []
    monkeypatch.setattr(tenrai, 'fetch_titles', lambda ids: calls.append(ids) or [{'malId': 10, 'description': 'MAL synopsis'}])
    assert load_entry_info(service.parse_order(MARKUP, 10).entries[0])['description'] == 'MAL synopsis'
    assert calls == [[10]]


@pytest.mark.parametrize('row,automatic', [
    ({'_id': 'local', 'malId': 10}, True),
    ({'_id': 'local', 'aniListId': 20}, True),
    ({'_id': 'local', 'malId': 10, 'aniListId': 99}, False),
    ({'_id': '20', 'name': 'Same name'}, False),
])
def test_open_requires_verified_tracker_match_or_manual_picker(monkeypatch, row, automatic):
    from media_cli import app_core
    from media_cli.app.watch_order import open_entry
    from media_cli.services import catalog
    from media_cli.app import search_results_controller
    monkeypatch.setattr(app_core, 'with_loading', lambda label, fn, *a: fn(*a))
    monkeypatch.setattr(catalog, 'get_show_by_id', lambda *a, **kw: None)
    monkeypatch.setattr(catalog, 'search_anime', lambda *a, **kw: [row])
    manual = []
    monkeypatch.setattr(search_results_controller, 'run_search_results', lambda *a, **kw:
        manual.append(kw) or SimpleNamespace(kind='back'))
    result = open_entry(SimpleNamespace(), SimpleNamespace(), service.parse_order(MARKUP, 10).entries[0], 'anipm', 'sub')
    assert (result is row) == automatic
    assert bool(manual) != automatic
    if manual:
        assert manual[0]['auto_single'] is False


def test_terminal_i_fetches_info_and_returns_to_same_selection(tmp_path):
    from test_ui_view_terminal import Terminal
    script = f'''
import json
from types import SimpleNamespace
from media_cli.context import CliFlags, UiState
from media_cli import app_core
from media_cli.services.watch_order import parse_order
import media_cli.app.watch_order as menu
import media_cli.ui.info_screen as overlay
calls = []
app_core.get_show_mal_id = lambda show: 10
app_core.with_loading = lambda label, fn, *args: fn(*args)
menu.fetch_order = lambda mal: parse_order({MARKUP!r}, mal)
menu.load_entry_info = lambda entry: calls.append(entry.mal_id) or {{'name': entry.title}}
overlay.show_info_screen = lambda show, **kwargs: terminal_marker('INFO_LOADED')
result = menu.open_watch_order(CliFlags(show_image=False), UiState(), {{'name': 'Source', 'malId': 10}})
print('RESULT:' + json.dumps({{'result': result, 'calls': calls}}) + 'END_RESULT', flush=True)
'''
    with Terminal(tmp_path, script) as terminal:
        terminal.send_after(b'Jan 1, 2000', b'\x1b[B')
        terminal.send_after(b'Feb 1, 2000', b'i')
        terminal.send_after(b'INFO_LOADED', b'\x1b')
        result = terminal.result()
        assert result['calls'] == [11]
        assert result['result'] == 'DETAILS'


def test_direct_id_open_does_not_search(monkeypatch):
    from media_cli import app_core
    from media_cli.app.watch_order import open_entry
    from media_cli.services import catalog
    row = {'_id': '20', 'aniListId': 20, 'malId': 10}
    monkeypatch.setattr(app_core, 'with_loading', lambda label, fn: fn())
    monkeypatch.setattr(catalog, 'get_show_by_id', lambda identity, **kw: row)
    monkeypatch.setattr(catalog, 'search_anime', lambda *a, **kw: pytest.fail('Unnecessary title search'))
    assert open_entry(SimpleNamespace(), SimpleNamespace(), service.parse_order(MARKUP, 10).entries[0], 'anikoto', 'sub') is row


def test_terminal_unverified_single_result_requires_manual_enter(tmp_path):
    from test_ui_view_terminal import Terminal
    script = '''
import json
from media_cli.context import CliFlags, UiState
from media_cli import app_core
from media_cli.services.watch_order import OrderEntry
from media_cli.services import catalog
from media_cli.app.watch_order import open_entry
app_core.with_loading = lambda label, fn: fn()
catalog.get_show_by_id = lambda *a, **kw: None
catalog.search_anime = lambda *a, **kw: [{'_id': 'provider-only', 'name': 'Manual candidate', '_provider': 'anipm'}]
result = open_entry(CliFlags(show_image=False), UiState(), OrderEntry(10, 20, 'Query', '', 'TV', ''), 'anipm', 'sub')
print('RESULT:' + json.dumps({'id': result['_id'] if result else None}) + 'END_RESULT', flush=True)
'''
    with Terminal(tmp_path, script) as terminal:
        terminal.send_after(b'Manual candidate', b'\r')
        assert terminal.result()['id'] == 'provider-only'


def test_incognito_does_not_persist_orders(monkeypatch):
    from media_cli.core import storage
    from media_cli.state import paths
    from pathlib import Path
    service._cache.clear()
    monkeypatch.setattr(storage, 'is_incognito', lambda: True)
    monkeypatch.setattr(service, '_get', lambda url: MARKUP)
    service.fetch_order(10)
    assert not Path(paths.STATE_DIR, 'cache', 'franchise-metadata.json').exists()
    service._cache.clear()


def test_expired_order_is_fetched_again(monkeypatch):
    from media_cli.core.storage import franchise_metadata_cache
    service._cache.clear()
    franchise_metadata_cache({'chiaki:v3:order:10': {'expires': 1, 'data': 'old'}})
    calls = []
    monkeypatch.setattr(service, '_get', lambda url: calls.append(url) or MARKUP)
    assert service.fetch_order(10).entries[0].mal_id == 10
    assert len(calls) == 1
    service._cache.clear()


def test_watch_order_info_passes_cover_manager(monkeypatch):
    from media_cli import app_core
    from media_cli.app import watch_order as menu
    from media_cli.ui import display, info_screen, view_picker
    from media_cli.ui.view_session import UiEvent
    manager = object()
    monkeypatch.setattr(display, '_poster_manager', manager)
    monkeypatch.setattr(app_core, 'get_show_mal_id', lambda show: 10)
    monkeypatch.setattr(app_core, 'with_loading', lambda label, fn, *args: fn(*args))
    monkeypatch.setattr(menu, 'fetch_order', lambda mal: service.parse_order(MARKUP, mal))
    monkeypatch.setattr(menu, 'load_entry_info', lambda entry: {'name': entry.title, 'thumbnail': 'https://example.com/cover.jpg'})
    calls = []
    monkeypatch.setattr(info_screen, 'show_info_screen', lambda show, **kw: calls.append((show, kw)))
    def run(flags, ui, session, **kwargs):
        session.dispatch(UiEvent('action', session.current.id, session.generation, 'order:10', 'information'))
    monkeypatch.setattr(view_picker, 'run_view_session', run)
    menu.open_watch_order(SimpleNamespace(plain_mode=False, show_image=True), SimpleNamespace(), {'malId': 10})
    assert calls[0][1]['poster_manager'] is manager
    assert calls[0][0]['thumbnail'] == 'https://example.com/cover.jpg'


@pytest.mark.parametrize('seconds,expected', [(1,'1s'), (59,'59s'), (60,'1m'),
    (3599,'59m'), (3600,'1h'), (50122,'13h 55m'), (86400,'1d'), (183600,'2d 3h')])
def test_retry_duration_uses_compact_units(seconds, expected):
    assert service.retry_duration(seconds) == expected


def test_compact_rate_limit_message_retains_exact_cooldown(monkeypatch):
    from media_cli.core.storage import franchise_metadata_cache
    from urllib.error import HTTPError
    service._cache.clear()
    monkeypatch.setattr(service.time, 'time', lambda: 100000)
    def limited(*args, **kwargs):
        raise HTTPError('https://chiaki.site/', 429, 'Limited', {'Retry-After': '50122'}, None)
    monkeypatch.setattr(service, 'urlopen', limited)
    with pytest.raises(service.WatchOrderError, match='13h 55m'):
        service.fetch_order(10)
    assert franchise_metadata_cache()['chiaki:cooldown']['expires'] == 150122
    with pytest.raises(service.WatchOrderError, match='13h 55m'):
        service.fetch_order(11)
