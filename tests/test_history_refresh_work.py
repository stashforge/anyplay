"""Automatic refresh publishes partial results and retires overdue work safely."""
from threading import Event

from media_cli.app import history_refresh_work as work
from media_cli.app.history_refresh_handoff import HistoryRefreshInbox


def entry(identity, provider="example"):
    return dict(show=dict(_id=identity, _provider=provider), translation_type="sub")


def test_timeout_skips_provider_but_keeps_other_provider_and_ignores_late_result(monkeypatch):
    monkeypatch.setattr(work, "AUTO_CHECK_SECONDS", 0.02)
    release = Event()
    finished = Event()
    calls = []

    def refresh(row):
        calls.append(row["show"]["_id"])
        if row["show"]["_id"] == "slow":
            release.wait(2)
            row["show"]["availableEpisodes"] = 99
            finished.set()
        else:
            row["show"]["availableEpisodes"] = 12

    try:
        rows = list(work.refresh_entries(
            [entry("slow"), entry("same"), entry("fast", "other")],
            enrich=lambda rows: None, refresh=refresh, needs_provider=lambda row: True,
        ))
        assert set(calls) == {"slow", "fast"}
        rows = sorted(rows, key=lambda row: {"slow": 0, "same": 1, "fast": 2}[row["show"]["_id"]])
        assert "availableEpisodes" not in rows[0]["show"]
        assert "refresh_error" in " ".join(rows[1]["show"])
        assert rows[2]["show"]["availableEpisodes"] == 12
    finally:
        release.set()
    assert finished.wait(1)
    assert "availableEpisodes" not in rows[0]["show"]


def test_completion_is_available_before_later_title_finishes():
    inbox = HistoryRefreshInbox()
    tickets = inbox.begin([entry("one"), entry("two")])
    accepted = []

    def refresh(rows, active):
        yield rows[0]
        assert inbox.drain(accepted.append) == 1
        assert accepted[0].reference.show_id == "one"
        assert inbox.is_pending(tickets[1])
        yield rows[1]

    inbox.prepare_incrementally(tickets, refresh)
    assert inbox.drain(accepted.append) == 1
    assert not any(inbox.is_pending(ticket) for ticket in tickets)


def test_automatic_batch_budget_skips_network_and_explicit_refresh_can_retry(monkeypatch):
    monkeypatch.setattr(work, "AUTO_BATCH_SECONDS", 0)
    calls = []
    kwargs = dict(enrich=lambda rows: None, refresh=lambda row: calls.append(row), needs_provider=lambda row: True)
    rows = list(work.refresh_entries([entry("one", "budget")], **kwargs))
    assert calls == []
    assert "deferred" in rows[0]["show"]["_provider_catalog_refresh_error"]
    list(work.refresh_entries([entry("one", "budget")], automatic=False, **kwargs))
    assert len(calls) == 1


def test_three_parallel_checks_never_overlap_same_provider():
    from threading import Lock, Thread

    release, three_started = Event(), Event()
    lock = Lock()
    active = set()
    peak = [0]
    seen = []
    rows = []

    def refresh(row):
        provider = row["show"]["_provider"]
        with lock:
            assert provider not in active
            active.add(provider)
            seen.append(row["show"]["_id"])
            peak[0] = max(peak[0], len(active))
            if len(active) == 3:
                three_started.set()
        assert release.wait(2)
        with lock:
            active.remove(provider)

    def run():
        rows.extend(work.refresh_entries(
            [entry("a1", "parallel-a"), entry("a2", "parallel-a"),
             entry("b", "parallel-b"), entry("c", "parallel-c"), entry("d", "parallel-d")],
            enrich=lambda rows: None, refresh=refresh, needs_provider=lambda row: True,
        ))

    thread = Thread(target=run)
    thread.start()
    try:
        assert three_started.wait(1)
        with lock:
            assert len(seen) == 3 and "a2" not in seen and "d" not in seen
    finally:
        release.set()
        thread.join(2)
    assert not thread.is_alive()
    assert peak[0] == 3 and len(rows) == 5


def test_provider_file_lock_allows_other_provider_but_blocks_same_provider(monkeypatch, tmp_path):
    from media_cli.domain import history
    from media_cli.state import paths

    monkeypatch.setattr(paths, "STATE_DIR", str(tmp_path))
    seen = []

    def refresh(row, **kwargs):
        seen.append(row["show"]["_id"])
        if row["show"]["_id"] == "outer":
            assert history.refresh_history_entry_provider_catalog(entry("same", "lock-a")) is False
            assert history.refresh_history_entry_provider_catalog(entry("other", "lock-b")) is True
        return True

    monkeypatch.setattr(history, "_refresh_history_entry_provider_catalog", refresh)
    assert history.refresh_history_entry_provider_catalog(entry("outer", "lock-a")) is True
    assert seen == ["outer", "other"]
