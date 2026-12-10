"""Loading animation must not interrupt held navigation by retiring its picker."""
import os

from test_ui_view_terminal import Terminal


def test_arrow_repeats_survive_loading_spinner_with_one_picker(tmp_path):
    script = '''
from media_cli.context import UiState
from media_cli.app.details_menu_controller import run_details_menu
from media_cli.app.details_menu_view import build_details_menu_view, DetailsMenuOption
from media_cli.ui import session_screen
ui = UiState(ui_show_ctx={'_id':'one','name':'Example'})
options = tuple(DetailsMenuOption('A'+str(i), 'Option '+str(i)) for i in range(12))
started = time.monotonic()
calls = []
original = session_screen.action_picker
def tracked(*args, **kwargs):
    calls.append(True)
    return original(*args, **kwargs)
session_screen.action_picker = tracked
def read():
    phase = min(5, int((time.monotonic()-started)/.12))
    return build_details_menu_view(ui.ui_show_ctx, options,
        view_id='details:example:one', image_key='example:one', ttype='sub',
        loading_message='Loading episodes', loading_indicator='PHASE-'+str(phase))
result = run_details_menu(flags, ui, read_view=read, switch_translation=lambda:None,
                          information=lambda:None)
finish(dict(selected=result.action_id, picker_calls=len(calls)))
'''
    with Terminal(tmp_path, script) as terminal:
        terminal.send_after(b'PHASE-1', b'\x1b[B' * 7)
        terminal.until(b'PHASE-5')
        os.write(terminal.master, b'\r')
        assert terminal.result() == {'selected': 'A7', 'picker_calls': 1}
