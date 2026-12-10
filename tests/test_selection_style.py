import os

import pytest

from media_cli.ui import selection_style as selection, terminal_background as bg
from media_cli.state.theme import MINT_THEME, MIDNIGHT_THEME
from media_cli.core.terminal import strip_ansi, display_width


@pytest.fixture(autouse=True)
def reset():
    bg.reset()
    clear = getattr(selection.configured_style, "cache_clear", lambda: None)
    clear()
    yield
    bg.reset()
    clear = getattr(selection.configured_style, "cache_clear", lambda: None)
    clear()


@pytest.mark.parametrize('value,expected', [('arrow','arrow'), ('arrow-accent','arrow-accent'), ('fade','fade'),
    ('fade-default','fade'), ('bar','bar'), ('bar-accent','bar-accent'), ('fade-#wrong','fade'), ('fade-$FFFFFF','fade-#ffffff'), ('fade-#123abc','fade-#123abc'), ('invalid','arrow')])
def test_config_styles(value, expected):
    from media_cli.state.config import normalize_config, parse_conf_text
    assert normalize_config(parse_conf_text('selection_style = ' + value))['selection_style'] == expected


def test_default_is_identical_and_accent_changes_only_selected_row():
    text = '\x1b[0m❯ Title'
    assert selection.paint_selection(text, 40, MINT_THEME, 'arrow') == text
    assert strip_ansi(selection.paint_selection(text, 40, MINT_THEME, 'arrow-accent')) == '❯ Title'


@pytest.mark.parametrize('style', ['fade', 'fade-#ffffff'])
def test_fade_is_cell_bounded_and_preserves_text(style):
    text = '\x1b[32m▍ 示例 Title\x1b[0m'
    rendered = selection.paint_selection(text, 30, MIDNIGHT_THEME, style)
    assert strip_ansi(rendered).startswith('▍ 示例 Title')
    assert display_width(strip_ansi(rendered)) == (display_width('▍ 示例 Title') * 11 + 9) // 10
    assert '\x1b[48;2;' in rendered
    if style == 'fade-#ffffff':
        assert '\x1b[48;2;24;24;37m' in rendered  # Theme wins over supplied hex.
        assert '\x1b[48;2;255;255;255m' not in rendered


def test_unknown_background_has_solid_fallback():
    result = selection.paint_selection('▍ Title', 20, MINT_THEME, 'fade')
    assert strip_ansi(result).rstrip() == '▍ Title'
    assert display_width(strip_ansi(result)) == (display_width('▍ Title') * 11 + 9) // 10
    assert result.count('\x1b[48;2;') == 1


@pytest.mark.parametrize('ending', [b'\x07', b'\x1b\\'])
def test_osc_reply_parser(ending):
    assert bg.accept_report(b'\x1b]11;rgb:ffff/8080/0000' + ending)
    assert bg.background == (255, 128, 0)
    assert not bg.accept_report(b'\x1b]11;garbage' + ending)


def test_loading_report_is_not_search_text_or_cancel():
    from media_cli.ui.transition import LoadingInput
    keys = []
    reader = LoadingInput(-1, on_key=keys.append)
    assert reader.feed(b'\x1b]11;rgb:') is None
    assert reader.feed(b'2121/2121/2121\x1b\\x') is None
    assert keys == ['x'] and bg.background == (33,33,33)
    assert reader.feed(b'\x1b]11;rgb:\x03') == 'quit'


def test_picker_consumes_reply_and_preserves_following_key():
    from media_cli.ui.picker_render import get_key
    read, write = os.pipe()
    try:
        os.write(write, b'\x1b]11;rgb:2121/2121/2121\x07a')
        assert get_key(read) == 'TERMINAL_REPORT'
        assert get_key(read) == 'a'
        assert bg.background == (33,33,33)
    finally:
        os.close(read)
        os.close(write)


