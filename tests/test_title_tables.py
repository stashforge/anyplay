"""Title tables preserve readable titles and stable identities across widths."""

from copy import deepcopy

import pytest

from media_cli.app.history_menu_view import build_history_items
from media_cli.app.search_results_view import build_search_results_view
from media_cli.core.terminal import display_width, strip_ansi
from media_cli.state.theme import MINT_SCREEN_THEME
from media_cli.ui.title_tables import make_table, table_factory


def shows():
    return [
        dict(
            _id="one",
            _provider="example",
            name="A long title with multiple words and seasons",
            status="FINISHED",
            type="TV",
            episodeCount=12,
            availableEpisodes={"sub": 12},
            _local_progress=3,
            airedStart="2020-04-03",
            score=8.7,
        ),
        dict(_id="two", _provider="example", name="Second title"),
    ]


def items(kind):
    data = shows()
    if kind == "history":
        return build_history_items(
            [dict(show=show, translation_type="sub", has_new_release=index == 0) for index, show in enumerate(data)]
        )
    return build_search_results_view(
        data, provider_id="example", provider_name="Example", query="test", ttype="sub", prompt="Results"
    ).items


@pytest.mark.parametrize(
    "kind,width,keys",
    [
        ("search", 140, ["title", "year", "type", "episodes", "rating"]),
        ("search", 90, ["title", "year", "type", "episodes"]),
        ("search", 60, ["title", "year", "type", "episodes"]),
        ("search", 32, ["title"]),
        ("history", 140, ["title", "watched", "available", "status"]),
        ("history", 90, ["title", "watched", "available", "status"]),
        ("history", 60, ["title", "watched", "available"]),
        ("history", 32, ["title"]),
    ],
)
def test_columns_follow_available_width(kind, width, keys):
    table, rows = make_table(items(kind), width, kind)
    assert [column.key for column in table.columns] == keys
    assert table.widths[0] >= min(width - 3, 28)
    assert all(column.label[0].isupper() for column in table.columns)
    for row in [{}, *rows]:
        assert display_width(table.render(row, theme=MINT_SCREEN_THEME, header=not row)) <= width - 3


def test_values_are_snapshots_missing_values_stay_unknown_and_marker_is_retained():
    data = shows()
    original = deepcopy(data)
    rows = build_history_items(
        [dict(show=show, translation_type="sub", has_new_release=index == 0) for index, show in enumerate(data)]
    )
    table, cells = make_table(rows, 140, "history")
    assert cells[0]["watched"] == "3" and cells[0]["available"] == "12/12"
    assert cells[0]["year"] == "2020" and cells[0]["status"].text == "Finished"
    assert cells[1]["watched"] == cells[1]["available"] == cells[1]["year"] == "-"
    assert strip_ansi(table.render(cells[0], theme=MINT_SCREEN_THEME)).startswith("◆ ")
    assert data == original
    data[0]["_local_progress"] = 7
    assert dict(rows[0].details.metadata.table_values)["watched"] == "3/12"


def test_filtering_and_navigation_reuse_full_list_widths_and_resize_rebuilds():
    current = items("search")
    factory = table_factory(lambda: current)
    table, cells = factory(140)
    assert factory(140)[0] is table
    row = strip_ansi(table.render(cells[1], theme=MINT_SCREEN_THEME, query="Second"))
    assert row.startswith("Second title")
    assert [column.key for column in table.columns] == ["title", "year", "type", "episodes", "rating"]
    assert factory(60)[0] is not table
    assert factory(60) is factory(60)


def test_refresh_spinner_updates_preserve_rows_and_rendered_table_cache():
    from dataclasses import replace

    from media_cli.ui.footer import FooterStatus, StatusKind
    from media_cli.ui.view_model import Blank, DetailLines, ViewSpec
    from media_cli.ui.view_session import UpdateFooter, ViewSession

    view = ViewSpec('history', 'History', items('history'), details=DetailLines(Blank, Blank, Blank))
    session = ViewSession(view)
    factory = table_factory(lambda: session.current.items, 'history')
    table, cells = factory(65)
    rendered = table.render(cells[0], theme=MINT_SCREEN_THEME)
    for i in range(25):
        session.apply(UpdateFooter(view.id, session.generation,
                                  (FooterStatus('Refreshing', StatusKind.LOADING, str(i)),)))
        assert session.current.items is view.items
        assert factory(65)[0] is table
        assert table.render(cells[0], theme=MINT_SCREEN_THEME) is rendered
    # Other non-structural view copies also retain the immutable row snapshot.
    assert replace(view, message='Still refreshing').items is view.items


def test_footer_status_update_validates_only_new_feedback(monkeypatch):
    from media_cli.ui import view_model
    from media_cli.ui.footer import FooterStatus

    view = view_model.ViewSpec('history', 'History', items('history'),
                              details=view_model.DetailLines(view_model.Blank, view_model.Blank, view_model.Blank))
    def unexpected(*args):
        raise AssertionError('Spinner changes must not resolve every row again')
    monkeypatch.setattr(view_model, 'resolve_details', unexpected)
    statuses = [FooterStatus('Refreshing')]
    updated = view.with_footer_statuses(statuses)
    statuses.clear()
    assert updated.footer_statuses == (FooterStatus('Refreshing'),)
    assert updated.items is view.items and not view.footer_statuses
    assert updated.with_footer_statuses(updated.footer_statuses) is updated
    with pytest.raises(TypeError, match='footer_statuses'):
        view.with_footer_statuses(('invalid',))


def test_history_progress_pair_and_right_edge_across_widths():
    source = items("history")
    for width in range(20, 161):
        table, rows = make_table(source, width, "history")
        keys = [column.key for column in table.columns]
        assert ("watched" in keys) == ("available" in keys)
        assert "status" not in keys or "available" in keys
        assert sum(table.widths) + table.gap * (len(keys) - 1) == width - 3
        if "watched" in keys:
            assert table.columns[keys.index("watched")].role == "table.watched"
        assert display_width(table.render(rows[0], theme=MINT_SCREEN_THEME)) <= width - 3


def test_history_unknown_available_total_omits_slash_dash():
    data = shows()[0]
    data.update(episodeCount=None, status="AIRING", availableEpisodes={"sub": 203})
    source = build_history_items([dict(show=data, translation_type="sub", has_new_release=False)])
    table, rows = make_table(source, 140, "history")
    assert rows[0]["available"] == "203"
    assert "\033[38;2;200;200;200m" in table.render(rows[0], theme=MINT_SCREEN_THEME)


def test_search_shortens_episodes_before_hiding_columns():
    narrow, _ = make_table(items('search'),65)
    assert [column.key for column in narrow.columns] == ['title','year','type','episodes']
    assert narrow.columns[-1].label == 'Eps'
    wide, _ = make_table(items('search'),140)
    assert next(column for column in wide.columns if column.key=='episodes').label == 'Episodes'
