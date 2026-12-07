"""Real terminal coverage for generic and structured live UI behavior."""
import os

import pytest
from test_ui_view_terminal import Terminal


@pytest.mark.parametrize('typed,expected', [(b'Second', 0), (b'/title:Second', 1)])
def test_legacy_picker_only_filters_after_slash(tmp_path, typed, expected):
    script = """
finish(picker_module.tui_pick(flags, ui, 'Mirrors', ['First', 'Second'],
    header='Title\\nAlternative\\nMetadata\\nProvider', return_on_quit=True))
"""
    with Terminal(tmp_path, script, rows=12) as terminal:
        terminal.send_after(b'\x1b[12;100H', typed + b'\r')
        assert terminal.result() == expected
        assert b'type filter' not in terminal.output


@pytest.mark.parametrize('structured', [False, True])
@pytest.mark.parametrize('key,expected', [(b'', 'continue'), (b'\x1b[H', 'replay'), (b'\x1b[B', 'binge'), (b'/Replay', 'replay'), (b'/', 'replay')])
def test_live_default_focus_changes_only_before_interaction(tmp_path, structured, key, expected):
    gate = tmp_path / 'ready'
    script = f"""
from pathlib import Path
ready_file = Path({str(gate)!r})
announced = False
if {structured!r}:
    def item(name):
        return ViewItem(name, name.title(), details=Inherit)
    initial = ViewSpec('details', 'Details', (item('replay'), item('binge')),
        details=DetailLines(Blank, Blank, Blank))
    session = ViewSession(initial, lambda event: ExitSession(event.item_id) if event.kind == 'select' else None)
    def updates():
        global announced
        frame = session.frame(session.current.id, session.generation)
        if frame.selection_intent.engaged and not announced:
            terminal_marker('ENGAGED')
            announced = True
        if ready_file.exists() and len(session.current.items) == 2:
            return (ReplaceView(initial.id, session.generation,
                ViewSpec(initial.id, initial.prompt, (item('continue'), item('previous'), *initial.items), details=initial.details)),)
        return ()
    finish(run_view_session(flags, ui, session, updates_fn=updates))
else:
    from media_cli.ui.picker_state import PickerState
    state = PickerState()
    def live(query):
        global announced, names
        if state.selection_engaged and not announced:
            terminal_marker('ENGAGED')
            announced = True
        names = ['continue', 'previous', 'replay', 'binge'] if ready_file.exists() else ['replay', 'binge']
        return [name.title() for name in names], 'Title\\nAlternative\\nMetadata\\nREADY' if ready_file.exists() else 'Title\\nAlternative\\nMetadata\\nLOADING', ready_file.exists()
    # Record intent from real keys, including a navigation press at the boundary.
    def key_hook(value, index):
        global announced
        if value in ('HOME', 'DOWN', '/') and not announced:
            terminal_marker('ENGAGED')
            announced = True
        return False
    picked = picker_module.tui_pick(flags, ui, 'Details', ['Replay', 'Binge'], state=state,
        live_fn=live, key_fn=key_hook, return_on_quit=True)
    finish(names[picked])
"""
    with Terminal(tmp_path, script, rows=12) as terminal:
        terminal.until(b'\x1b[12;100H')
        if key:
            os.write(terminal.master, key)
            # Slash is consumed by the editor before legacy key hooks.
            if not key.startswith(b'/'):
                terminal.until(b'ENGAGED')
            else:
                terminal.until(b'title:' if key == b'/' else b'Replay\x1b[7m ')
        gate.touch()
        terminal.send_after(b'Continue' if expected == 'continue' else b'\x1b[12;100H', b'\r')
        assert terminal.result() == expected


def test_clearing_filter_after_interaction_does_not_auto_open_single_result(tmp_path):
    script = """
from media_cli.ui.picker_state import PickerState
state = PickerState(query='missing')
finish(picker_module.tui_pick(flags, ui, 'Results', ['Only'], state=state,
    live_fn=lambda q: (['Only'], '', True), auto_select_single_when_done=True,
    return_on_quit=True))
"""
    with Terminal(tmp_path, script, rows=12) as terminal:
        terminal.send_after(b'\x1b[12;100H', b'\x1b')
        terminal.until(b'Only')
        assert terminal.proc.poll() is None
        os.write(terminal.master, b'\x03')
        assert terminal.result() == -5


@pytest.mark.parametrize('key,expected', [(b'', 'continue'), (b'\x1b[H', 'replay'), (b'\x1b[B', 'binge')])
def test_catalog_ready_session_reopen_retains_actual_user_intent(tmp_path, key, expected):
    gate = tmp_path / 'catalog-ready'
    script = f"""
from pathlib import Path
ready_file = Path({str(gate)!r})
def item(name):
    return ViewItem(name, name.title(), details=Inherit)
initial = ViewSpec('details', 'Details', (item('replay'), item('binge')), details=DetailLines(Blank, Blank, Blank))
session = ViewSession(initial, lambda event: None)
announced = False
def updates():
    global announced
    frame = session.frame(session.current.id, session.generation)
    if frame.selection_intent.engaged and not announced:
        terminal_marker('USER-ENGAGED')
        announced = True
    return (ExitSession('catalog-ready'),) if ready_file.exists() else ()
run_view_session(flags, ui, session, updates_fn=updates, position_key=('details',))
ready = ViewSpec(initial.id, initial.prompt, (item('continue'), item('previous'), *initial.items), details=initial.details)
reopened = ViewSession(ready, lambda event: ExitSession(event.item_id) if event.kind == 'select' else None)
terminal_marker('REOPENING')
finish(run_view_session(flags, ui, reopened, position_key=('details',)))
"""
    with Terminal(tmp_path, script, rows=12) as terminal:
        terminal.until(b'\x1b[12;100H')
        if key:
            os.write(terminal.master, key)
            terminal.until(b'USER-ENGAGED')
        gate.touch()
        terminal.until(b'REOPENING')
        terminal.send_after(b'\x1b[12;100H', b'\r')
        assert terminal.result() == expected
