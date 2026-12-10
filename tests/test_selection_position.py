"""Selection position shares the details divider without taking a tab or row."""

from media_cli.core.terminal import display_width, strip_ansi
from media_cli.state.theme import MINT_SCREEN_THEME
from media_cli.ui.list_screen import list_screen_frame
from media_cli.ui.list_selection import ListSelection


def frame(state, width=80, height=24):
    return list_screen_frame(state, "Results", width=width, height=height, info=("Title", "Alternate", "Metadata"))


def test_selection_position_tracks_filter_order_and_theme_accent():
    state = ListSelection(
        [(str(i), {"name": f"Keep {i}" if i % 2 == 0 else f"Other {i}"}) for i in range(10)],
        "",
        selected=8,
        bottom=False,
    )
    rows = frame(state).lines
    assert any(MINT_SCREEN_THEME.prefix(MINT_SCREEN_THEME.resolve_style("screen.position")) + "Selected 9/10" in line for line in rows)
    state.query = "Keep"
    state.filtering = True
    assert any("Selected 5/5" in strip_ansi(line) for line in frame(state).lines)
    visible = state.visible()
    state.visible = lambda: list(reversed(visible))
    assert any("Selected 1/5" in strip_ansi(line) for line in frame(state).lines)
    assert len(rows) == 24


def test_selection_position_ignores_headings_disabled_and_empty_results():
    state = ListSelection(
        [
            ("heading", {"name": "Heading", "heading": True}),
            ("disabled", {"name": "Disabled", "disabled": True}),
            ("one", {"name": "One"}),
            ("two", {"name": "Two"}),
        ],
        "",
        selected=2,
    )
    assert any("Selected 1/2" in strip_ansi(line) for line in frame(state).lines)
    state.query = "missing"
    assert not any("Selected " in strip_ansi(line) for line in frame(state).lines)


def test_position_divider_remains_bounded_on_tiny_and_normal_viewports():
    state = ListSelection([(str(i), {"name": str(i)}) for i in range(30)], "", selected=29)
    for width in (8, 16, 40, 100):
        result = frame(state, width=width)
        assert all(display_width(line) < width for line in result.lines)
        assert any("30/30" in strip_ansi(line) for line in result.lines)
