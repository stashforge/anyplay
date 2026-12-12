from dataclasses import replace

import pytest

from media_cli.core.terminal import display_width
from media_cli.ui.download_queue import Transfer, queue_frame, snapshots, speed_bytes


def transfer(**changes):
    item = Transfer('one', 'Batch.S01E01.Opus.2.0.mkv', 'downloading', 1000,
                    10000, 10, 1000, 200, 300, True, '/tmp/episode.mkv',
                    'libtorrent', '', ('Fetching metadata', 'Downloading selected file'))
    return replace(item, **changes)


def test_queue_shows_table_without_aggregate_summary():
    rows, _ = queue_frame((transfer(),), selected='one', width=120, height=30)
    rendered = '\n'.join(row.text for row in rows)
    assert 'Batch.S01E01.Opus.2.0.mkv' in rendered
    assert '1 KB/s' in rendered
    assert '10%' in rendered
    assert 'Progress' in rows[4].text and 'ETA' in rows[4].text
    assert '9s' in rows[5].text
    assert not any('active ·' in row.text for row in rows)
    assert getattr(rows[5], 'selected', False)
    assert 'CPU' not in rendered
    assert 'Save:' not in rendered


@pytest.mark.parametrize('width,height', [(32, 16), (60, 24), (100, 40)])
def test_frame_bounds_and_empty_state(width, height):
    rows, _ = queue_frame((), width=width, height=height)
    assert len(rows) == height
    assert all(display_width(row.text) <= width - 1 for row in rows)
    assert any('No downloads queued.' in row.text for row in rows)
    assert snapshots(None) == ()


def test_unknown_queued_size_does_not_claim_overall_eta():
    rows, _ = queue_frame((transfer(), transfer(id='two', status='queued', total=0)), width=100)
    assert not any('ETA ≈' in row.text for row in rows)
    assert 'Queued' in rows[6].text


def test_logs_replace_queue_and_completed_is_not_seeding():
    item = transfer(status='completed', done=10000, progress=100, speed=0)
    rows, _ = queue_frame((item,), log_item=item, width=100)
    rendered = '\n'.join(row.text for row in rows)
    assert 'Save: /tmp/episode.mkv' in rendered
    assert 'Downloading selected file' in rendered
    assert 'All   Active' not in rendered
    assert 'seeding' not in rendered
    assert speed_bytes('3.5MiB/s') == 3.5 * 1024 ** 2


def test_progress_has_green_completion_and_grey_track():
    from media_cli.ui.download_queue import progress_bar
    bar = progress_bar(20, 10)
    assert [(run.text, run.role) for run in bar.runs] == [('██', 'success'), ('░░░░░░░░', 'muted')]


def test_manager_handoff_suspends_loading_and_runs_on_ui_thread(monkeypatch):
    import threading
    import curses
    from media_cli.ui import download_manager
    from media_cli.ui.transition import run_preparation
    events = []
    def wrapper(callback):
        assert threading.current_thread() is threading.main_thread()
        assert events[-1] == 'suspended'
        return 'BACK'
    monkeypatch.setattr('media_cli.ui.download_surface.queue_wrapper', wrapper)
    monkeypatch.setattr(download_manager, '_restore_terminal_input_modes', lambda: None)
    from media_cli.ui import display
    monkeypatch.setattr(display, 'enter_alt_screen', lambda: None)
    result = run_preparation(lambda: download_manager.run_download_manager(), tick=lambda: None,
                             on_ui_enter=lambda: events.append('suspended'),
                             on_ui_return=lambda: events.append('resumed'))
    assert result == 'BACK'
    assert events == ['suspended', 'resumed']


