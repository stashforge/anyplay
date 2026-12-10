"""History's shared frame uses the selected palette, not the legacy defaults."""
import re
import sys

import pytest

from media_cli.app.history_menu_controller import run_history_menu
from media_cli.app.history_menu_view import build_history_view
from media_cli.context import CliFlags, UiState
from media_cli.state import theme
from media_cli.ui import action_picker, selection_style, terminal_background


@pytest.mark.parametrize('preset', ['mint', 'lavender', 'ember', 'midnight'])
@pytest.mark.parametrize('style', ['fade', 'solid'])
def test_history_cursor_background_and_active_tab_follow_selected_theme(monkeypatch, preset, style):
    selected = theme.THEME_PRESETS[preset]
    monkeypatch.setattr(theme, 'MINT_SCREEN_THEME', selected)
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(selection_style, 'configured_style', lambda: style)
    monkeypatch.setattr(terminal_background, 'background', (33, 33, 33))
    entries = [dict(show=dict(_id='one', _provider='example', name='Example'),
                    translation_type='sub', timestamp=140)]
    frames = []

    def inspect_frame(render, on_key, **kwargs):
        frame = render(100, 35, 0)
        frames.append(frame)
        row = frame.lines[4]
        cursor = re.escape(selected.prefix(selected.prompt)) + r"(?:\x1b\[[0-9;]*m)*▍"
        assert re.search(cursor, row)
        assert selected.prefix(selected.tab_active) + 'Active' in frame.lines[2]
        expected = selection_style.paint_selection('Example', 100, selected, 'solid' if style == 'fade' else style)
        background = re.search(r'\x1b\[48;2;[0-9;]+m', expected).group()
        assert background in row
        return on_key('ESC')

    monkeypatch.setattr(action_picker, 'run_framed_screen', inspect_frame)
    result = run_history_menu(
        CliFlags(show_image=False), UiState(),
        read_view=lambda: build_history_view(entries, mode='Active', total_count=1,
                                             now=200, show_cover=False),
        switch_mode=lambda mode: None, select=lambda ref: True,
        refresh_title=lambda ref: None, refresh_view=lambda: None,
        delete=lambda ref: None, information=lambda ref: None,
    )
    assert frames
    assert result.kind == 'back'
