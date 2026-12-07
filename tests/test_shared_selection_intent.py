"""The same live-focus rule applies to every view and callback picker."""
from dataclasses import replace

import pytest

from media_cli.ui.selection_intent import SelectionIntent
from media_cli.ui.view_model import ViewSpec, ViewItem, DetailLines, Blank, Inherit
from media_cli.ui.view_session import ViewSession, UpdateItems, ReplaceView, UiEvent


def item(identity):
    return ViewItem(identity, identity.title(), details=Inherit)


@pytest.mark.parametrize('command', ['replace', 'items'])
@pytest.mark.parametrize('interaction,expected', [(None, 'continue'), ('HOME', 'replay'), ('DOWN', 'binge'), ('/', 'replay')])
def test_live_updates_follow_first_until_user_interacts(command, interaction, expected):
    view = ViewSpec('any-screen', 'Any screen', (item('replay'), item('binge')),
                    details=DetailLines(Blank, Blank, Blank))
    session = ViewSession(view)
    frame = session.frame(view.id, session.generation)
    if interaction:
        frame.selection_intent.observe(interaction)
        if interaction == 'DOWN':
            session.dispatch(UiEvent('focus', view.id, session.generation, 'binge'))
    updated = (item('continue'), item('previous'), *view.items)
    change = ReplaceView(view.id, session.generation, replace(view, items=updated)) if command == 'replace' else UpdateItems(view.id, session.generation, updated, replace_all=True)
    session.apply(change)
    assert session.position.selected_id == expected


def test_interacted_selection_removal_chooses_nearest_available():
    intent = SelectionIntent(True)
    assert intent.choose(['a', 'c'], 'b', 1) == 'c'
    assert intent.choose([], 'b', 1) is None


def test_smart_text_filter_requires_explicit_activation():
    from media_cli.ui.list_selection import ListSelection
    state = ListSelection([('a', {'name': 'First'}), ('b', {'name': 'Second'})], '')
    for key in 'Second':
        state.key(key)
    assert state.query == '' and state.visible() == [0, 1]
    state.key('/')
    for key in 'title:Second':
        state.key(key)
    assert state.visible() == [1]
    state.key('ESC')
    assert not state.filtering and state.visible() == [0, 1]


@pytest.mark.parametrize('interaction,expected', [(None, 0), ('HOME', 1), ('DOWN', 2), ('/', 1)])
def test_downloads_refresh_uses_same_selection_intent(monkeypatch, interaction, expected):
    from types import SimpleNamespace
    from media_cli.ui import library_picker
    names = ['Replay', 'Binge']

    def run(render, key):
        render(80, 30, 0)
        if interaction:
            key(interaction)
        names.insert(0, 'Continue')
        render(80, 30, 0)
        return key('ENTER')

    monkeypatch.setattr(library_picker, 'run_framed_screen', run)
    result = library_picker.run_library_picker(
        SimpleNamespace(show_image=False), SimpleNamespace(), names.copy(),
        presentation={'status_fn': lambda i, w: ''}, live_fn=lambda q: (names.copy(), '', False),
        header_fn=lambda i: '', top_header_fn=None,
        select_fn=lambda i: True, delete_fn=None, can_delete_fn=None,
        info_fn=None, item_key_fn=lambda i: names[i], delete_prompt='',
    )
    assert result == expected


@pytest.mark.parametrize('columns', [-1, 0, 1, 2])
def test_shared_text_wrapper_handles_empty_and_subglyph_widths(columns):
    from media_cli.domain.titles import wrap_title
    from media_cli.core.terminal import display_width
    result = wrap_title('天地 hello', columns, max_lines=3)
    if columns <= 0:
        assert result == ''
    else:
        assert all(display_width(line) <= columns for line in result.splitlines())


@pytest.mark.parametrize('navigate,expected', [(False, 0), (True, 1)])
def test_downloads_reopen_keeps_only_explicit_selection(monkeypatch, navigate, expected):
    from types import SimpleNamespace
    from media_cli.ui import library_picker
    names = ['Replay', 'Binge']
    ui = SimpleNamespace()
    opening = [0]

    def run(render, key):
        render(80, 30, 0)
        if opening[0] == 0:
            if navigate:
                key('HOME')
            return -6
        return key('ENTER')

    monkeypatch.setattr(library_picker, 'run_framed_screen', run)
    for phase in (0, 1):
        opening[0] = phase
        if phase:
            names.insert(0, 'Continue')
        result = library_picker.run_library_picker(
            SimpleNamespace(show_image=False), ui, names.copy(),
            presentation={'status_fn': lambda i, w: ''},
            live_fn=lambda q: (names.copy(), '', True), header_fn=lambda i: '',
            top_header_fn=None, select_fn=lambda i: True, delete_fn=None,
            can_delete_fn=None, info_fn=None, item_key_fn=lambda i: names[i], delete_prompt='',
        )
    assert result == expected
