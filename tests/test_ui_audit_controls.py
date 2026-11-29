from types import SimpleNamespace
import curses
import pytest


def test_download_surface_receives_real_shift_tab(monkeypatch):
    from media_cli.ui import download_surface
    monkeypatch.setattr(download_surface.select, 'select', lambda *a: ([0], [], []))
    monkeypatch.setattr(download_surface, 'get_key', lambda fd: 'SHIFT_TAB')
    assert download_surface.DownloadSurface(SimpleNamespace(fileno=lambda: 0)).getch() == curses.KEY_BTAB


@pytest.mark.parametrize('key', ['q', 'Q'])
def test_provider_style_list_quits_only_outside_filter(key):
    from media_cli.ui.list_selection import ListSelection
    state = ListSelection([('one', {'name': 'Example'})], '')
    assert state.key(key) == -2
    state.key('/')
    assert state.key(key) is None
    assert state.query == key


@pytest.mark.parametrize('key', ['q', 'Q', 'CTRL_C', 'EOF'])
def test_library_adapter_returns_cli_quit_code(monkeypatch, key):
    from media_cli.ui import library_picker
    monkeypatch.setattr(library_picker, 'run_framed_screen', lambda render, handler: handler(key))
    result = library_picker.run_library_picker(SimpleNamespace(show_image=False), SimpleNamespace(), ['Example'],
        presentation={}, live_fn=None, header_fn=None, top_header_fn=None, select_fn=lambda i: True,
        delete_fn=None, can_delete_fn=None, info_fn=None, item_key_fn=lambda index: str(index), delete_prompt='')
    assert result == -5


def test_generic_loading_footer_uses_shared_viewport_and_canvas_writer(monkeypatch):
    from media_cli.ui import display, terminal_output
    output = []
    monkeypatch.setattr(display, '_content_size', lambda fd: SimpleNamespace(columns=80, lines=24))
    monkeypatch.setattr(terminal_output, 'write_terminal', output.append)
    assert display._paint_footer_loading(SimpleNamespace(message='Checking…'), 123, None) == 24
    assert len(output) == 1
    assert '\x1b[24;1H' in output[0] and 'Checking…' in output[0]
