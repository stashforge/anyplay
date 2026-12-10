"""Stateless picker key decoding and item rendering."""

import logging
import os
import select
import time

from ..core.terminal import sanitize_terminal_text, truncate_display
from .fuzzy import fuzzy_highlight, fuzzy_match
from .key_codes import decode_key_bytes
from .spinner import spinner_frame

NORMAL = "\033[38;5;252m"
SELECTED = "\033[1;97m"
MATCH = "\033[38;2;137;180;250m"
RESET = "\033[0m"


def loading_frame(style=None):
    return spinner_frame(style)


_osc_reply = bytearray()


def _read_osc_report(descriptor):
    deadline = time.monotonic() + .05
    while select.select([descriptor], [], [], max(0, deadline - time.monotonic()))[0]:
        byte = os.read(descriptor, 1)
        if not byte:
            break
        if byte == b'\x03':
            _osc_reply.clear()
            return 'CTRL_C'
        if len(_osc_reply) < 256:
            _osc_reply.extend(byte)
        else:
            # Keep only the tail needed to recognize ST after an oversized report.
            _osc_reply[:] = b'\x1b]invalid;' + _osc_reply[-1:] + byte
        if byte == b'\x07' or _osc_reply.endswith(b'\x1b\\'):
            from .terminal_background import accept_report
            accept_report(bytes(_osc_reply))
            _osc_reply.clear()
            break
        if time.monotonic() >= deadline:
            break
    return 'TERMINAL_REPORT'


def get_key(descriptor):
    if _osc_reply:
        return _read_osc_report(descriptor)
    char = os.read(descriptor, 1)
    if char == b"\x1b":
        deadline = time.monotonic() + .05
        if select.select([descriptor], [], [], .025)[0]:
            second = os.read(descriptor, 1)
            if second == b"]":
                _osc_reply.extend(char + second)
                return _read_osc_report(descriptor)
            if second in (b"[", b"O"):
                rest = b""
                while len(rest) < 32:
                    # A busy phone may deschedule us past the deadline with the
                    # complete arrow already queued. Drain ready bytes without
                    # extending the wait, rather than dropping that valid key.
                    remaining = max(0, deadline - time.monotonic())
                    if not select.select([descriptor], [], [], remaining)[0]:
                        break
                    byte = os.read(descriptor, 1)
                    if not byte:
                        break
                    rest += byte
                    if b"\x40" <= byte <= b"\x7e":
                        return decode_key_bytes(char + second + rest)
                logging.getLogger(__name__).debug("Incomplete terminal key sequence discarded; UI remains responsive")
                return "UNKNOWN"
            return decode_key_bytes(char + second)
    return decode_key_bytes(char)





def match(query, text):
    if not query:
        return 0, set()
    res = fuzzy_match(query, text)
    if res is None:
        return None
    return res[0], res[1]


def clear_terminal_images():
    return "\033_Ga=d\x1b\\"


def render_item(raw, query, selected, max_w=0):
    plain = sanitize_terminal_text(raw)
    if max_w > 0:
        plain = truncate_display(plain, max_w)
    dimmed = "\033[38;5;244m" in raw or "\033[2m" in raw
    if selected:
        base = SELECTED
    elif dimmed:
        base = "\033[38;5;244m"
    else:
        base = NORMAL

    if not query:
        return f"{base}{plain}{RESET}"
    res = fuzzy_match(query, plain)
    if res is None:
        return f"{base}{plain}{RESET}"
    _, indices = res
    highlight = MATCH if not selected else "\033[1;97m\033[4m"
    return fuzzy_highlight(plain, indices, base_style=base, match_style=highlight, reset_style=RESET)