def test_probe_is_optional_once_and_nonblocking(monkeypatch):
    calls = []
    monkeypatch.setattr(selection, 'configured_style', lambda: 'fade')
    monkeypatch.setattr(bg.os, 'write', lambda fd, value: calls.append(value))
    monkeypatch.setattr('media_cli.state.theme.MINT_SCREEN_THEME', MINT_THEME)
    bg.request_background(123)
    bg.request_background(123)
    assert calls == [b'\x1b]11;?\x07']


def test_shared_list_uses_medium_bar_only_for_selected_row(monkeypatch):
    from media_cli.ui.legacy_list_picker import legacy_list_frame
    monkeypatch.setattr(selection, 'configured_style', lambda: 'fade-#212121')
    frame, _, _ = legacy_list_frame('Results', ['first', 'second'], [0,1], 0, width=80, height=24)
    lines = [strip_ansi(line) for line in frame.lines]
    assert any('▍first' in line for line in lines)
    assert any(' second' in line for line in lines)
    assert sum('\x1b[48;2;' in line for line in frame.lines) == 1


def test_real_terminal_background_report_and_fade_keep_input_working(tmp_path):
    from test_ui_view_terminal import Terminal
    script = """
from media_cli.ui import selection_style
selection_style.configured_style = lambda: 'fade'
result = picker_module.tui_pick(flags, ui, 'Selection style', ['First', 'Second'], return_on_quit=True)
finish(result)
"""
    with Terminal(tmp_path, script) as terminal:
        terminal.send_after(b'\x1b]11;?\x07', b'\x1b]11;rgb:2121/2121/2121\x1b\\')
        terminal.send_after('▍'.encode(), b'\r')
        assert terminal.result() == 0
        assert b'\x1b[48;2;' in terminal.output


def test_config_example_is_listed_once_and_expanded_view_explains_colors():
    from media_cli.state.config import serialize_conf, DEFAULT_CONFIG
    from media_cli.state.config_editor import expanded_view
    text = serialize_conf(DEFAULT_CONFIG)
    assert text.count('selection_style =') == 1
    assert 'fade-#RRGGBB' in expanded_view('')


def test_manual_color_is_fallback_but_detected_background_wins():
    rendered = selection.paint_selection('▍ Title', 20, MINT_THEME, 'fade-#ffffff')
    assert '\x1b[48;2;255;255;255m' in rendered
    bg.background = (33,33,33)
    rendered = selection.paint_selection('▍ Title', 20, MINT_THEME, 'fade-#ffffff')
    assert '\x1b[48;2;33;33;33m' in rendered
    assert '\x1b[48;2;255;255;255m' not in rendered


@pytest.mark.parametrize('style', ['bar', 'bar-accent'])
def test_bar_without_background(style):
    assert selection.pointer(style) == '▍'
    rendered = selection.paint_selection('▍ Title', 20, MINT_THEME, style)
    assert strip_ansi(rendered) == '▍ Title'
    assert '[48;' not in rendered
    if style == 'bar-accent':
        assert '[38;2;' in rendered


def test_manual_fade_also_requests_background_detection(monkeypatch):
    writes = []
    monkeypatch.setattr(selection, 'configured_style', lambda: 'fade-#ffffff')
    monkeypatch.setattr(bg.os, 'write', lambda fd, value: writes.append(value))
    monkeypatch.setattr('media_cli.state.theme.MINT_SCREEN_THEME', MINT_THEME)
    bg.request_background(123)
    assert writes == [b'\x1b]11;?\x07']


@pytest.mark.parametrize('value', ['fade-#xxx', 'fade-$12345', 'fade-default', 'nonsense', ''])
def test_config_set_rejects_invalid_style_before_loading_or_saving(monkeypatch, capsys, value):
    from types import SimpleNamespace
    from media_cli.app import orchestrator
    def forbidden(*args, **kwargs):
        pytest.fail('Invalid value must not load, migrate or save configuration')
    monkeypatch.setattr(orchestrator, 'load_config', forbidden)
    monkeypatch.setattr(orchestrator, 'save_config', forbidden)
    with pytest.raises(SystemExit) as error:
        orchestrator.handle_config_command(SimpleNamespace(config_action='set', config_key='selection_style', config_value=value))
    assert error.value.code == 2
    assert 'Invalid selection_style' in capsys.readouterr().err


