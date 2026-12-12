"""Small theme-aware table projection shared by list screens.

Widths are chosen from the full data set, so filtering never shifts columns.
Optional trailing columns disappear only when their minimum widths cannot fit.
"""
from .table_layout import COLUMN_GAP, column_gap
from dataclasses import dataclass
from collections import OrderedDict
from ..core.terminal import display_width, sanitize_terminal_text, truncate_display
from .styled_text import StyledText, TextRun, render_styled_text


def _cell_text(value):
    return sanitize_terminal_text(value.text if isinstance(value, StyledText) else value)


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    minimum: int = 4
    role: str = 'row_normal'
    optional: bool = True
    align: str = 'left'


class Table:
    def __init__(self, columns, rows, width, *, gap=None, stretch=None):
        self._render_theme = None
        self._render_cache = OrderedDict()
        automatic_gap = gap is None
        gap = COLUMN_GAP if automatic_gap else gap
        self.gap = gap
        self.columns = list(columns)
        self.widths = [max(display_width(column.label), column.minimum,
                           max((display_width(_cell_text(row.get(column.key, ''))) for row in rows), default=0))
                       for column in self.columns]
        width = max(1, width)
        while len(self.columns) > 1 and sum(c.minimum for c in self.columns) + gap*(len(self.columns)-1) > width:
            index = next((i for i in range(len(self.columns)-1,0,-1) if self.columns[i].optional), None)
            if index is None:
                break
            self.columns.pop(index)
            self.widths.pop(index)
        if automatic_gap:
            sizes = [max(c.minimum, min(w, 28)) if i == 0 else w
                     for i, (c, w) in enumerate(zip(self.columns, self.widths))]
            gap = self.gap = column_gap(width, sizes)
        while sum(self.widths) + gap*(len(self.columns)-1) > width:
            candidates = [i for i,c in enumerate(self.columns) if self.widths[i] > c.minimum]
            if not candidates:
                break
            index = max(candidates, key=lambda i:self.widths[i]-self.columns[i].minimum)
            self.widths[index] -= 1
        if len(self.columns) == 1:
            self.widths[0] = min(self.widths[0],width)

        if stretch is not None:
            index = next((i for i, column in enumerate(self.columns) if column.key == stretch), None)
            if index is not None:
                self.widths[index] += max(0, width - sum(self.widths) - gap * (len(self.columns) - 1))

    def render(self, row, *, theme, query='', header=False):
        from .row_text import render_row_text
        if self._render_theme is not theme:
            self._render_cache.clear()
            self._render_theme = theme
        contents = tuple(
            column.label if header else (
                content if isinstance(content := row.get(column.key, ''), StyledText) else _cell_text(content)
            ) for column in self.columns
        )
        key = (tuple(self.columns), tuple(self.widths), self.gap, query, header, contents)
        cached = self._render_cache.get(key)
        if cached is not None:
            self._render_cache.move_to_end(key)
            return cached
        output = []
        for column,width in zip(self.columns,self.widths):
            content = (column.label[:1].upper() + column.label[1:]) if header else row.get(column.key, '')
            value = truncate_display(_cell_text(content),width)
            role = 'screen.column' if header else column.role
            styled = content if isinstance(content, StyledText) and not header else StyledText((TextRun(value,role),))
            padding = max(0, width-display_width(value))
            if column.align == 'right':
                output.append(' '*padding)
            output.append(render_styled_text(styled,width=width+1,theme=theme) if header else
                          render_row_text(styled,columns=width,query=query,theme=theme))
            output.append(' '*((padding if column.align != 'right' else 0)+self.gap))
        rendered = ''.join(output[:-1])
        self._render_cache[key] = rendered
        if len(self._render_cache) > 1024:
            self._render_cache.popitem(last=False)
        return rendered
