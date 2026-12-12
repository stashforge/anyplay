"""Shared fixed header, anchored rows, selection information and status layout."""
from dataclasses import dataclass

from ..core.terminal import display_width, sanitize_input_text, sanitize_terminal_text, truncate_display
from ..state.theme import MINT_SCREEN_THEME
from .covers import compact_cover, info_cover_size, placeholder_cover, poster_symbol_lines, poster_uses_native_protocol
from .row_text import render_row_text
from .screen_chrome import RESET, place_footer, role_prefix, screen_header, shortcut_footer, table_heading
from .styled_text import StyledText, TextRun, render_styled_text
from .table_layout import DATA_ROW


@dataclass
class ScreenFrame:
    lines: list[str]
    poster: str = ""
    poster_row: int = 0
    poster_column: int = 0
    poster_width: int = 12
    poster_height: int = 8


def list_column_label(title):
    text = title.casefold()
    for words, label in ((('files', 'select file'), 'file'), (('episode', 'progress'), 'episode'), (('provider',), 'provider'),
                         (('artist',), 'artist'), (('studio',), 'studio'), (('playlist',), 'playlist'),
                         (('song', ' · theme'), 'song'), (('version',), 'version'),
                         (('quality', 'mirror'), 'quality'), (('details', 'playback', 'settings'), 'action')):
        if any(word in text for word in words):
            return label
    return 'title'


