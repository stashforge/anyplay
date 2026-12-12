import threading
from types import SimpleNamespace

import pytest

from media_cli.app import playback_player
from media_cli.context import MachineState
from media_cli.media.download_worker import DownloadItem, DownloadStatus, DownloadWorker


@pytest.mark.parametrize(
    "incognito,requested,expected",
    [
        (True, None, "off"),
        (True, True, "adaptive"),
        (True, False, "off"),
        (False, None, "adaptive"),
        (False, False, "off"),
    ],
)
def test_initial_mode_prefers_explicit_request_then_incognito_default(incognito, requested, expected):
    cfg = {"auto_download_next": "adaptive"}
    assert playback_player.initial_auto_download_mode(cfg, incognito=incognito, requested=requested) == expected
    assert cfg == {"auto_download_next": "adaptive"}


def test_off_mode_never_creates_a_worker_or_queued_item(monkeypatch):
    monkeypatch.setattr("media_cli.media.download_worker.get_global_worker", lambda *a: pytest.fail("Started worker"))
    monkeypatch.setattr(playback_player.app_core, "is_online", lambda: pytest.fail("Off mode reached network checks"))
    playback_player.trigger_background_auto_download(
        {"name": "Example"},
        0,
        ("1", "2"),
        "sub",
        {"auto_download_next": "adaptive"},
        MachineState(auto_download_next="off"),
        current_stream={"link": "https://example.test/video"},
    )


def test_switching_off_cancels_only_automatic_unfinished_downloads(monkeypatch):
    automatic = DownloadItem("auto", "Example", "2", "/tmp/auto.mkv", automatic=True, status=DownloadStatus.PAUSED)
    manual = DownloadItem("manual", "Example", "3", "/tmp/manual.mkv", status=DownloadStatus.PAUSED)
    completed = DownloadItem("done", "Example", "4", "/tmp/done.mkv", automatic=True, status=DownloadStatus.COMPLETED)
    cancelled = []
    worker = SimpleNamespace(
        get_items=lambda: [automatic, manual, completed],
        cancel_item=cancelled.append,
        discard_finished_item=lambda item_id: None,
    )
    monkeypatch.setattr("media_cli.media.download_worker.get_global_worker_if_started", lambda: worker)
    ms = MachineState(auto_download_next="adaptive")
    playback_player.set_auto_download_enabled(ms, False)
    assert ms.auto_download_next == "off"
    assert cancelled == ["auto"]
    playback_player.set_auto_download_enabled(ms, True)
    assert ms.auto_download_next == "adaptive"
    assert cancelled == ["auto"]


def test_disabling_with_no_worker_does_not_start_one(monkeypatch):
    monkeypatch.setattr("media_cli.media.download_worker.get_global_worker_if_started", lambda: None)
    monkeypatch.setattr("media_cli.media.download_worker.get_global_worker", lambda *a: pytest.fail("Started worker"))
    ms = MachineState()
    playback_player.set_auto_download_enabled(ms, False)
    assert ms.auto_download_next == "off"


def test_disabling_removes_waiting_auto_row_so_reenable_can_queue_again(monkeypatch):
    worker = object.__new__(DownloadWorker)
    worker.lock = threading.RLock()
    worker._wake_event = threading.Event()
    automatic = DownloadItem(
        "auto", "Example", "2", "/tmp/auto.mkv", automatic=True, ep_id="2", status=DownloadStatus.PAUSED
    )
    manual = DownloadItem("manual", "Example", "3", "/tmp/manual.mkv", status=DownloadStatus.PAUSED)
    worker.items = [automatic, manual]
    monkeypatch.setattr("media_cli.media.download_worker.get_global_worker_if_started", lambda: worker)
    ms = MachineState(auto_download_next="adaptive")
    ms._bg_download_tasks = {("Example", "2")}
    playback_player.set_auto_download_enabled(ms, False)
    assert automatic.status is DownloadStatus.CANCELLED
    assert worker.get_items() == [manual]
    assert ms._bg_download_tasks == set()
    playback_player.set_auto_download_enabled(ms, True)
    replacement = DownloadItem("auto", "Example", "2", "/tmp/auto.mkv", automatic=True)
    assert worker.add_item(replacement) is replacement


