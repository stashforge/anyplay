"""Optional OSC 11 report; never wait for a reply or change terminal settings."""
import os
import re

background = None
_requested = False


def request_background(fd: int) -> None:
    global _requested
    if _requested:
        return
    from .selection_style import configured_style
    style = configured_style()
    if style not in {'fade', 'solid'} and not style.startswith('fade-#'):
        return
    from ..state.theme import MINT_SCREEN_THEME
    if MINT_SCREEN_THEME.background is not None:
        return
    _requested = True
    try:
        os.write(fd, b'\x1b]11;?\x07')
    except OSError:
        pass


def accept_report(raw: bytes) -> bool:
    global background
    match = re.fullmatch(rb'\x1b\]11;rgb:([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})(?:\x07|\x1b\\)', raw)
    if match:
        background = tuple(round(int(part, 16) * 255 / (16 ** len(part) - 1)) for part in match.groups())
        import sys
        picker = sys.modules.get('media_cli.ui.picker')
        if picker is not None:
            picker._needs_redraw = True
    return bool(match)


def reset() -> None:
    global background, _requested
    background, _requested = None, False
    import sys
    reader = sys.modules.get('media_cli.ui.picker_render')
    if reader is not None:
        reader._osc_reply.clear()