def list_screen_frame(state, title, *, width, height, info=(), status="", badge="", shortcuts=(),
                      placeholder="Filter…", cursor_visible=True, completion="", poster=None, reserve_cover=False, summary_context="", status_priority=False, summary_noun="results", empty="No matching results", theme=MINT_SCREEN_THEME, tabs=None, columns_header="", show_empty_info=False, responsive_chrome=False):
    lines = [""] * max(1, height)
    if state.filtering and ':' not in placeholder:
        from .smart_filter import field_completion, filter_hint, filter_placeholder
        schema = state.filter_schema
        placeholder = filter_placeholder(schema)
        if not completion and state.cursor == len(state.query):
            completion = field_completion(state.query, schema)
        hint = filter_hint(state.query, schema)
        if hint and not status_priority:
            status = role_prefix(theme, 'muted') + hint + RESET
    limit = max(1, width - 1)
    def style(role):
        return role_prefix(theme, role)
    def put(row, text):
        if 0 <= row < height - 2:
            lines[row] = truncate_display(text, limit)
    heading, divider = screen_header(title, width=limit, badge=badge)
    put(0, render_styled_text(heading, width=width, theme=theme))
    put(1, render_styled_text(divider, width=width, theme=theme))
    visible = state.visible()
    result_count = getattr(state, "result_count", len(visible))
    result_total = getattr(state, "result_total", len(state.entries))
    summary = f"{result_count}/{result_total} {summary_noun}" if state.filtering else f"{result_count} {summary_noun}"
    styled_context = summary_context if isinstance(summary_context, StyledText) else None
    context = sanitize_terminal_text(styled_context.text if styled_context else summary_context)
    # Reserve three count digits without moving the count away from column zero.
    count_slot = f"999/999 {summary_noun}" if state.filtering else f"999 {summary_noun}"
    summary_width = max(display_width(summary), display_width(count_slot))
    summary_line = style("counter") + summary + RESET
    if context or (tabs is not None and tabs.items):
        summary_line += " " * (summary_width - display_width(summary))
    wrapped_tabs = False
    if responsive_chrome and tabs is not None and tabs.items:
        from .navigation_tabs import responsive_tab_variants, fit_tab_variants
        variants = responsive_tab_variants(tabs, {"Completed": "Done"})
        summary_line = style("counter") + summary + RESET
        # A fixed count slot is shared across categories and filtering states.
        summary_width = max(summary_width, display_width(f"{result_total}/{result_total} {summary_noun}"))
        if context:
            summary_line += style("muted") + " · " + context + RESET
            summary_width += display_width(context) + 3
        choice = fit_tab_variants(variants, limit - summary_width - 12)
        wrapped_tabs = choice is None
        if wrapped_tabs:
            choice = fit_tab_variants(variants, limit) or variants[-1]
            selected_tabs, separator = choice
            put(3, render_styled_text(selected_tabs.window_content(limit, separator=separator, full_active=True), width=width, theme=theme))
        else:
            selected_tabs, separator = choice
            labels = selected_tabs.right_content(limit - summary_width - 12, separator=separator, full_active=True)
            summary_line += " " * max(12, summary_width - display_width(summary) - (display_width(context) + 3 if context else 0) + 12)
            summary_line += render_styled_text(labels, width=width, theme=theme)
    elif tabs is not None and tabs.items:
        budget = summary_width + 3 + (display_width(context) + 3 if context else 0)
        available = limit - budget
        if available < 10 and context:
            context = ""
            budget = summary_width + 3
            available = limit - budget
        if available < 10:
            summary_line = ""
            budget, available = 0, limit
        from .navigation_tabs import tab_windows
        windows = tab_windows(state)
        viewport = windows.setdefault((title, tuple(item.id for item in tabs.items)), {})
        labels = tabs.right_content(max(1, available), viewport=viewport)
        if context:
            summary_line += style("muted") + " · " + context + RESET
        if summary_line:
            summary_line += "   "
        summary_line += render_styled_text(labels, width=max(1, available) + 1, theme=theme)
    elif context:
        summary_line += style("muted") + " · " + RESET
        summary_line += render_styled_text(styled_context, width=max(1, limit-summary_width-3), theme=theme) if styled_context else style("muted") + context + RESET
    put(2, summary_line)
    from .selection_style import configured_style, paint_selection, selector
    from .selection_style import pointer as selection_pointer
    selection_style = configured_style()
    gutter = display_width(selection_pointer(selection_style))
    rows_start = (DATA_ROW if columns_header else 4) + int(wrapped_tabs)
    if not state.bottom:
        header = ' ' * gutter + (columns_header or style('screen.column') + list_column_label(title) + RESET)
        put(rows_start - 1, table_heading(header, limit, theme) if columns_header else header)
    poster_width, cover_rows = info_cover_size()
    if poster:
        poster = compact_cover(poster) or ("" if poster_uses_native_protocol(poster) else poster)
    has_info = bool(visible and state.selected in visible) or show_empty_info
    has_cover_slot = bool(poster or reserve_cover) and width >= 60 and height >= 26 and has_info
    if has_cover_slot and not poster:
        poster = placeholder_cover()
    info_count = (5 if len(info) >= 5 and height >= 26 else 4) if height >= 17 else (2 if height >= 12 else 1)
    # Keep the selected title's cover and information together in one panel.
    poster_height = cover_rows if has_cover_slot else 0
    panel_height = max(info_count, poster_height)
    info_start = max(rows_start, height - panel_height - 4)
    region = max(0, info_start - rows_start)
    capacity = region
    pos = visible.index(state.selected) if state.selected in visible else 0
    start = min(max(0, state.scroll_start), max(0, len(visible) - capacity))
    if capacity and pos < start:
        start = pos
    elif capacity and pos >= start + capacity:
        start = pos - capacity + 1
    state.scroll_start = start
    shown = visible[start:start + capacity]
    rows_top = info_start - len(shown) if state.bottom else rows_start
    if columns_header and state.bottom:
        put(rows_top - 1, table_heading(' ' * gutter + columns_header, limit, theme))
    poster_row = info_start + 1
    native = ""
    if poster_height:
        if poster_uses_native_protocol(poster):
            native = poster
        else:
            for offset, line in enumerate(poster_symbol_lines(poster, poster_height, width)):
                put(poster_row + offset, truncate_display(line, poster_width))
    # Only legacy aligned hints need the full-list name width. Tables and inline
    # hints must not measure every off-screen title on each arrow repeat.
    aligned_hints = any(state.entries[index][1].get("hint") and
                        not state.entries[index][1].get("inline_hint") and
                        not state.entries[index][1].get("heading") for index in shown)
    name_width = (max((display_width(sanitize_terminal_text(meta.get("name", key)))
                       for key, meta in state.entries), default=0) if aligned_hints else 0)
    for offset, index in enumerate(shown):
        key, meta = state.entries[index]
        indentation = min(max(0, meta.get("indentation", 0)), max(0, limit - gutter - 1))
        if meta.get("heading"):
            renderer = meta.get("render_name")
            label = renderer(False, max(1, limit - gutter - indentation)) if callable(renderer) else None
            put(rows_top + offset, ' ' * (gutter + indentation) + (label if label is not None else style('muted') + sanitize_terminal_text(meta['name'])) + RESET)
            continue
        name = sanitize_terminal_text(meta.get("name", key))
        hint = sanitize_terminal_text(meta.get("hint", ""))
        pointer = selector(selection_style, theme) if index == state.selected else " " * gutter
        name_role = "row_selected" if index == state.selected and theme.row_selected != theme.row_normal else "row_normal"
        renderer = meta.get("render_name")
        rendered = renderer(index == state.selected and theme.row_selected != theme.row_normal, max(1, limit - gutter - indentation)) if callable(renderer) else None
        name_text = (style("success") + meta["prefix"] + RESET if meta.get("prefix") else "") + (rendered if rendered is not None else render_row_text(StyledText((TextRun(name, name_role),)), columns=max(1, limit - gutter), query=state.query, theme=theme))
        padding = (" " if meta.get("inline_hint") else
                   " " * max(2, name_width - display_width(name) + 2)) if hint else ""
        if index == state.selected and selection_style in {'arrow-accent', 'bar-accent'}:
            name_text = paint_selection(name_text, limit - gutter, theme, selection_style)
        row = RESET + " " * indentation + pointer + name_text + RESET
        hint_text = style("muted") + padding + hint + RESET if hint else ""
        has_background = index == state.selected and selection_style not in {'arrow', 'arrow-accent', 'bar', 'bar-accent'}
        if columns_header:
            # Tables need one uniform highlight connecting every visible column.
            row += hint_text
            if has_background:
                table_style = 'solid' if selection_style.startswith('fade') else selection_style
                row = paint_selection(row, limit, theme, table_style, full_width=True)
        else:
            # Supporting hints stay on the normal canvas with their muted color.
            if has_background:
                row = paint_selection(row, limit, theme, selection_style)
            row += hint_text
        put(rows_top + offset, row)
    divider = style("separator") + "─" * limit + RESET
    ordered = [index for index in visible if not state.entries[index][1].get("disabled")
               and not state.entries[index][1].get("heading")]
    if state.selected in ordered:
        position = f"{ordered.index(state.selected) + 1}/{len(ordered)}"
        label = "Selected " + position
        if display_width(label) > limit:
            label = position
        used = min(limit, display_width(label))
        gap = " " if used < limit else ""
        divider = style("screen.position") + truncate_display(label, limit) + RESET + gap
        divider += style("separator") + "─" * max(0, limit - used - len(gap)) + RESET
    put(info_start, divider)
    if has_info:
        for offset, line in enumerate(info[:info_count]):
            indent = poster_width + 1 if poster_height else 0
            row = info_start + 1 + offset
            content = " " * indent + truncate_display(line, max(1, limit - indent))
            # Symbol covers share the row; native covers overlay the reserved area.
            if poster_height and not native:
                cover = lines[row]
                content = cover + " " * max(0, indent - display_width(cover)) + truncate_display(line, max(1, limit - indent))
            put(row, content)
    else:
        put(info_start + 1, style("secondary") + empty + RESET)
    if height >= 2:
        query = None
        if state.filtering:
            text = sanitize_input_text(state.query) if state.query else placeholder
            cursor = min(state.cursor, len(text)) if state.query else 0
            before, under, after = text[:cursor], text[cursor:cursor + 1] or " ", text[cursor + 1:]
            if completion and cursor == len(text):
                under, after = completion[0], completion[1:]
            block = "\033[7m" + under + "\033[27m" if cursor_visible else under
            query = (style("muted") if not state.query else "") + before
            query += (style("muted") if completion and cursor == len(text) else "") + block + after + RESET
        lines = place_footer(lines, height, shortcut_footer(width, shortcuts, query=query, message=status, message_priority=status_priority, theme=theme, responsive=responsive_chrome))
    return ScreenFrame(lines, native, poster_row + 1, 0, poster_width, poster_height)


def info_text_width(width, height, has_cover):
    """The same cell reservation used when placing cover-adjacent detail rows."""
    return max(1, width - (info_cover_size()[0] + 1 if has_cover and width >= 60 and height >= 26 else 0))