@pytest.mark.parametrize("mode", ["off", "adaptive"])
def test_android_completion_receives_session_mode_not_saved_config(monkeypatch, mode):
    from media_cli.context import CliFlags, UiState
    from media_cli.ui import player_screen

    core = playback_player.app_core
    data = {"episode": {"sourceUrls": []}}
    show = {"_id": "one", "_provider": "example", "name": "Example"}
    ms = MachineState(
        current_ep="1",
        auto_download_next=mode,
        selected_stream={"link": "file", "source_name": "Local File"},
        ep_cache_key=("one", "1", "sub", "example"),
        ep_cache_data=data,
    )
    monkeypatch.setattr(player_screen, "_player_ui_state", {})
    monkeypatch.setattr(player_screen, "reset_loading_cancel", lambda: None)
    monkeypatch.setattr(player_screen, "loading_cancel_requested", lambda: False)
    monkeypatch.setattr(core, "with_loading", lambda msg, fn: fn())
    monkeypatch.setattr(core, "prepare_show_display_state", lambda *a: None)
    monkeypatch.setattr(core, "ensure_episode_ids", lambda *a: ["1"])
    monkeypatch.setattr(core, "get_show_anilist_id", lambda *a: None)
    monkeypatch.setattr(core, "get_show_mal_id", lambda *a, **kw: None)
    monkeypatch.setattr(core, "get_custom_skips", lambda *a: {})
    monkeypatch.setattr(core, "enter_alt_screen", lambda: None)
    monkeypatch.setattr(core, "_ipc_player", None)
    monkeypatch.setattr(core, "_exit_player_screen", lambda *a, **kw: None)
    monkeypatch.setattr(core, "is_termux", lambda: True)
    monkeypatch.setattr(playback_player, "_select_android_player", lambda *a, **kw: "mpv")
    monkeypatch.setattr(playback_player, "trigger_background_auto_download", lambda *a: None)
    received = []
    monkeypatch.setattr(core, "play_android", lambda *a, **kw: received.append(kw["cfg"]) or False)
    cfg = {"auto_download_next": "adaptive"}
    args = SimpleNamespace(player=None, aniskip=False, download=False, print_url=False, sources=False, binge=False)
    assert (
        playback_player.handle_play_state(
            CliFlags(incognito_mode=True), UiState(ui_show_ctx=show), ms, cfg, args, "sub", "best", lambda *a: False
        )
        == "DETAILS"
    )
    assert received[0]["auto_download_next"] == mode
    assert cfg == {"auto_download_next": "adaptive"}


def test_continuous_playback_gate_waits_two_minutes_and_resets_seeks():
    gate = playback_player.ContinuousPlaybackGate()
    props = {'playback-time': 0, '_seek_serial': 0}
    assert not gate.update(props, 0)
    for second in range(1, 120):
        props['playback-time'] = second
        assert not gate.update(props, second)
    props['playback-time'] = 120
    assert gate.update(props, 120)
    props.update({'_seek_serial': 1, 'playback-time': 125})
    assert not gate.update(props, 121)
    assert gate.seconds == 0


def test_continuous_playback_excludes_pauses_buffering_and_auto_skip():
    gate = playback_player.ContinuousPlaybackGate()
    assert not gate.update({'playback-time': 10}, 0)
    gate.update({'playback-time': 11}, 1)
    gate.update({'playback-time': 11, 'pause': True}, 2)
    gate.update({'playback-time': 11, 'paused-for-cache': True}, 3)
    assert gate.seconds == 1
    gate.update({'playback-time': 100, '_auto_skip_serial': 1}, 4)
    assert gate.seconds == 1
    gate.update({'playback-time': 101, '_auto_skip_serial': 1}, 5)
    assert gate.seconds == 2
    gate.update({'playback-time': 500, '_auto_skip_serial': 1}, 6)
    assert gate.seconds == 0


