import pytest

from media_cli.ui import display, info_screen, terminal_images, terminal_output


@pytest.mark.parametrize('in_tui,expected', [(True,'\033[?25l'),(False,'\033[?25h')])
def test_info_close_keeps_cursor_hidden_in_parent_tui(monkeypatch,in_tui,expected):
    frames=[]
    monkeypatch.setattr(display,'is_alt_screen_active',lambda:in_tui)
    monkeypatch.setattr(info_screen,'_build_content',lambda *args:[])
    monkeypatch.setattr(info_screen,'_read_key',lambda fd:'ESC')
    monkeypatch.setattr(info_screen.select, 'select', lambda *args: ([0], [], []))
    monkeypatch.setattr(terminal_images,'replace_for_frame',lambda **kw:'')
    monkeypatch.setattr(terminal_images,'clear_now',lambda:'')
    monkeypatch.setattr(terminal_output,'write_terminal',frames.append)
    info_screen._show_info_screen({'name':'Title'},0,poster_manager=None,ui=None)
    assert frames[-1] == expected


def test_info_cover_finishes_without_another_keypress(monkeypatch):
    from types import SimpleNamespace
    frames = []
    calls = []
    def get(show):
        calls.append(None)
        show['_poster_status'] = 'loading' if len(calls) < 3 else 'ready'
        return '' if len(calls) < 3 else 'COVER_READY'
    manager = SimpleNamespace(get=get)
    monkeypatch.setattr(info_screen, '_build_content', lambda *args: [])
    monkeypatch.setattr(info_screen, '_read_key', lambda fd: 'ESC')
    monkeypatch.setattr(terminal_images, 'replace_for_frame', lambda **kw: '')
    monkeypatch.setattr(terminal_images, 'clear_now', lambda: '')
    monkeypatch.setattr(terminal_output, 'write_terminal', frames.append)
    monkeypatch.setattr('select.select', lambda *args: ([0] if len(calls) >= 3 else [], [], []))
    monkeypatch.setattr('media_cli.ui.covers.poster_symbol_lines', lambda raw, *args: [raw] if raw else [])
    info_screen._show_info_screen({'name': 'Title'}, 0, poster_manager=manager, ui=SimpleNamespace())
    assert any('COVER_READY' in frame for frame in frames)


def test_info_resize_without_input_keeps_chrome_and_scroll(monkeypatch):
    import os
    from media_cli.ui import viewport
    from media_cli.core.terminal import strip_ansi

    size = [os.terminal_size((140, 32))]
    frames = []
    polls = []
    keys = iter(('DOWN', 'ESC'))
    monkeypatch.setattr(viewport, 'configured_max_width', lambda: 80)
    monkeypatch.setattr(os, 'get_terminal_size', lambda *a: size[0])
    monkeypatch.setattr(info_screen, '_build_content', lambda *a: [f'Line {i}' for i in range(80)])
    monkeypatch.setattr(info_screen, '_read_key', lambda fd: next(keys))
    monkeypatch.setattr(terminal_images, 'replace_for_frame', lambda **kw: '')
    monkeypatch.setattr(terminal_images, 'clear_now', lambda: '')
    monkeypatch.setattr(terminal_output, 'write_terminal', frames.append)

    def poll(*args):
        polls.append(None)
        if len(polls) == 2:
            size[0] = os.terminal_size((160, 20))
            return [], [], []
        return [0], [], []

    monkeypatch.setattr(info_screen.select, 'select', poll)
    info_screen._show_info_screen({'name': 'Title', '_provider_name': 'AnimeXin'}, 0,
                                  poster_manager=None, ui=None)
    painted = [frame for frame in frames if 'Anyplay' in frame]
    assert len(painted) == 3
    assert '\033[2J' in painted[-1]
    assert 'Line 1' in painted[-1]  # the scroll position survives resizing
    for frame in painted:
        assert 'Info' in strip_ansi(frame) and 'AnimeXin' in strip_ansi(frame)
        assert 'scroll' in strip_ansi(frame) and 'back' in strip_ansi(frame)
    assert '\033[19;1H' in painted[-1]  # fixed footer divider matches standard lists


@pytest.mark.parametrize('width,side', [(100, True), (60, False)])
def test_info_summary_beside_cover_only_when_text_column_fits(monkeypatch, width, side):
    import os
    from types import SimpleNamespace
    from test_player_screen_resize import body
    from media_cli.ui import covers
    frames = []
    monkeypatch.setattr(os, 'get_terminal_size', lambda *a: os.terminal_size((width, 40)))
    monkeypatch.setattr(info_screen, '_read_key', lambda fd: 'ESC')
    monkeypatch.setattr(info_screen, '_input_ready', lambda fd: True)
    monkeypatch.setattr(terminal_images, 'replace_for_frame', lambda **kw: '')
    monkeypatch.setattr(terminal_images, 'clear_now', lambda: '')
    monkeypatch.setattr(terminal_output, 'write_terminal', frames.append)
    monkeypatch.setattr(covers, 'poster_uses_native_protocol', lambda raw: False)
    monkeypatch.setattr(covers, 'poster_symbol_lines', lambda *a: ['COVER'] * 8)
    # The shared composer owns both native and symbol image geometry.
    from media_cli.ui import cover_summary
    monkeypatch.setattr(cover_summary, 'poster_symbol_lines', lambda *a: ['COVER'] * 8)
    info_screen._show_info_screen(
        {'name': 'Example title', 'romajiName': 'Example title', 'englishName': 'Alternate', 'description': 'Full width description ' * 30},
        0, poster_manager=SimpleNamespace(get=lambda show: 'COVER'), ui=None,
    )
    rows = body(frames[0])
    title_row = next(i for i, line in enumerate(rows) if 'Alternate' in line)
    assert (title_row == 2) is side
    if side:
        assert rows[title_row].startswith('COVER' + ' ' * 9)
    assert next(i for i, line in enumerate(rows) if 'Description' in line) >= 11
    assert 'back' in rows[-1]
