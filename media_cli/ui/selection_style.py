"""Configurable shared row selection; no provider or metadata dependencies."""
from functools import lru_cache
import re

from ..core.terminal import display_width, strip_ansi, truncate_display

STYLES = ('arrow', 'arrow-accent', 'bar', 'bar-accent', 'solid', 'fade')


def parse_style(value):
    """Strict command validation, shared with forgiving config loading."""
    value = str(value or '').strip().lower()
    if value in STYLES:
        return value
    match = re.fullmatch(r'fade-[#$]([0-9a-f]{6})', value)
    return 'fade-#' + match[1] if match else None


def normalize_style(value):
    value = str(value or '').strip().lower()
    value = {'fade-none': 'bar', 'fade-accent': 'bar-accent', 'fade-default': 'fade'}.get(value, value)
    return parse_style(value) or ('fade' if value.startswith('fade') else 'arrow')


@lru_cache(maxsize=1)
def configured_style():
    from ..state.config import load_config_file
    from ..state.paths import CONFIG_PATH
    return normalize_style(load_config_file(CONFIG_PATH, disabled=True).get('selection_style'))


def rgb(color):
    if isinstance(color, tuple):
        return color
    if isinstance(color, int):
        if color < 16:
            return ((0,0,0),(128,0,0),(0,128,0),(128,128,0),(0,0,128),(128,0,128),(0,128,128),(192,192,192),
                    (128,128,128),(255,0,0),(0,255,0),(255,255,0),(0,0,255),(255,0,255),(0,255,255),(255,255,255))[color]
        if color >= 232:
            return (8 + (color - 232) * 10,) * 3
        value = color - 16
        levels = (0,95,135,175,215,255)
        return levels[value // 36], levels[value // 6 % 6], levels[value % 6]
    return None


def pointer(style):
    return '❯ ' if normalize_style(style).startswith('arrow') else '▍'


def selector(style, theme):
    """Paint only the selector cell; the following title never inherits its fill."""
    fill = '\x1b[48;2;48;48;48m' if style in {'bar', 'bar-accent'} else ''
    return theme.prefix(theme.prompt) + fill + pointer(style) + theme.reset


def paint_selection(text, width, theme, style=None, *, full_width=False):
    style = normalize_style(style or configured_style())
    if style in {'arrow', 'bar'}:
        return text
    accent = rgb(theme.prompt.foreground) or (140, 210, 140)
    fg = f'\x1b[38;2;{accent[0]};{accent[1]};{accent[2]}m'
    if style in {'arrow-accent', 'bar-accent'}:
        return fg + strip_ansi(text) + theme.reset
    # Highlight the visible row content, not the unused list width. ANSI spans
    # and wide glyphs retain their display-cell budget.
    tokens = re.split(r'(\x1b\[[0-9;]*m)', text)
    for index in range(len(tokens) - 1, -1, -1):
        if tokens[index].startswith('\x1b['):
            continue
        tokens[index] = tokens[index].rstrip()
        if tokens[index]:
            break
    text = ''.join(tokens)
    text_width = display_width(strip_ansi(text))
    # Give fades a 10% tail after the label; solid fills remain text-sized.
    highlight_width = width if full_width else (text_width * 11 + 9) // 10 if style.startswith('fade') else text_width
    width = max(1, min(width, highlight_width))
    from . import terminal_background
    endpoint = rgb(theme.background) or terminal_background.background
    if endpoint is None and style.startswith('fade-#'):
        endpoint = tuple(int(style[index:index + 2], 16) for index in (6, 8, 10))
    solid_fallback = style == 'solid' and endpoint is None
    if solid_fallback:
        # A neutral base produces a subdued uniform tint, not an opaque accent slab.
        endpoint = (33, 33, 33)
    if endpoint is None:
        # Unknown canvas: a solid accent highlight has a deterministic contrast.
        ink = (0,0,0) if sum(accent) > 380 else (255,255,255)
        bounded = truncate_display(strip_ansi(text), max(1, width))
        bounded += ' ' * max(0, width - display_width(bounded))
        return f'\x1b[48;2;{accent[0]};{accent[1]};{accent[2]}m\x1b[38;2;{ink[0]};{ink[1]};{ink[2]}m' + bounded + theme.reset
    opacity = .18 if style == 'solid' else .27
    start = tuple(round(a * opacity + b * (1 - opacity)) for a, b in zip(accent, endpoint))
    width = max(1, width)
    fade_cells = width
    bounded = truncate_display(text, width)
    bounded += ' ' * max(0, width - display_width(strip_ansi(bounded)))
    fallback_ink = '\x1b[38;2;210;215;230m' if solid_fallback else ''
    if style == 'solid':
        # A uniform fill needs one color, not RGB interpolation for every cell.
        bg = f'\x1b[48;2;{start[0]};{start[1]};{start[2]}m'
        pieces = [fallback_ink, bg]
        for token in re.split(r'(\x1b\[[0-9;]*m)', bounded):
            pieces.append(token)
            if token.startswith('\x1b['):
                if solid_fallback and token == '\x1b[0m':
                    pieces.append(fallback_ink)
                pieces.append(bg)
        return ''.join(pieces) + theme.reset
    output, cell = [fallback_ink], 0
    for token in re.split(r'(\x1b\[[0-9;]*m)', bounded):
        if token.startswith('\x1b['):
            output.append(token)
            if solid_fallback and token == '\x1b[0m':
                output.append(fallback_ink)
            continue
        for char in token:
            t = 0 if style == 'solid' else min(1, cell / max(1, fade_cells - 1))
            color = tuple(round(a + (b - a) * t) for a, b in zip(start, endpoint))
            bg = f'\x1b[48;2;{color[0]};{color[1]};{color[2]}m'
            output.append(bg + char)
            cell += display_width(char)
    return ''.join(output) + theme.reset
