from datetime import date, datetime
from types import SimpleNamespace

from media_cli.domain import history


def entry(identity='demo', **fields):
    return {'show': {'_id': identity, '_provider': 'example', 'status': 'AIRING', **fields},
            'translation_type': 'sub'}


def test_future_known_release_checks_daily_or_at_release(monkeypatch):
    monkeypatch.setattr(history, 'HISTORY_REFRESH_COOLDOWN_SECONDS', 3600)
    last = 1_700_000_000
    row = entry(_provider_catalog_checked_at=last, _next_airing_at=last + 7 * 86400)
    assert history.history_entry_refresh_due_at(row, now=last + 4000) == last + 86400
    assert not history.history_entry_refresh_is_stale(row, now=last + 4000)
    row['show']['_next_airing_at'] = last + 7200
    assert history.history_entry_refresh_due_at(row, now=last + 4000) == last + 7200
    assert history.history_entry_refresh_is_stale(row, now=last + 7200)
    # Explicit interval remains exact (manual refresh callers bypass this gate).
    assert history.history_entry_refresh_due_at(row, now=last + 4000, cooldown=3600) == last + 3600


def test_failures_unknown_and_finished_keep_existing_interval(monkeypatch):
    monkeypatch.setattr(history, 'HISTORY_REFRESH_COOLDOWN_SECONDS', 3600)
    for row in [entry(_provider_catalog_checked_at=10000),
                entry(_provider_catalog_failed_at=10000, _next_airing_at=20000),
                entry(status='FINISHED', _provider_catalog_checked_at=10000, _next_airing_at=20000)]:
        assert history.history_entry_refresh_due_at(row, now=11000) == 13600


def test_clock_skew_or_bad_timestamps_cannot_suppress_checks():
    assert history.history_entry_refresh_due_at(entry(_provider_catalog_checked_at=20000), now=10000) == 0
    assert history.history_entry_refresh_due_at(entry(_provider_catalog_checked_at=float('inf')), now=10000) == 0
    assert history.history_entry_refresh_due_at(entry(_provider_catalog_checked_at=1, _next_airing_at=float('nan')), now=10000) == 3601


def test_overdue_unknown_then_upcoming_with_oldest_check_first():
    now = 1_700_000_000
    rows = [entry('future', _next_airing_at=now+10000), entry('unknown'),
            entry('overdue-newer', _next_airing_at=now-100, _provider_catalog_checked_at=200),
            entry('overdue-older', _next_airing_at=now-100, _provider_catalog_checked_at=100)]
    ordered = sorted(rows, key=lambda row: history.history_refresh_priority(row, now=now))
    assert [r['show']['_id'] for r in ordered] == ['overdue-older', 'overdue-newer', 'unknown', 'future']
    assert rows[0]['show']['_id'] == 'future'


def test_date_estimates_prioritize_but_do_not_delay_checks(monkeypatch):
    from media_cli.domain import release_prediction
    now = int(datetime(2026, 12, 11, 12).timestamp())
    monkeypatch.setattr(release_prediction, 'predict_next_release', lambda *a, **k:
                        SimpleNamespace(day=date(2026, 12, 10)))
    row = entry(_provider_catalog_checked_at=now-4000)
    assert history.history_refresh_priority(row, now=now)[0] == 0
    assert history.history_entry_refresh_is_stale(row, now=now, cooldown=3600)
    monkeypatch.setattr(release_prediction, 'predict_next_release', lambda *a, **k:
                        SimpleNamespace(day=date(2026, 12, 15)))
    assert history.history_refresh_priority(row, now=now)[0] == 2
    assert history.history_entry_refresh_is_stale(row, now=now, cooldown=3600)


def test_automatic_worker_sorts_copy_manual_keeps_requested_order(monkeypatch):
    from media_cli.app import history_refresh_work as work
    now = 1_700_000_000
    monkeypatch.setattr(work.time, 'time', lambda: now)
    rows = [entry('future', _next_airing_at=now+10000), entry('unknown'), entry('overdue', _next_airing_at=now-10)]
    calls = []
    kwargs = dict(enrich=lambda rows: None, refresh=lambda row: calls.append(row['show']['_id']),
                  needs_provider=lambda row: True)
    list(work.refresh_entries(rows, **kwargs))
    assert calls == ['overdue', 'unknown', 'future']
    calls.clear()
    list(work.refresh_entries(rows, automatic=False, **kwargs))
    assert calls == ['future', 'unknown', 'overdue']


def test_deferred_is_not_an_attempt_but_started_failure_is():
    from media_cli.app.history_refresh_work import _deferred
    waiting = _deferred(entry(), 'queued, not started')
    assert '_provider_catalog_attempted_at' not in waiting['show']
    failed = _deferred(entry(), 'request timed out', attempted=True)
    assert failed['show']['_provider_catalog_attempted_at'] > 0
    assert failed['show']['_provider_catalog_failed_at'] > 0