def test_config_set_saves_canonical_valid_style(monkeypatch):
    from types import SimpleNamespace
    from media_cli.app import orchestrator
    saved = []
    monkeypatch.setattr(orchestrator, 'load_config', lambda: {'quality': 'best'})
    monkeypatch.setattr(orchestrator, 'save_config', lambda cfg: saved.append(cfg.copy()))
    orchestrator.handle_config_command(SimpleNamespace(config_action='set', config_key='selection_style', config_value='fade-$ABCDEF'))
    assert saved == [{'quality': 'best', 'selection_style': 'fade-#abcdef'}]


@pytest.mark.parametrize('key,value,message', [
    ('selection-style', 'red', 'Invalid selection_style'),
    ('selection_stlye', 'fade', 'Unknown configuration key'),
    ('random-key', 'red', 'Unknown configuration key'),
])
def test_unknown_keys_and_hyphenated_selection_cannot_bypass_validation(monkeypatch, capsys, key, value, message):
    from types import SimpleNamespace
    from media_cli.app import orchestrator
    def forbidden(*args, **kwargs):
        pytest.fail('Invalid assignment accessed configuration')
    monkeypatch.setattr(orchestrator, 'load_config', forbidden)
    monkeypatch.setattr(orchestrator, 'save_config', forbidden)
    with pytest.raises(SystemExit) as error:
        orchestrator.handle_config_command(SimpleNamespace(config_action='set', config_key=key, config_value=value))
    assert error.value.code == 2
    assert message in capsys.readouterr().err


def test_hyphenated_selection_key_saves_only_canonical_name(monkeypatch):
    from types import SimpleNamespace
    from media_cli.app import orchestrator
    saved = []
    monkeypatch.setattr(orchestrator, 'load_config', lambda: {})
    monkeypatch.setattr(orchestrator, 'save_config', lambda value: saved.append(value.copy()))
    orchestrator.handle_config_command(SimpleNamespace(config_action='set', config_key='selection-style', config_value='bar'))
    assert saved == [{'selection_style': 'bar'}]


@pytest.mark.parametrize('style,gutter', [('arrow',2), ('arrow-accent',2), ('fade',1), ('bar',1), ('bar-accent',1)])
def test_headings_selected_and_unselected_titles_share_style_gutter(monkeypatch, style, gutter):
    from media_cli.ui.legacy_list_picker import legacy_list_frame
    monkeypatch.setattr(selection, 'configured_style', lambda: style)
    frame, _, _ = legacy_list_frame('Results', ['first', 'second'], [0,1], 0, width=80, height=24)
    lines = [strip_ansi(line) for line in frame.lines]
    assert next(line for line in lines if line.strip() == 'title').index('title') == gutter
    assert next(line for line in lines if 'first' in line).index('first') == gutter
    assert next(line for line in lines if 'second' in line).index('second') == gutter


def test_muted_fill_is_only_in_selector_cell():
    result = selection.selector('bar', MINT_THEME)
    assert strip_ansi(result) == '▍'
    assert '\x1b[48;2;48;48;48m▍' in result
    assert result.endswith(MINT_THEME.reset)
    assert '[48;' not in selection.selector('arrow', MINT_THEME)


def test_legacy_file_styles_migrate_to_new_names():
    assert selection.normalize_style('fade-none') == 'bar'
    assert selection.normalize_style('fade-accent') == 'bar-accent'
    assert selection.parse_style('fade-none') is None
    assert selection.parse_style('solid') == 'solid'


