"""Shared table geometry; widths passed here include the terminal edge cell."""

COLUMN_GAP = 4
HEADER_ROW = 4
DATA_ROW = HEADER_ROW + 1
RIGHT_INSET = 1
SELECTOR_GUTTER = 1


def table_padding(width, gutter=SELECTOR_GUTTER):
    """Fit the selector and trailing inset, leaving at least one content cell."""
    usable = max(1, width - 1)
    gutter = min(gutter, max(0, usable - 1))
    inset = RIGHT_INSET if usable > gutter + 1 else 0
    return gutter, inset


def content_width(width, gutter=SELECTOR_GUTTER):
    left, right = table_padding(width, gutter)
    return max(1, width - 1 - left - right)


def column_gap(width, cell_widths):
    """Expand only when all chosen columns and a useful title width fit."""
    sizes = tuple(cell_widths)
    return 8 if len(sizes) > 1 and sum(sizes) + 8 * (len(sizes) - 1) <= width else COLUMN_GAP
