"""Navigation avoids off-screen layout work while keeping hint alignment."""
from media_cli.core import terminal
from media_cli.ui import list_screen
from media_cli.ui.list_selection import ListSelection


def test_width_fast_paths_match_unicode_and_terminal_reference():
    samples = [None, 0, '', 'ASCII title', 'e\u0301', '我推の子', 'Episode 🙂',
               '\033[31m我推の子\033[0m', '\033]0;Window\007Title',
               ''.join(chr(i) for i in range(256)), '我' * 1100]
    for value in samples:
        expected = sum(terminal.char_width(c) for c in terminal.strip_ansi(str(value or '')))
        assert terminal.display_width(value) == expected
        assert terminal.display_width(value) == expected


def test_inline_hint_navigation_does_not_measure_offscreen_titles(monkeypatch):
    state = ListSelection([(str(i), {'name': f'Offscreen title {i}', 'inline_hint': True})
                           for i in range(100)], '', bottom=False)
    state.entries[0][1]['hint'] = 'Selected hint'
    measured = []
    original = list_screen.display_width
    def width(value):
        measured.append(value)
        return original(value)
    monkeypatch.setattr(list_screen, 'display_width', width)
    frame = list_screen.list_screen_frame(state, 'History', width=65, height=24)
    assert not any('Offscreen title 99' in str(value) for value in measured)
    assert any('Selected hint' in terminal.strip_ansi(line) for line in frame.lines)
    state.selected = 99
    state.entries[99][1]['hint'] = 'Last hint'
    frame = list_screen.list_screen_frame(state, 'History', width=65, height=24)
    assert any('Last hint' in terminal.strip_ansi(line) for line in frame.lines)


def test_legacy_aligned_hints_still_use_full_list_width():
    state = ListSelection([('short', {'name': 'Short', 'hint': 'Hint one'}),
                           ('long', {'name': 'Longer title', 'hint': 'Hint two'})], '', bottom=False)
    frame = list_screen.list_screen_frame(state, 'Actions', width=80, height=24)
    lines = [terminal.strip_ansi(line) for line in frame.lines]
    first = next(line for line in lines if 'Hint one' in line)
    second = next(line for line in lines if 'Hint two' in line)
    assert first.index('Hint one') == second.index('Hint two')


def test_shortcut_reuse_invalidates_for_item_hints_view_and_pending_navigation(monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace

    from media_cli.state.theme import MINT_SCREEN_THEME
    from media_cli.ui import session_screen
    from media_cli.ui.footer import Footer
    from media_cli.ui.view_model import ActionHint, Blank, DetailLines, Inherit, ViewAction, ViewItem, ViewSpec

    view = ViewSpec('menu', 'Menu', (
        ViewItem('a', 'First', details=Inherit), ViewItem('b', 'Second', details=Inherit),
        ViewItem('c', 'Third', details=Inherit, action_hints=(ActionHint('select', 'Replay'),)),
    ), details=DetailLines(Blank, Blank, Blank), actions=(ViewAction('select', 'Open', ('ENTER',)),))
    session = SimpleNamespace(current=view, navigation=None, position=SimpleNamespace(active_tab_id=None))
    calls = []
    def footer(*, item_id):
        calls.append(item_id)
        label = 'Wait' if session.navigation else 'Replay' if item_id == 'c' else session.current.actions[0].label
        return Footer(actions=('Enter=' + label,))
    presentation = SimpleNamespace(theme=MINT_SCREEN_THEME, _footer=footer)
    def picker(*args, presentation, **hooks):
        shortcuts = presentation['shortcuts_fn']
        assert ('enter', 'Open') in shortcuts(0)
        assert ('enter', 'Open') in shortcuts(1)
        assert calls == ['a']
        assert ('enter', 'Replay') in shortcuts(2)
        session.navigation = object()
        assert ('enter', 'Wait') in shortcuts(2)
        session.navigation = None
        session.current = replace(view, actions=(ViewAction('select', 'Play', ('ENTER',)),))
        assert ('enter', 'Play') in shortcuts(0)
        assert calls == ['a', 'c', 'c', 'a']
    monkeypatch.setattr(session_screen, 'action_picker', picker)
    session_screen.session_screen_picker(SimpleNamespace(show_image=False), SimpleNamespace(), 'Menu', [],
                                         session=session, view_presentation=presentation)