def test_solid_uses_one_constant_background_across_text_width():
    import re
    rendered = selection.paint_selection('▍ Title', 40, MIDNIGHT_THEME, 'solid')
    colors = re.findall(r'\x1b\[48;2;(\d+;\d+;\d+)m', rendered.removesuffix(MIDNIGHT_THEME.reset))
    assert colors and len(set(colors)) == 1
    assert display_width(strip_ansi(rendered)) == display_width('▍ Title')
    assert selection.pointer('solid') == '▍'


@pytest.mark.parametrize('style', ['solid', 'fade', 'fade-#123456'])
def test_highlight_trims_padded_ansi_text_without_ellipsis(style):
    rendered = selection.paint_selection('\x1b[32m▍ Short   \x1b[0m', 80, MIDNIGHT_THEME, style)
    assert strip_ansi(rendered).rstrip() == '▍ Short'
    expected = len('▍ Short') if style == 'solid' else (len('▍ Short') * 11 + 9) // 10
    assert display_width(strip_ansi(rendered)) == expected
    assert rendered.endswith(MIDNIGHT_THEME.reset)


@pytest.mark.parametrize('style', ['solid', 'fade', 'fade-#ffffff'])
def test_menu_background_excludes_muted_hint(monkeypatch, style):
    from media_cli.ui.list_screen import list_screen_frame
    from media_cli.ui.list_selection import ListSelection
    monkeypatch.setattr(selection, 'configured_style', lambda: style)
    state = ListSelection([('order', {'name': 'Watch order', 'hint': 'related titles', 'inline_hint': True})], '', bottom=False)
    frame = list_screen_frame(state, 'Details', width=80, height=24, theme=MIDNIGHT_THEME)
    row = next(line for line in frame.lines if 'related titles' in strip_ansi(line))
    cells = _background_characters(row)
    hint_start = strip_ansi(row).index('related titles')
    assert all(color == (24, 24, 37) for _, color in cells[hint_start:])
    assert any(color != (24, 24, 37) for _, color in cells[:hint_start])



@pytest.mark.parametrize('style', ['solid', 'fade', 'fade-#ffffff'])
def test_table_background_is_uniform_through_last_column(monkeypatch, style):
    from media_cli.ui.list_screen import list_screen_frame
    from media_cli.ui.list_selection import ListSelection
    monkeypatch.setattr(selection, 'configured_style', lambda: style)
    state = ListSelection([('one', {'name': 'Title    729 MB    107    nyaa'})], '', bottom=False)
    frame = list_screen_frame(state, 'Torrents', width=80, height=24, columns_header='title    size    seeds    provider', theme=MIDNIGHT_THEME)
    row = next(line for line in frame.lines if '729 MB' in strip_ansi(line))
    cells = _background_characters(row)
    assert cells and len({color for _, color in cells}) == 1
    assert 'nyaa' in strip_ansi(row)


def _background_characters(text):
    """Inspect the effective background of glyphs, ignoring trailing resets."""
    import re
    result, background = [], None
    for token in re.split(r'(\x1b\[[0-9;]*m)', text):
        if token.startswith('\x1b['):
            codes = token[2:-1]
            if codes == '0':
                background = None
            match = re.search(r'(?:^|;)48;2;(\d+);(\d+);(\d+)', codes)
            if match:
                background = tuple(map(int, match.groups()))
        else:
            result.extend((char, background) for char in token)
    return result


def test_table_fill_reaches_requested_width_but_menu_fill_stays_text_sized(monkeypatch):
    from media_cli.core.terminal import display_width
    from media_cli.state.theme import MINT_SCREEN_THEME
    from media_cli.ui import terminal_background
    from media_cli.ui.selection_style import paint_selection
    monkeypatch.setattr(terminal_background, 'background', (33, 33, 33))
    assert display_width(paint_selection('Airing', 60, MINT_SCREEN_THEME, 'solid', full_width=True)) == 60
    assert display_width(paint_selection('Airing', 60, MINT_SCREEN_THEME, 'solid')) == 6