def test_download_header_indicator_reads_existing_worker(monkeypatch):
    from media_cli.ui.player_screen import _download_indicator
    monkeypatch.setattr('media_cli.media.download_worker.get_global_worker_if_started', lambda: None)
    assert _download_indicator() == ''
    item = DownloadItem('auto', 'Demo', 'Episode 2', '/tmp/demo.mkv', status=DownloadStatus.DOWNLOADING, progress=35)
    monkeypatch.setattr('media_cli.media.download_worker.get_global_worker_if_started',
                        lambda: SimpleNamespace(get_items=lambda: [item]))
    assert _download_indicator() == '↓ 1'
    item.status = DownloadStatus.COMPLETED
    assert _download_indicator() == ''


@pytest.mark.parametrize('local,expected_start', [(False, 125), (True, 120)])
@pytest.mark.parametrize('outcome', [DownloadStatus.COMPLETED, DownloadStatus.FAILED])
def test_desktop_auto_download_defers_queue_and_osd_until_watch_and_cache(monkeypatch, tmp_path, local, expected_start, outcome):
    core = playback_player.app_core
    clock, jobs, queued, messages, created = [0], [], [], [], []
    props = {'playback-time': 0, 'demuxer-cache-duration': 45}
    player = SimpleNamespace(_load_serial=1, props=props, process=SimpleNamespace(poll=lambda: None),
                             send_cmd=lambda *args: messages.append(args))
    worker = SimpleNamespace(lock=threading.RLock())
    def add(item):
        queued.append((clock[0], item))
        item.status = outcome
    worker.add_item = add
    monkeypatch.setattr(core, '_ipc_player', None)
    monkeypatch.setattr(core, 'is_online', lambda: True)
    monkeypatch.setattr(core, 'is_termux', lambda: False)
    monkeypatch.setattr(core, 'find_offline_file_for_episode', lambda *a: None)
    monkeypatch.setattr('media_cli.media.download_worker.get_global_worker',
                        lambda *a: created.append(clock[0]) or worker)
    class Thread:
        def __init__(self, target, **kwargs):
            jobs.append(target)
        def start(self):
            pass
    monkeypatch.setattr(threading, 'Thread', Thread)
    monkeypatch.setattr(playback_player.time, 'monotonic', lambda: clock[0])
    def sleep(seconds):
        clock[0] += 1
        assert clock[0] <= 126, 'Download gate never completed'
        props['playback-time'] = clock[0]
        props['demuxer-cache-duration'] = 100 if clock[0] >= 125 else 45
    monkeypatch.setattr(playback_player.time, 'sleep', sleep)
    ms = MachineState(current_ep='1', show_title='Demo', auto_download_next='adaptive')
    playback_player.trigger_background_auto_download(
        {'_id': 'demo', '_provider': 'anipm', 'name': 'Demo'}, 0, ['1', '2'], 'sub',
        {'download_dir': str(tmp_path)}, ms, current_stream={'is_local': local})
    assert not queued and not created and not messages
    monkeypatch.setattr(core, '_ipc_player', player)
    jobs[0]()
    assert created == [expected_start]
    assert queued[0][0] == expected_start
    message = 'Downloaded EP 2' if outcome == DownloadStatus.COMPLETED else 'Download failed: EP 2'
    assert messages == [('show-text', message, 4000)]


def test_shared_header_count_precedes_provider_and_excludes_paused(monkeypatch):
    from media_cli.ui.screen_chrome import screen_header
    items = [DownloadItem(str(index), 'Demo', 'Episode 2', f'/tmp/{index}.mkv', status=status)
             for index, status in enumerate([DownloadStatus.DOWNLOADING, DownloadStatus.RESOLVING, DownloadStatus.PAUSED])]
    monkeypatch.setattr('media_cli.media.download_worker.get_global_worker_if_started',
                        lambda: SimpleNamespace(get_items=lambda: items))
    heading, _ = screen_header('History · Details', width=100, badge='AniPM')
    assert heading.text.endswith('↓ 2 · AniPM')
    assert len(heading.text) == 100
    heading, _ = screen_header('Download Manager', width=100)
    assert heading.text.endswith('↓ 2')
