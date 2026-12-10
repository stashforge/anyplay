"""Normal search supplies typed data and consumes stable-ID selection events."""

from types import SimpleNamespace

import pytest

from media_cli.app.search_results_controller import SearchResultsController
from media_cli.context import UiState
from media_cli.ui.view_session import UiEvent


@pytest.fixture(autouse=True)
def local_metadata(monkeypatch):
    monkeypatch.setattr("media_cli.core.network.is_confirmed_offline", lambda: False)
    monkeypatch.setattr("media_cli.domain.titles.get_cached_title_language", lambda: "romaji")


def source():
    data = SimpleNamespace(shows=[], loading="Searching...", done=False, error="")
    return data, (
        lambda query: ([], "unused formatted header", data.done),
        lambda: data.shows,
        lambda: data.loading,
        lambda: data.error,
    )


def controller(readers, *, select=lambda show: True, info=lambda show: None, ui=None):
    return SearchResultsController(
        *readers,
        ui=ui or UiState(),
        provider_id="anikoto",
        provider_name="Anikoto",
        query="example",
        ttype="sub",
        prompt="Search Anime",
        auto_single=True,
        select=select,
        information=info,
    )


def send(control, kind, item_id=None, value=None):
    return control.session.dispatch(
        UiEvent(kind, control.session.current.id, control.session.generation, item_id, value)
    )


def publish(control):
    for command in control.updates(force=True):
        control.session.apply(command)


def test_live_rows_keep_cursor_on_identity_when_source_reorders():
    data, readers = source()
    control = controller(readers)
    assert control.session.current.state == "loading"
    data.shows = [{"_id": "one", "name": "Same"}, {"_id": "two", "name": "Same"}]
    publish(control)
    control.session.position.selected_id = "anikoto:two"
    data.shows.reverse()
    publish(control)
    assert control.session.position.selected_id == "anikoto:two"
    assert control.session.current.items[0].id == "anikoto:two"
    assert not control.session.exited


def test_selection_uses_displayed_identity_not_latest_source_index():
    data, readers = source()
    one, two = {"_id": "one", "name": "Same"}, {"_id": "two", "name": "Same"}
    data.shows, data.done, data.loading = [one, two], True, ""
    chosen = []
    control = controller(readers, select=lambda show: chosen.append(show) or True)
    data.shows.reverse()
    send(control, "select", "anikoto:one")
    assert chosen == [one]
    assert control.session.result.kind == "selected"
    assert control.session.result.show is one


def test_failed_or_cancelled_selection_retains_filter_and_cursor():
    data, readers = source()
    data.shows, data.done, data.loading = [{"_id": "one", "name": "Example"}], True, ""
    control = controller(readers, select=lambda show: False)
    control.session.position.query = "exa"
    send(control, "select", "anikoto:one")
    assert not control.session.exited
    assert control.session.position.query == "exa"
    assert control.session.position.selected_id == "anikoto:one"


@pytest.mark.parametrize("kind", ["back", "quit"])
def test_back_and_quit_are_distinct_typed_outcomes(kind):
    _, readers = source()
    control = controller(readers)
    send(control, kind)
    assert control.session.result.kind == kind


def test_finished_empty_search_returns_to_query_entry_without_fake_rows():
    data, readers = source()
    control = controller(readers)
    data.done, data.loading, data.error = True, "", "Provider unavailable"
    publish(control)
    assert control.session.result.kind == "empty"
    assert control.session.result.error == "Provider unavailable"


def test_information_uses_domain_record_not_synthetic_cover_show():
    data, readers = source()
    show = {"_id": "one", "name": "Example"}
    data.shows, data.done, data.loading = [show], True, ""
    information = []
    control = controller(readers, info=information.append)
    send(control, "action", "anikoto:one", "information")
    assert information == [show]
    assert not control.session.exited


def test_completed_visible_cover_is_retained_only_for_same_item_and_url():
    data, readers = source()
    show = {"_id": "one", "name": "Example", "thumbnail": "https://images.test/a"}
    data.shows, data.done, data.loading = [show], True, ""
    ui = UiState()
    ui.hovered_show_obj = {
        "_image_key": "anikoto:one",
        "thumbnail": show["thumbnail"],
        "_poster_status": "ready",
        "_poster_raw": "COVER",
    }
    control = controller(readers, ui=ui)
    send(control, "select", "anikoto:one")
    assert show["_poster_raw"] == "COVER"


def test_refresh_reuses_unchanged_rows_and_invalidates_changed_metadata():
    data, readers = source()
    one, two = {'_id':'one', 'name':'One', 'score':7.2}, {'_id':'two', 'name':'Two'}
    data.shows, data.done, data.loading = [one, two], True, ''
    control = controller(readers)
    first, second = control.session.current.items
    publish(control)
    assert control.session.current.items[0] is first
    assert control.session.current.items[1] is second
    one['_poster_raw'] = object()
    publish(control)
    assert control.session.current.items[0] is first
    one['score'] = 9.1
    publish(control)
    changed = control.session.current.items[0]
    assert changed is not first
    assert control.session.current.items[1] is second
    assert '9.1' in changed.details.metadata.text
    one['genres'] = ['Magic']
    one['thumbnail'] = 'https://images.test/new.jpg'
    publish(control)
    assert control.session.current.items[0] is not changed
    assert control.session.current.items[0].image.url == 'https://images.test/new.jpg'


def test_item_cache_rebinds_provider_record_and_prunes_removed_rows():
    data, readers = source()
    data.shows, data.done, data.loading = [{'_id':'one','name':'One'}, {'_id':'two','name':'Two'}], True, ''
    control = controller(readers)
    original = control.session.current.items[0]
    replacement = {'_id':'one','name':'One'}
    data.shows = [replacement]
    publish(control)
    assert control.session.current.items[0] is not original
    assert control.session.current.items[0].reference is replacement
    assert set(control._item_cache) == {'anikoto:one'}


def test_unchanged_rows_skip_expensive_projection_and_nested_changes_refresh(monkeypatch):
    from media_cli.app import search_results_view
    from unittest.mock import Mock
    project = Mock(wraps=search_results_view.build_show_detail_lines)
    monkeypatch.setattr(search_results_view, 'build_show_detail_lines', project)
    data, readers = source()
    record = {'_id': 'one', 'name': 'One', 'genres': ['Action']}
    data.shows, data.done, data.loading = [record], True, ''
    control = controller(readers)
    assert project.call_count == 1
    first = control.session.current.items[0]
    publish(control)
    assert project.call_count == 1
    record['genres'].append('Magic')
    publish(control)
    assert project.call_count == 2
    assert control.session.current.items[0] is not first
    assert 'Magic' in dict(control.session.current.items[0].filter_values)['genre']


def test_republished_identical_record_rebinds_without_rebuilding_details(monkeypatch):
    from media_cli.app import search_results_view
    from unittest.mock import Mock
    project = Mock(wraps=search_results_view.build_show_detail_lines)
    monkeypatch.setattr(search_results_view, 'build_show_detail_lines', project)
    data, readers = source()
    data.shows, data.done, data.loading = [{'_id': 'one', 'name': 'One'}], True, ''
    control = controller(readers)
    old = control.session.current.items[0]
    replacement = dict(data.shows[0])
    data.shows = [replacement]
    publish(control)
    assert control.session.current.items[0].reference is replacement
    assert control.session.current.items[0].details is old.details
    assert project.call_count == 1