def test_shared_screen_opens_empty_manager_with_shortcut(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from media_cli.ui import screen_chrome, display, download_manager
    @contextmanager
    def terminal():
        yield SimpleNamespace(fileno=lambda: 0)
    keys = iter(['ALT_D', 'ESC'])
    opened = []
    monkeypatch.setattr(screen_chrome, 'borrow_terminal', terminal)
    monkeypatch.setattr(screen_chrome.os, 'get_terminal_size', lambda fd=None: __import__('os').terminal_size((80, 24)))
    monkeypatch.setattr(screen_chrome.select, 'select', lambda *args: ([0], [], []))
    monkeypatch.setattr(screen_chrome, 'get_key', lambda fd: next(keys))
    monkeypatch.setattr(screen_chrome, 'write_terminal', lambda text: None)
    monkeypatch.setattr(display, 'enter_alt_screen', lambda: None)
    monkeypatch.setattr(download_manager, 'run_download_manager', lambda **kw: opened.append(kw) or 'BACK')
    result = screen_chrome.run_framed_screen(lambda *args: [''] * 24, lambda key: 'back' if key == 'ESC' else None)
    assert opened == [{'standalone': False}]
    assert result == 'back'


def test_manager_matches_shared_frame_edges_and_footer():
    from media_cli.ui.screen_chrome import screen_header, shortcut_content
    rows, _ = queue_frame((), width=80, height=24)
    heading, divider = screen_header('Download Manager', width=79)
    assert rows[0] == heading
    assert rows[1] == divider
    assert rows[-2] == divider
    from media_cli.ui.download_queue import queue_shortcuts
    assert rows[-1] == shortcut_content(79, queue_shortcuts(79), min_gap=3)


def test_manager_shared_surface_return_preserves_unchanged_rows(monkeypatch):
    from types import SimpleNamespace
    from media_cli.ui import frame_surface, terminal_images
    from media_cli.ui.download_surface import DownloadSurface
    from media_cli.ui.list_screen import ScreenFrame
    output = []
    monkeypatch.setattr('media_cli.ui.download_surface.write_terminal', output.append)
    monkeypatch.setattr('media_cli.ui.download_surface.os.get_terminal_size', lambda fd=None: __import__('os').terminal_size((80, 24)))
    frame_surface.invalidate_text()
    surface = DownloadSurface(SimpleNamespace(fileno=lambda: 0))
    rows, _ = queue_frame((), width=80, height=24)
    surface.render_frame(rows)
    next_rows = list(surface.rows)
    next_rows[0] = 'Anyplay · Search'
    next_rows[3] = 'Search results'
    result = frame_surface.compose(ScreenFrame(next_rows), 24, 80)
    assert '\033[1;1H' in result
    assert '\033[4;1H' in result
    assert '\033[2;1H' not in result
    assert '\033[23;1H' not in result
    assert '\033[2J' not in result
    frame_surface.invalidate_text()


def test_tabs_use_standard_summary_row_and_shared_spacing():
    from media_cli.ui.navigation_tabs import NavigationTabs
    from media_cli.ui.view_model import ViewTab
    from media_cli.ui.download_queue import TABS, filtered
    rows, _ = queue_frame((transfer(),), width=100)
    assert rows[2].text.startswith('1 Download')
    expected = NavigationTabs(tuple(ViewTab(name, f"{name.title()} ({len(filtered((transfer(),), name))})")
                                    for name in TABS), 'active').content(separator='    ').text
    assert rows[2].text.endswith(expected)
    assert rows[3].text == ''


@pytest.mark.parametrize('width', [38, 60, 80, 100, 140])
def test_progress_fills_width_and_keeps_numeric_slots_stable(width):
    from media_cli.ui.download_queue import transfer_progress
    lines = [transfer_progress(percent, size, 2_000_000_000, width, speed=speed, eta=eta, indent=2)
             for percent, size, speed, eta in [(1, 999, 999, 9), (99.9, 999_000_000, 99_000_000, 999)]]
    assert all(display_width(line.text) == width for line in lines)
    assert [sum(display_width(run.text) for run in line.runs if run.role in {'success', 'muted'}) for line in lines][0] == sum(display_width(run.text) for run in lines[1].runs if run.role in {'success', 'muted'})


def test_live_queue_uses_existing_fullscreen_exit_prompt_and_separate_controls(monkeypatch):
    import curses
    import threading
    from types import SimpleNamespace
    from unittest.mock import Mock
    from media_cli.media.download_worker import DownloadItem, DownloadStatus
    from media_cli.ui.download_queue import run_queue
    item = DownloadItem('saved', 'Title', '1', '/tmp/file.mkv', status=DownloadStatus.PAUSED)
    worker = SimpleNamespace(items=[item], lock=threading.RLock(),
                             resume_item=Mock(return_value=True), cancel_item=Mock(),
                             discard_finished_item=Mock(), stop=Mock())
    screen = SimpleNamespace(render_frame=Mock(), runtime=SimpleNamespace(fileno=lambda: 7),
                             nodelay=Mock(), timeout=Mock(), leaveok=Mock(), erase=Mock())
    keys = iter([ord('p'), ord('s'), ord('x'), ord('y'), 3])
    prompt = Mock(return_value='STOP_QUIT')
    backend = SimpleNamespace(_current_terminal_size=lambda screen: (24, 100),
                              _read_input_key=lambda screen: (next(keys), False),
                              prompt_download_exit_cli=prompt,
                              show_download_exit_dialog=Mock(side_effect=AssertionError('old dialog used')))
    assert run_queue(screen, worker, backend=backend) == 'QUIT'
    worker.resume_item.assert_called_once_with('saved')
    assert worker.cancel_item.call_count == 2
    worker.discard_finished_item.assert_called_once_with('saved')
    prompt.assert_not_called()
    worker.stop.assert_not_called()


def test_numeric_details_use_inactive_tab_color_but_percentage_does_not():
    from media_cli.ui.download_queue import transfer_progress
    row = transfer_progress(12.3, 1000, 5000, 100, speed=2000)
    assert any('12.3%' in run.text and run.role == 'secondary' for run in row.runs)
    assert any('KB' in run.text and run.role == 'tab_inactive' for run in row.runs)


@pytest.mark.parametrize('keys', [['x', 'n', 'ESC'], ['p', 'DOWN', 'ESC']])
def test_remove_requires_confirmation_and_item_notice_clears_on_navigation(keys):
    import curses
    import threading
    from types import SimpleNamespace
    from unittest.mock import Mock
    from media_cli.media.download_worker import DownloadItem, DownloadStatus
    from media_cli.ui.download_queue import run_queue
    frames = []
    items = [DownloadItem(str(i), 'Title', '1', '/tmp/file'+str(i), status=DownloadStatus.PAUSED) for i in range(2)]
    worker = SimpleNamespace(items=items, lock=threading.RLock(), resume_item=Mock(return_value=False),
                             cancel_item=Mock(), discard_finished_item=Mock())
    screen = SimpleNamespace(render_frame=lambda frame: frames.append('\n'.join(row.text for row in frame)),
                             nodelay=Mock(), timeout=Mock(), leaveok=Mock())
    mapping = {'ESC': 27, 'DOWN': curses.KEY_DOWN}
    events = iter(mapping.get(key, ord(key) if len(key) == 1 else -1) for key in keys)
    backend = SimpleNamespace(_current_terminal_size=lambda screen: (24,100),
                              _read_input_key=lambda screen: (next(events),False))
    assert run_queue(screen, worker, backend=backend) == 'BACK'
    worker.cancel_item.assert_not_called()
    worker.discard_finished_item.assert_not_called()
    if keys[0] == 'x':
        assert any('Remove selected entry?' in frame for frame in frames)
        assert 'Remove selected entry?' not in frames[-1]
    else:
        assert any('Cannot resume:' in frame for frame in frames)
        assert 'Cannot resume:' not in frames[-1]


def test_unknown_total_is_omitted_and_details_right_aligned_without_moving_bar():
    from media_cli.ui.download_queue import transfer_progress
    unknown = transfer_progress(1.2, 6_800_000, 0, 100, speed=0)
    known = transfer_progress(1.2, 6_800_000, 100_000_000, 100, speed=0)
    assert '?' not in unknown.text
    assert '6.8 MB  ↓ 0.0 B/s' in unknown.text
    assert unknown.text.endswith('0.0 B/s  --')
    assert display_width(unknown.text) == display_width(known.text) == 100
    def bar_width(row):
        return sum(display_width(run.text) for run in row.runs if run.role in {'success','muted'})
    assert bar_width(unknown) == bar_width(known)


def test_manager_remembers_tab_and_selection_on_reentry():
    import curses
    import threading
    from types import SimpleNamespace
    from unittest.mock import Mock
    from media_cli.media.download_worker import DownloadItem, DownloadStatus
    from media_cli.ui.download_queue import run_queue
    worker = SimpleNamespace(lock=threading.RLock(), items=[
        DownloadItem('one', 'One', '1', '/tmp/one', status=DownloadStatus.PAUSED),
        DownloadItem('two', 'Two', '2', '/tmp/two', status=DownloadStatus.PAUSED),
    ])
    screen = SimpleNamespace(render_frame=Mock(), nodelay=Mock(), timeout=Mock(), leaveok=Mock())
    def run(keys):
        iterator = iter(keys)
        backend = SimpleNamespace(_current_terminal_size=lambda _: (24, 100),
                                  _read_input_key=lambda _: (next(iterator), False))
        return run_queue(screen, worker, backend=backend)
    assert run([curses.KEY_DOWN, 27]) == 'BACK'
    assert worker._queue_view_state['tab'] == 'active'
    assert worker._queue_view_state['selected'] == 'two'
    assert run([27]) == 'BACK'
    assert worker._queue_view_state['tab'] == 'active'
    assert worker._queue_view_state['selected'] == 'two'


@pytest.mark.parametrize('width', [12, 24, 36, 50, 60, 80, 100, 120])
def test_table_columns_stay_aligned_with_unicode_titles_and_unknown_progress(width):
    from media_cli.ui.download_queue import table_columns, table_line
    columns = table_columns(width - 1)
    first = table_line(columns, transfer(title='ホテル インヒューマンズ · Episode 219', status='queued', total=0, done=0, progress=0))
    second = table_line(columns, transfer(title='English title · Episode 2'))
    assert display_width(first.text) == display_width(second.text) == width - 1
    assert '0%' not in first.text and '—' in first.text
    if width >= 36:
        assert '219' in first.text
    if width < 100:
        assert 'size' not in dict(columns)


def test_table_uses_available_height_and_scrolls_to_selected_row():
    items = tuple(transfer(id=str(i), title=f'Title {i}') for i in range(30))
    rows, scroll = queue_frame(items, selected='29', height=20, width=80)
    assert scroll > 0
    assert sum('Title ' in row.text for row in rows[5:18]) == 13
    assert any(getattr(row, 'selected', False) and 'Title 29' in row.text for row in rows)


def test_completed_tab_has_size_and_date_without_transfer_columns():
    from datetime import datetime
    stamp = datetime(2020, 1, 9, 10).timestamp()
    item = transfer(status='completed', done=10000, total=10000, progress=100, completed_at=stamp)
    rows, _ = queue_frame((item,), tab='completed', width=110)
    assert 'Size' in rows[4].text and 'Completed at' in rows[4].text
    assert 'Status' not in rows[4].text and 'Progress' not in rows[4].text
    assert 'Speed' not in rows[4].text and 'ETA' not in rows[4].text
    assert '9 Jan 2020' in rows[5].text
    assert '█' not in rows[5].text and '100%' not in rows[5].text
    assert '10 KB/10 KB' not in rows[5].text
    narrow, _ = queue_frame((item,), tab='completed', width=45)
    assert 'Completed at' not in narrow[4].text and '9 Jan 2020' not in narrow[5].text


def test_failed_tab_shows_reason_and_unknown_date():
    item = transfer(status='failed', error='HTTP 403 Forbidden')
    rows, _ = queue_frame((item,), tab='failed', width=110)
    assert 'Reason' in rows[4].text and 'Failed at' in rows[4].text
    assert 'HTTP 403 Forbidden' in rows[5].text and rows[5].text.endswith('— ')
    assert 'Progress' not in rows[4].text and 'Size' not in rows[4].text
    cancelled = transfer(status='cancelled', error='')
    rows, _ = queue_frame((cancelled,), tab='failed', width=50)
    assert any('Cancelled' in row.text for row in rows)
    assert not any('Failed at' in row.text for row in rows)


def test_all_completed_row_uses_one_size_and_percentage_without_bar():
    rows, _ = queue_frame((transfer(status='completed', done=10000, progress=100),), tab='all', width=120)
    assert '100%' in rows[5].text and '█' not in rows[5].text
    assert '10 KB/10 KB' not in rows[5].text


def test_transfer_dates_format_only_valid_recorded_timestamps():
    from datetime import datetime
    from media_cli.ui.download_queue import transfer_date
    now = datetime(2026, 12, 11, 12).timestamp()
    assert transfer_date(datetime(2026, 12, 11, 9, 42).timestamp(), now=now) == 'Today 09:42'
    assert transfer_date(datetime(2026, 12, 10, 9).timestamp(), now=now) == 'Yesterday'
    assert transfer_date(datetime(2026, 12, 9, 9).timestamp(), now=now) == '9 Dec 2026'
    for value in (0, None, 'bad', float('nan'), float('inf'), True):
        assert transfer_date(value, now=now) == '—'


@pytest.mark.parametrize('tab', ['active', 'completed', 'failed', 'all'])
@pytest.mark.parametrize('width', [12, 24, 36, 50, 80, 120])
def test_tab_specific_columns_fit_available_width(tab, width):
    from media_cli.ui.download_queue import table_columns, table_line
    columns = table_columns(width, tab)
    row = table_line(columns, transfer(title='ホテル · Episode 2', status='failed', error='Connection timed out'))
    assert display_width(row.text) == width
    if width < 70:
        assert not any(field.endswith('_at') for field, _ in columns)


def test_download_tabs_align_right_and_table_heading_has_uniform_background():
    from media_cli.state.theme import MINT_SCREEN_THEME
    rows, _ = queue_frame((transfer(),), width=120)
    assert display_width(rows[2].text) == 119
    assert rows[2].text.endswith('All (1)')
    assert all(run.role == 'screen.table_header' for run in rows[4].runs)
    assert MINT_SCREEN_THEME.resolve_style('screen.table_header').background is not None


def test_table_right_inset_keeps_full_header_and_selection_width():
    rows, _ = queue_frame((transfer(),), selected='one', width=120)
    assert rows[4].text.endswith(' ')
    assert rows[5].text.endswith('9s ')
    assert display_width(rows[4].text) == display_width(rows[5].text) == 119
    assert getattr(rows[5], 'selected', False)


def test_all_size_column_matches_displayed_sizes_and_returns_space_to_title():
    from media_cli.ui.download_queue import table_columns, table_size
    from media_cli.ui.table_layout import COLUMN_GAP
    completed = transfer(status='completed', done=102_200_000, total=102_200_000)
    active = transfer(done=500_000_000, total=1_200_000_000)
    for items in ((completed,), (completed, active), ()):
        layout = table_columns(120, 'all', items)
        columns = dict(layout)
        assert columns['size'] == (19 if active in items else max([4] + [display_width(table_size(item)) for item in items]))
        assert columns['title'] + sum(size + layout.gap for key, size in columns.items() if key != 'title') == 120
    assert dict(table_columns(120, 'all', (completed,)))['size'] < 19
    assert dict(table_columns(120, 'active', (completed,)))['size'] == display_width(table_size(completed))


def test_download_tables_share_eight_or_four_space_gaps():
    from media_cli.ui.download_queue import table_columns, table_line
    wide = table_columns(160, 'completed')
    tight = table_columns(35, 'completed')
    assert wide.gap == 8
    assert tight.gap == 4
    for columns in (wide, tight):
        separators = [run.text for run in table_line(columns).runs if run.text == ' ' * columns.gap]
        assert len(separators) == len(columns) - 1


def test_idle_statistics_compact_and_live_statistics_stay_stable():
    from media_cli.ui.download_queue import table_columns
    idle = transfer(status='completed', done=100_000_000, total=100_000_000)
    for tab in ('active', 'all'):
        compact = dict(table_columns(160, tab, (idle,)))
        assert compact['status'] == len('Completed')
        assert compact['progress'] == 4
        assert compact['size'] == len('100 MB')
        assert compact['speed'] == len('Speed')
        assert compact['eta'] == len('ETA')
        first = table_columns(160, tab, (transfer(speed=10),))
        later = table_columns(160, tab, (transfer(speed=900_000_000, total=9_000_000_000),))
        assert first == later
        assert dict(first)['size'] == 19
        assert dict(first)['speed'] == 10
        assert dict(first)['eta'] == 6
        assert first.gap == later.gap


def test_static_columns_fit_headers_and_values_even_while_queue_busy():
    from datetime import datetime
    from media_cli.ui.download_queue import table_columns, table_line, transfer_date
    stamp = datetime(2026, 1, 20, 9, 30).timestamp()
    item = transfer(status='completed', done=102_000_000, total=102_000_000, completed_at=stamp)
    completed = dict(table_columns(160, 'completed', (item,), busy=True))
    assert completed['size'] == len('102 MB')
    assert completed['completed_at'] == max(len('Completed at'), len(transfer_date(stamp)))
    failed_item = replace(item, status='failed', error='')
    failed = table_columns(160, 'failed', (failed_item,))
    assert dict(failed)['reason'] == len('Reason')
    assert dict(failed)['failed_at'] == max(len('Failed at'), len(transfer_date(stamp)))
    long_error = replace(failed_item, error='Very long failure reason ' * 10)
    capped = table_columns(160, 'failed', (long_error,))
    assert dict(capped)['reason'] == 40
    assert display_width(table_line(capped, long_error).text) == 160
    assert long_error.error == 'Very long failure reason ' * 10


@pytest.mark.parametrize('label', ['EP', 'Episode'])
def test_episode_label_expands_then_shortens_before_title_truncation(label):
    from media_cli.ui.download_queue import _table_title
    title = f'Zeri Feisheng · {label} 219'
    assert _table_title(title, 40) == 'Zeri Feisheng · Episode 219'
    assert _table_title(title, len('Zeri Feisheng · EP 219')) == 'Zeri Feisheng · EP 219'
    shortened = _table_title(title, 16)
    assert shortened.endswith(' · EP 219')
    assert display_width(shortened) <= 16
    assert _table_title(title, 6) == 'EP 219'
    assert _table_title(title, 3) == '219'
    assert _table_title('ホテル · Episode 219', 24) == 'ホテル · Episode 219'
    assert _table_title('Movie title', 40) == 'Movie title'


def test_download_sorting_is_recent_first_and_live_groups_preserve_queue_order():
    from media_cli.ui.download_queue import filtered
    items = (transfer(id='old', status='completed', completed_at=10),
             transfer(id='paused', status='paused'), transfer(id='queued', status='queued'),
             transfer(id='new', status='completed', completed_at=20),
             transfer(id='run1'), transfer(id='run2'),
             transfer(id='fail-old', status='failed', completed_at=11),
             transfer(id='fail-new', status='failed', completed_at=21))
    ids = lambda tab: [item.id for item in filtered(items, tab)]
    assert ids('completed') == ['new', 'old']
    assert ids('failed') == ['fail-new', 'fail-old']
    assert ids('active') == ['run1', 'run2', 'queued', 'paused']
    assert ids('all') == ['run1', 'run2', 'queued', 'paused', 'fail-new', 'new', 'fail-old', 'old']
    assert items[0].id == 'old'


def test_shortcuts_are_contextual_and_hide_whole_low_priority_hints():
    from media_cli.ui.download_queue import queue_shortcuts
    from media_cli.ui.screen_chrome import shortcut_content
    active = transfer()
    wide = queue_shortcuts(160, active)
    narrow = queue_shortcuts(45, active)
    assert ('p', 'pause') in wide and ('s', 'cancel') in wide
    assert ('x', 'remove') in wide
    assert ('q', 'quit') in wide
    assert narrow[:4] == (('enter', 'open'), ('tab', 'next'), ('?', 'help'), ('esc', 'back'))
    assert len(narrow) < len(wide)
    for width in (12, 30, 45, 80, 160):
        assert display_width(shortcut_content(width, queue_shortcuts(width, active), min_gap=3).text) <= width
    assert ('r', 'retry') in queue_shortcuts(160, transfer(status='failed'))
    completed = queue_shortcuts(160, transfer(status='completed'))
    assert not any(key in {'p', 's', 'r'} for key, _label in completed)


def test_queue_summary_includes_global_paused_and_limit_and_wraps_tabs():
    items = (transfer(id='paused', status='paused'), transfer(id='done', status='completed'))
    wide, _ = queue_frame(items, tab='completed', width=160, concurrency=3)
    assert '1 Download · 1 Paused · Limit 3' in wide[2].text
    assert 'Completed (1)' in wide[2].text
    assert wide[3].text == ''
    assert 'Title / Episode' in wide[4].text
    narrow, _ = queue_frame(items, tab='completed', width=42, concurrency=3)
    assert '1 Download · 1 Paused · Limit 3' in narrow[2].text
    assert any(run.text == 'Completed 1' and run.role == 'tab_active' for run in narrow[3].runs)
    assert narrow[4].text == ''
    assert 'Title' in narrow[5].text
    idle, _ = queue_frame((), width=160, concurrency=4)
    assert 'paused' not in idle[2].text and 'Limit 4' in idle[2].text


def test_download_footer_keeps_three_space_gaps_and_wrapped_tabs_align_left():
    from media_cli.ui.download_queue import queue_shortcuts
    from media_cli.ui.screen_chrome import shortcut_content
    for width in (30, 45, 65, 100, 160):
        hints = queue_shortcuts(width, transfer(status='paused'))
        content = shortcut_content(width, hints, min_gap=3)
        assert display_width(content.text) <= width
        assert sum(run.text == '   ' for run in content.runs) == max(0, len(hints) - 1)
    frame, _ = queue_frame((transfer(status='paused'),), tab='all', width=52, concurrency=3)
    assert frame[3].text.startswith('Active')
    assert 'All' in frame[3].text
    assert frame[4].text == ''


def test_narrow_failed_tabs_reveal_all_and_summary_uses_targeted_colors():
    items = (transfer(id='paused', status='paused'), transfer(id='failed', status='failed'))
    frame, _ = queue_frame(items, tab='failed', width=48, concurrency=2)
    assert frame[3].text == 'Active 1   Completed 0   Failed 1   All 2'
    assert any(run.text == '1 Paused' and run.role == 'torrent.amber' for run in frame[2].runs)
    assert any(run.text == 'Limit 2' and run.role == 'loading' for run in frame[2].runs)
    assert any(run.text == ' · ' and run.role == 'secondary' for run in frame[2].runs)


def test_compact_tab_window_keeps_selected_and_next_full_labels():
    items = (transfer(id='paused', status='paused'), transfer(id='failed', status='failed'))
    frame, _ = queue_frame(items, tab='failed', width=22, concurrency=2)
    assert 'Fail 1' in frame[3].text and 'All 2' in frame[3].text
    assert display_width(frame[3].text) <= 21
    assert any(run.text == 'Fail 1' and run.role == 'tab_active' for run in frame[3].runs)


@pytest.mark.parametrize('width, expected', [
    (55, 'Active (1)    Completed (0)    Failed (1)    All (2)'),
    (50, 'Active (1)   Completed (0)   Failed (1)   All (2)'),
    (42, 'Active 1   Completed 0   Failed 1   All 2'),
    (35, 'Active 1   Done 0   Fail 1   All 2'),
])
def test_tabs_try_each_fit_stage_before_hiding(width, expected):
    items = (transfer(id='paused', status='paused'), transfer(id='failed', status='failed'))
    frame, _ = queue_frame(items, tab='failed', width=width, concurrency=2)
    assert frame[3].text == expected
    assert '…' not in frame[3].text
    assert display_width(frame[3].text) <= width - 1


def test_compact_tabs_fit_beside_full_summary_before_wrapping():
    items = (transfer(id='paused', status='paused'), transfer(id='failed', status='failed'))
    frame, _ = queue_frame(items, tab='failed', width=90, concurrency=2)
    assert frame[2].text.startswith('1 Download · 1 Paused · Limit 2')
    assert 'All 2' in frame[2].text
    assert frame[3].text == ''
    assert 'Title' in frame[4].text
    assert any(run.text == 'Limit 2' and run.role == 'loading' for run in frame[2].runs)


def test_summary_and_tabs_always_reserve_twelve_spaces_before_compacting_or_wrapping():
    items = (transfer(id='paused', status='paused'), transfer(id='failed', status='failed'))
    for width in (64, 76, 90, 160):
        frame, _ = queue_frame(items, tab='failed', width=width, concurrency=2)
        assert frame[3].text == ''
        row = frame[2].text
        tab_start = row.index('Active')
        assert len(row[:tab_start]) - len(row[:tab_start].rstrip()) >= 12
        assert display_width(row) <= width - 1
    wrapped, _ = queue_frame(items, tab='failed', width=62, concurrency=2)
    assert 'Active' not in wrapped[2].text
    assert 'All' in wrapped[3].text


def test_summary_row_count_is_identical_across_tabs_at_fit_boundaries():
    items = tuple(transfer(id=str(i), status='completed') for i in range(12)) + (transfer(id='paused', status='paused'),)
    for width in range(55, 101):
        heading_rows = []
        for tab in ('active', 'completed', 'failed', 'all'):
            frame, _ = queue_frame(items, tab=tab, width=width, concurrency=3)
            heading_rows.append(next(i for i, row in enumerate(frame) if any(run.role == 'screen.table_header' for run in row.runs)))
        assert len(set(heading_rows)) == 1, (width, heading_rows)
    wide, _ = queue_frame(items, tab='active', width=160, concurrency=3)
    assert wide[2].text.startswith('1 Download')
    failed, _ = queue_frame(items, tab='failed', width=160, concurrency=3)
    assert failed[2].text.startswith('0 Downloads')
