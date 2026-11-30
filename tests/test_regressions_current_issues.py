import argparse
import json

from media_cli.context import CliFlags, MachineState, UiState
from media_cli.ui.loading_messages import episode_indexing


def test_history_sanitizer_strips_runtime_episode_catalog_maps():
    from media_cli.core.storage import sanitize_show_for_history

    show = {
        "_id": "show-1",
        "_provider": "lucifer",
        "name": "Demo",
        "_episode_ids": ["https://provider/ep-1"],
        "_episode_ids_ttype": "sub",
        "_episode_ids_by_ttype": {"sub": ["https://provider/ep-1"]},
        "_episode_labels": {"https://provider/ep-1": "1 [101] [4K]"},
        "_episodes_map": {
            "https://provider/ep-1": {
                "id": "https://provider/ep-1",
                "label": "1 [101] [4K]",
            }
        },
        "_episodes_map_by_ttype": {
            "sub": {
                "https://provider/ep-1": {
                    "id": "https://provider/ep-1",
                    "label": "1 [101] [4K]",
                }
            }
        },
        "_episodes_by_number": {"1": "https://provider/ep-1", "101": "https://provider/ep-1"},
        "_episodes_by_number_by_ttype": {
            "sub": {"1": "https://provider/ep-1", "101": "https://provider/ep-1"}
        },
        "availableEpisodes": {"sub": 1},
    }

    stored = sanitize_show_for_history(show)

    assert stored["_provider"] == "lucifer"
    assert stored["availableEpisodes"] == {"sub": 1}
    for key in (
        "_episode_ids",
        "_episode_ids_ttype",
        "_episode_ids_by_ttype",
        "_episode_labels",
        "_episodes_map",
        "_episodes_map_by_ttype",
        "_episodes_by_number",
        "_episodes_by_number_by_ttype",
    ):
        assert key not in stored


def test_available_metadata_uses_latest_provider_episode_label():
    from media_cli.domain.metadata import format_available_episodes

    show = {
        "status": "RELEASING",
        "_episode_ids": [
            "https://lucifer/show-season-5-episode-18-194/",
            "https://lucifer/show-season-5-episode-19-195/",
        ],
        "_episode_labels": {
            "https://lucifer/show-season-5-episode-18-194/": "18 [194] [4K]",
            "https://lucifer/show-season-5-episode-19-195/": "19 [195] [4K]",
        },
        "availableEpisodes": {"sub": 2},
    }

    assert format_available_episodes(show, "sub") == "Avail 19 [195]"


def test_history_catalog_uses_full_download_catalog_when_provider_page_is_partial(monkeypatch, tmp_path):
    from media_cli.services import catalog
    from media_cli.state import paths

    db_file = tmp_path / "downloads_db.json"
    full_ids = [f"https://animexin.dev/show-episode-{idx}/" for idx in range(1, 4)]
    labels = {eid: str(idx) for idx, eid in enumerate(full_ids, start=1)}
    db_file.write_text(json.dumps({
        "shows": {
            "Demo": {
                "metadata": {
                    "_id": "https://animexin.dev/show/",
                    "_provider": "animexin",
                    "name": "Demo",
                    "_episode_ids": full_ids,
                    "_episode_ids_ttype": "sub",
                    "_episode_labels": labels,
                    "availableEpisodes": {"sub": 3},
                },
                "episodes": [full_ids[-1]],
            }
        }
    }))
    monkeypatch.setattr(paths, "DOWNLOADS_DB_PATH", str(db_file))

    class PartialProvider:
        def episode_catalog(self, show_id, ttype="sub"):
            return {
                "state": "loaded",
                "ids": [full_ids[-1]],
                "labels": {full_ids[-1]: "3"},
            }

    show = {
        "_id": "https://animexin.dev/show/",
        "_provider": "animexin",
        "name": "Demo",
        "availableEpisodes": {"sub": 3},
    }

    monkeypatch.setattr(catalog, "_provider_for_title", lambda show_arg: PartialProvider())

    assert catalog.ensure_episode_ids(show, "sub") == full_ids
    assert show["_episode_ids"] == full_ids
    assert show["_episode_ids_ttype"] == "sub"
    assert show["_episode_labels"][full_ids[0]] == "1"
    assert "_folder_name" not in show


def test_context_footer_keeps_mode_before_provider():
    from media_cli.app.footer import context_footer
    from media_cli.context import MachineState, UiState

    ui = UiState(search_prev_state="HISTORY")
    ms = MachineState()
    show = {"_provider": "lucifer", "_provider_name": "Lucifer"}

    assert context_footer(show, ui, ms, "Enter=select") == "History • Lucifer • Enter=select"


def test_background_auto_download_uses_provider_key(monkeypatch, tmp_path):
    from media_cli.app import playback_player

    show = {
        "_id": "provider-title-456",
        "_provider": "anikoto",
        "_provider_id": "provider-title-456",
        "name": "Demo Show",
        "_episode_labels": {"1": "Episode 1", "2": "Episode 2"},
    }
    ms = MachineState(show_title="Demo Show", auto_download_next=True)
    cfg = {
        "auto_download_next": True,
        "download_dir": str(tmp_path),
        "quality": "best",
    }
    captured = {}

    class FakeWorker:
        def __init__(self):
            self.items = []

        def add_item(self, item):
            self.items.append(item)
            item.resolve_fn(item)
            return item

    def fake_fetch(show_id, ep, ttype, quality="best", provider_id=None, ep_data=None, **kwargs):
        captured["show_id"] = show_id
        captured["provider_id"] = provider_id
        return ({"link": "https://example.test/video.m3u8", "type": "hls", "requires_proxy": True}, "Mirror", {}, [])

    def start_proxy(url, **kwargs):
        captured["proxy_type"] = kwargs.get("stream_type")
        return "http://127.0.0.1/video.m3u8", object()

    monkeypatch.setattr("media_cli.media.local_proxy.start_local_proxy", start_proxy)
    fake_worker = FakeWorker()
    monkeypatch.setattr(playback_player.app_core, "is_online", lambda: True)
    monkeypatch.setattr(playback_player.app_core, "is_termux", lambda: False)
    monkeypatch.setattr(playback_player.app_core, "find_offline_file_for_episode", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "fetch_episode_stream", fake_fetch)
    monkeypatch.setattr(playback_player.app_core.storage, "get_default_download_dir", lambda: str(tmp_path))
    monkeypatch.setattr(playback_player.app_core, "set_action_feedback", lambda *a, **k: None)
    monkeypatch.setattr("media_cli.media.download_worker.get_global_worker", lambda *a, **k: fake_worker)

    playback_player.trigger_background_auto_download(show, 0, ["1", "2"], "sub", cfg, ms, current_stream={"is_local": True})

    assert captured["show_id"] == "provider-title-456"
    assert captured["provider_id"] == "anikoto"
    assert captured["proxy_type"] == "hls"
    assert fake_worker.items[0].automatic is True


def test_background_auto_download_prefers_provider_title_id(monkeypatch, tmp_path):
    from media_cli.app import playback_player

    show = {
        "_id": "anilist-123",
        "_provider": "anikoto",
        "_provider_id": "provider-title-456",
        "name": "Demo Show",
        "_episode_labels": {"1": "Episode 1", "2": "Episode 2"},
    }
    ms = MachineState(show_title="Demo Show", auto_download_next=True)
    cfg = {
        "auto_download_next": True,
        "download_dir": str(tmp_path),
        "quality": "best",
    }
    captured = {}

    class FakeWorker:
        def __init__(self):
            self.items = []

        def add_item(self, item):
            self.items.append(item)
            item.resolve_fn(item)
            return item

    def fake_fetch(show_id, ep, ttype, quality="best", provider_id=None, ep_data=None, **kwargs):
        captured["show_id"] = show_id
        captured["provider_id"] = provider_id
        return ({"link": "https://example.test/video.m3u8"}, "Mirror", {}, [])

    fake_worker = FakeWorker()
    monkeypatch.setattr(playback_player.app_core, "is_online", lambda: True)
    monkeypatch.setattr(playback_player.app_core, "is_termux", lambda: False)
    monkeypatch.setattr(playback_player.app_core, "find_offline_file_for_episode", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "fetch_episode_stream", fake_fetch)
    monkeypatch.setattr(playback_player.app_core.storage, "get_default_download_dir", lambda: str(tmp_path))
    monkeypatch.setattr(playback_player.app_core, "set_action_feedback", lambda *a, **k: None)
    monkeypatch.setattr("media_cli.media.download_worker.get_global_worker", lambda *a, **k: fake_worker)

    playback_player.trigger_background_auto_download(show, 0, ["1", "2"], "sub", cfg, ms, current_stream={"is_local": True})

    assert captured["show_id"] == "provider-title-456"
    assert captured["provider_id"] == "anikoto"


def test_auto_download_mode_normalizes_legacy_values():
    from media_cli.app.playback_player import auto_download_mode

    assert auto_download_mode({"auto_download_next": True}, None) == "adaptive"
    assert auto_download_mode({"auto_download_next": False}, None) == "off"
    assert auto_download_mode({"auto_download_next": "adaptive"}, None) == "adaptive"
    assert auto_download_mode({"auto_download_next": "off"}, None) == "off"


def test_adaptive_auto_download_waits_for_safe_cache_before_starting():
    from media_cli.app.playback_player import AdaptiveAutoDownloadController

    actions = []
    controller = AdaptiveAutoDownloadController(
        start=lambda: actions.append("start"),
        pause=lambda: actions.append("pause"),
        resume=lambda: actions.append("resume"),
        log=lambda msg: actions.append(msg),
    )

    controller.update({"demuxer-cache-duration": 45, "duration": 1400, "playback-time": 100})
    assert actions == []

    controller.update({"demuxer-cache-duration": 91, "duration": 1400, "playback-time": 100})
    assert actions[0] == "start"
    assert any("resumed, cache 91s" in str(action) for action in actions)


def test_adaptive_auto_download_pauses_and_resumes_with_hysteresis(monkeypatch):
    from media_cli.app import playback_player

    now = [100.0]
    monkeypatch.setattr(playback_player.time, "monotonic", lambda: now[0])
    actions = []
    controller = playback_player.AdaptiveAutoDownloadController(
        start=lambda: actions.append("start"),
        pause=lambda: actions.append("pause"),
        resume=lambda: actions.append("resume"),
        log=lambda msg: actions.append(msg),
    )

    controller.update({"demuxer-cache-duration": 95, "duration": 1400, "playback-time": 100})
    now[0] += 10
    controller.update({"demuxer-cache-duration": 27, "duration": 1400, "playback-time": 100})
    now[0] += 10
    controller.update({"demuxer-cache-duration": 80, "duration": 1400, "playback-time": 100})
    now[0] += 10
    controller.update({"demuxer-cache-duration": 92, "duration": 1400, "playback-time": 100})

    assert actions.count("start") == 1
    assert actions.count("pause") == 1
    assert actions.count("resume") == 1
    assert any("paused, cache 27s" in str(action) for action in actions)
    assert any("resumed, cache 92s" in str(action) for action in actions)


def test_adaptive_auto_download_missing_cache_does_not_pause(monkeypatch):
    from media_cli.app import playback_player

    now = [100.0]
    monkeypatch.setattr(playback_player.time, "monotonic", lambda: now[0])
    actions = []
    controller = playback_player.AdaptiveAutoDownloadController(
        start=lambda: actions.append("start"),
        pause=lambda: actions.append("pause"),
        resume=lambda: actions.append("resume"),
        log=lambda msg: actions.append(msg),
    )

    controller.update({"demuxer-cache-duration": 95, "duration": 1400, "playback-time": 100})
    now[0] += 10
    controller.update({"duration": 1400, "playback-time": 100})

    assert actions == ["start", "Auto-download resumed, cache 95s"]


def test_should_start_adaptive_auto_download_mobile_only_for_local_playback(monkeypatch):
    from media_cli.app import playback_player

    monkeypatch.setattr(playback_player.app_core, "is_termux", lambda: True)

    assert playback_player.should_start_adaptive_auto_download({"is_local": True}, "adaptive") is True
    assert playback_player.should_start_adaptive_auto_download({"link": "https://example.test/ep.m3u8"}, "adaptive") is False
    assert playback_player.should_start_adaptive_auto_download({"is_local": True}, "off") is False


def test_auto_delete_prunes_downloaded_watched_episode_after_normal_playback(monkeypatch):
    import argparse

    from media_cli.app import playback_player

    flags = CliFlags()
    ui = UiState()
    show = {
        "_id": "demo-show",
        "_provider": "anikoto",
        "name": "Demo Show",
        "_folder_name": "Demo Show",
        "_episode_ids": ["1", "2", "3"],
        "_episode_labels": {"1": "1", "2": "2", "3": "3"},
        "availableEpisodes": {"sub": 3},
        "_downloaded_episodes": ["1", "2", "3"],
        "watched_episodes": ["1"],
    }
    ui.ui_show_ctx = show
    ms = MachineState(show_title="Demo Show", auto_delete_watched=True, auto_delete_buffer=1)
    ms.show_id = "demo-show"
    ms.current_ep = "2"
    ms.current_ep_index = 1
    ms.total_eps = 3
    ms.selected_stream = {"link": "https://example.test/ep2.m3u8", "source_name": "Provider"}
    ms._download_files = {
        "1": "/tmp/demo/ep1.mp4",
        "2": "/tmp/demo/ep2.mp4",
        "3": "/tmp/demo/ep3.mp4",
    }
    args = argparse.Namespace(
        download=False,
        print_url=False,
        sources=False,
        binge=False,
        aniskip=False,
        auto_skip=False,
        quality=None,
        extra_args=[],
    )
    cfg = {"auto_delete_watched": True, "auto_delete_buffer": 1, "auto_download_next": False}
    deleted = []

    monkeypatch.setattr(playback_player.app_core, "prepare_show_display_state", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "ensure_episode_ids", lambda *a, **k: ["1", "2", "3"])
    monkeypatch.setattr(playback_player.app_core, "get_show_anilist_id", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "enter_alt_screen", lambda: None)
    monkeypatch.setattr(playback_player.app_core, "_exit_player_screen", lambda: None)
    monkeypatch.setattr(playback_player.app_core, "is_termux", lambda: False)
    monkeypatch.setattr(playback_player.app_core, "play_desktop", lambda *a, **k: ("EOF", 100.0, 1400.0, 1400.0, 1400.0))
    monkeypatch.setattr(playback_player.app_core, "save_history", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "touch_history", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "save_resume_time", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "clear_pending_completion", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "set_action_feedback", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "delete_offline_episode", lambda folder, ep, cfg=None, **kwargs: deleted.append(str(ep)) or True)

    next_state = playback_player.handle_play_state(
        flags,
        ui,
        ms,
        cfg,
        args,
        "sub",
        "best",
        lambda *a, **k: False,
    )

    assert next_state == "DETAILS"
    assert "1" in deleted
    assert "2" not in deleted
    assert "1" not in ms._download_files


def test_mpv_next_prefetch_prefers_downloaded_episode_outside_downloads_mode(monkeypatch, tmp_path):
    from media_cli.app import playback_player

    flags = CliFlags()
    ui = UiState()
    show = {
        "_id": "provider-show",
        "_provider": "anikoto",
        "name": "Provider Show",
        "_episode_ids": ["1", "2"],
        "_episode_labels": {"1": "1", "2": "2"},
        "availableEpisodes": {"sub": 2},
    }
    ui.ui_show_ctx = show
    ms = MachineState(show_title="Provider Show")
    ms.show_id = "provider-show"
    ms.current_ep = "1"
    ms.current_ep_index = 0
    ms.total_eps = 2
    ms.selected_stream = {"link": "https://example.test/ep1.m3u8", "source_name": "Provider"}

    local_ep2 = tmp_path / "Provider Show - Episode 2.mp4"
    local_ep2.write_bytes(b"\0" * 2048)
    captured = {}

    def fake_play_desktop(title, episode, stream, fetch_cb, *args, **kwargs):
        captured["prefetched"] = fetch_cb("2")
        return ("QUIT", 0.0, 0.0, 0.0, 0.0)

    def fake_find_offline(show_title, episode, cfg=None):
        if show_title == "Provider Show" and str(episode) in {"2", "Episode 2"}:
            return str(local_ep2)
        return None

    monkeypatch.setattr(playback_player.app_core, "prepare_show_display_state", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "ensure_episode_ids", lambda *a, **k: ["1", "2"])
    monkeypatch.setattr(playback_player.app_core, "get_show_anilist_id", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "enter_alt_screen", lambda: None)
    monkeypatch.setattr(playback_player.app_core, "_exit_player_screen", lambda: None)
    monkeypatch.setattr(playback_player.app_core, "is_termux", lambda: False)
    monkeypatch.setattr(playback_player.app_core, "play_desktop", fake_play_desktop)
    monkeypatch.setattr(playback_player.app_core, "find_offline_file_for_episode", fake_find_offline)
    monkeypatch.setattr(
        playback_player.app_core,
        "fetch_episode_stream",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("downloaded next episode should be used before online fetch")
        ),
    )
    monkeypatch.setattr(playback_player.app_core, "touch_history", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "save_resume_time", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "set_action_feedback", lambda *a, **k: None)

    args = argparse.Namespace(
        download=False,
        print_url=False,
        sources=False,
        binge=False,
        aniskip=False,
        auto_skip=False,
        quality=None,
        extra_args=[],
    )

    state = playback_player.handle_play_state(
        flags,
        ui,
        ms,
        {"download_dir": str(tmp_path)},
        args,
        "sub",
        "best",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    assert captured["prefetched"][0]["link"] == str(local_ep2)
    assert captured["prefetched"][0]["is_local"] is True
    assert captured["prefetched"][1] == "Local File"


def test_mpv_next_prefetch_falls_back_online_when_download_is_invalid(monkeypatch, tmp_path):
    from media_cli.app import playback_player

    flags = CliFlags()
    ui = UiState()
    show = {
        "_id": "provider-show",
        "_provider": "anikoto",
        "name": "Provider Show",
        "_episode_ids": ["1", "2"],
        "_episode_labels": {"1": "1", "2": "2"},
        "availableEpisodes": {"sub": 2},
    }
    ui.ui_show_ctx = show
    ms = MachineState(show_title="Provider Show")
    ms.show_id = "provider-show"
    ms.current_ep = "1"
    ms.current_ep_index = 0
    ms.total_eps = 2
    ms.selected_stream = {"link": "https://example.test/ep1.m3u8", "source_name": "Provider"}
    bad_local_ep2 = tmp_path / "Provider Show - Episode 2.mp4"
    bad_local_ep2.write_text("#EXTM3U\nnot a real downloaded video\n", encoding="utf-8")
    ms._download_files = {"2": str(bad_local_ep2)}
    captured = {}

    def fake_play_desktop(title, episode, stream, fetch_cb, *args, **kwargs):
        captured["prefetched"] = fetch_cb("2")
        return ("QUIT", 0.0, 0.0, 0.0, 0.0)

    def fake_fetch(*args, **kwargs):
        captured["online_fetch_called"] = True
        return (
            {"link": "https://example.test/ep2.m3u8", "source_name": "Provider"},
            "Provider",
            {"episode": {"sourceUrls": []}},
            [],
        )

    monkeypatch.setattr(playback_player.app_core, "prepare_show_display_state", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "ensure_episode_ids", lambda *a, **k: ["1", "2"])
    monkeypatch.setattr(playback_player.app_core, "get_show_anilist_id", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "enter_alt_screen", lambda: None)
    monkeypatch.setattr(playback_player.app_core, "_exit_player_screen", lambda: None)
    monkeypatch.setattr(playback_player.app_core, "is_termux", lambda: False)
    monkeypatch.setattr(playback_player.app_core, "play_desktop", fake_play_desktop)
    monkeypatch.setattr(playback_player.app_core, "find_offline_file_for_episode", lambda *a, **k: str(bad_local_ep2))
    monkeypatch.setattr(playback_player.app_core, "fetch_episode_stream", fake_fetch)
    monkeypatch.setattr(playback_player.app_core, "touch_history", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "save_resume_time", lambda *a, **k: None)
    monkeypatch.setattr(playback_player.app_core, "set_action_feedback", lambda *a, **k: None)

    args = argparse.Namespace(
        download=False,
        print_url=False,
        sources=False,
        binge=False,
        aniskip=False,
        auto_skip=False,
        quality=None,
        extra_args=[],
    )

    state = playback_player.handle_play_state(
        flags,
        ui,
        ms,
        {"download_dir": str(tmp_path)},
        args,
        "sub",
        "best",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    assert captured["online_fetch_called"] is True
    assert captured["prefetched"][0]["link"] == "https://example.test/ep2.m3u8"


def test_provider_details_menu_keeps_playback_settings_last(monkeypatch):
    from media_cli.app import playback_menu
    from media_cli.app.details_menu_controller import DetailsMenuResult

    flags = CliFlags()
    ui = UiState()
    ui.action_prev_state = "DETAILS"
    show = {
        "_id": "provider-show",
        "_provider": "anikoto",
        "name": "Provider Show",
        "_episode_ids": ["1", "2"],
        "_episode_labels": {"1": "1", "2": "2"},
        "availableEpisodes": {"sub": 2},
    }
    ui.ui_show_ctx = show
    ms = MachineState(show_title="Provider Show")
    ms.current_ep = "1"
    ms.current_ep_index = 0
    ms.total_eps = 2
    captured_view = None

    def fake_menu(flags, ui, *, read_view, switch_translation, information, **_presentation_kwargs):
        nonlocal captured_view
        captured_view = read_view()
        return DetailsMenuResult("back")

    monkeypatch.setattr(playback_menu, "run_details_menu", fake_menu)
    monkeypatch.setattr(playback_menu.app_core, "ensure_episode_ids", lambda *a, **k: ["1", "2"])
    monkeypatch.setattr(playback_menu.app_core, "get_show_anilist_id", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "get_resume_time", lambda *a, **k: 0)
    monkeypatch.setattr(playback_menu.app_core, "get_local_progress", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "build_info_panel", lambda *a, **k: None)

    state = playback_menu.handle_action_menu_state(
        flags,
        ui,
        ms,
        {},
        argparse.Namespace(),
        "sub",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    labels = [item.label for item in captured_view.items]
    assert labels.index("Download") < labels.index("Playback")
    assert "Download" in labels
    assert not any("Auto-Download" in label for label in labels)
    assert not any("Auto-Delete" in label for label in labels)


def test_playback_settings_keeps_header_and_stays_open_after_toggle(monkeypatch):
    from media_cli.app import playback_menu
    from media_cli.app.details_menu_controller import DetailsMenuResult

    flags = CliFlags()
    ui = UiState()
    show = {
        "_id": "download-show",
        "name": "Download Show",
        "_episode_ids": ["1", "2"],
        "_episode_ids_ttype": "sub",
        "_episode_labels": {"1": "Episode 1", "2": "Episode 2"},
        "availableEpisodes": {"sub": 2},
    }
    ui.ui_show_ctx = show
    ui.action_prev_state = "DETAILS"
    ms = MachineState(show_title="Download Show")
    ms._is_downloads = True
    ms.current_ep = "1"
    ms.current_ep_index = 0
    ms.total_eps = 2
    ms.auto_download_next = False
    ms.auto_delete_watched = False

    playback_calls = []
    playback_headers = []
    playback_initial_selected = []

    def choose_playback_settings(flags, ui, *, read_view, switch_translation, information, **hooks):
        view = read_view()
        if any(item.label == "Playback" for item in view.items):
            return DetailsMenuResult("selected", "PLAYBACK_SETTINGS")
        playback_calls.append([item.label_text for item in view.items])
        playback_headers.append(information)
        row = next(item for item in view.items if item.id == "action:TOGGLE_AUTO_DOWNLOAD")
        hooks["activate"](row.reference, None)
        updated = read_view()
        playback_calls.append([item.label_text for item in updated.items])
        assert any(item.id == row.id for item in updated.items)
        return DetailsMenuResult("back")

    def fake_pick(flags, ui, title, opts, **kwargs):
        if title == "Playback":
            playback_calls.append(list(opts))
            playback_headers.append(kwargs.get("header_fn"))
            playback_initial_selected.append(kwargs.get("initial_selected"))
            if len(playback_calls) == 1:
                return next(i for i, opt in enumerate(opts) if "Auto-Download" in opt)
            return -2
        return -2

    monkeypatch.setattr(playback_menu, "run_details_menu", choose_playback_settings)
    monkeypatch.setattr(playback_menu, "tui_pick", fake_pick)
    monkeypatch.setattr(playback_menu.app_core, "ensure_episode_ids", lambda *a, **k: ["1", "2"])
    monkeypatch.setattr(playback_menu.app_core, "get_show_anilist_id", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "get_resume_time", lambda *a, **k: 0)
    monkeypatch.setattr(playback_menu.app_core, "get_local_progress", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "build_info_panel", lambda *a, **k: None)

    state = playback_menu.handle_action_menu_state(
        flags,
        ui,
        ms,
        {},
        argparse.Namespace(),
        "sub",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    assert ms.auto_download_next == "adaptive"
    assert len(playback_calls) == 2
    assert callable(playback_headers[0])
    assert any("Auto-Download Next: Off" in opt for opt in playback_calls[0])
    assert any("Auto-Download Next: Adaptive" in opt for opt in playback_calls[1])



def test_playback_settings_preserves_selected_row_after_toggle(monkeypatch):
    from media_cli.app import playback_menu
    from media_cli.app.details_menu_controller import DetailsMenuResult

    flags = CliFlags()
    ui = UiState()
    show = {
        "_id": "download-show",
        "name": "Download Show",
        "_episode_ids": ["1", "2"],
        "_episode_ids_ttype": "sub",
        "_episode_labels": {"1": "Episode 1", "2": "Episode 2"},
        "availableEpisodes": {"sub": 2},
    }
    ui.ui_show_ctx = show
    ms = MachineState(show_title="Download Show")
    ms._is_downloads = True
    ms.current_ep = "1"
    ms.current_ep_index = 0
    ms.total_eps = 2

    playback_initial_selected = []

    def choose_playback_settings(flags, ui, *, read_view, switch_translation, information, **hooks):
        view = read_view()
        if any(item.label == "Playback" for item in view.items):
            return DetailsMenuResult("selected", "PLAYBACK_SETTINGS")
        row = next(item for item in view.items if item.reference == "CYCLE_AUTO_DELETE_BUFFER")
        before = [item.id for item in view.items]
        hooks["activate"](row.reference, None)
        assert [item.id for item in read_view().items] == before
        playback_initial_selected.append(row.id)
        return DetailsMenuResult("back")

    def fake_pick(flags, ui, title, opts, **kwargs):
        if title == "Playback":
            playback_initial_selected.append(kwargs.get("initial_selected"))
            if len(playback_initial_selected) == 1:
                return next(i for i, opt in enumerate(opts) if "Auto-Delete Buffer" in opt)
            return -2
        return -2

    monkeypatch.setattr(playback_menu, "run_details_menu", choose_playback_settings)
    monkeypatch.setattr(playback_menu, "tui_pick", fake_pick)
    monkeypatch.setattr(playback_menu.app_core, "ensure_episode_ids", lambda *a, **k: ["1", "2"])
    monkeypatch.setattr(playback_menu.app_core, "get_show_anilist_id", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "get_resume_time", lambda *a, **k: 0)
    monkeypatch.setattr(playback_menu.app_core, "get_local_progress", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "build_info_panel", lambda *a, **k: None)

    state = playback_menu.handle_action_menu_state(
        flags,
        ui,
        ms,
        {},
        argparse.Namespace(),
        "sub",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    assert len(playback_initial_selected) == 1


def test_skip_settings_status_rows_are_actionable(monkeypatch):
    from media_cli.app import playback_menu
    from media_cli.app.details_menu_controller import DetailsMenuController, DetailsMenuResult
    from media_cli.ui.view_picker import run_view_session

    flags = CliFlags()
    ui = UiState()
    show = {
        "_id": "show-1",
        "name": "Demo",
        "_episode_ids": ["1", "2"],
        "_episode_ids_ttype": "sub",
        "_episode_labels": {"1": "Episode 1", "2": "Episode 2"},
        "availableEpisodes": {"sub": 2},
    }
    ui.ui_show_ctx = show
    ms = MachineState(show_title="Demo")
    ms.current_ep = "1"
    ms.current_ep_index = 0
    ms.total_eps = 2
    from media_cli.media.custom_skips import stable_title_keys
    title_key = stable_title_keys(show, "show-1")[0]
    ms.custom_skip_sessions = {
        title_key: [
            {
                "providers": ["all"],
                "exclude_providers": [],
                "intervals": [{"type": "op", "label": "Opening", "start": 0.0, "end": 90.0}],
            }
        ]
    }
    args = argparse.Namespace(aniskip=True, auto_skip=True)
    playback_calls = []
    skip_done = False

    def choose_playback_settings(flags, ui, *, read_view, switch_translation, information, activate=None, ready=None, can_activate=None, **_presentation_kwargs):
        view = read_view()
        if activate is not None:
            controller = DetailsMenuController(
                ui=ui, read_view=read_view, switch_translation=switch_translation,
                information=information, activate=activate, ready=ready, can_activate=can_activate,
            )
            return run_view_session(flags, ui, controller.session, picker=fake_pick, updates_fn=controller.updates)
        action_id = next(item.reference for item in view.items if item.label == "Playback")
        return DetailsMenuResult("selected", action_id)

    def fake_pick(flags, ui, title, opts, **kwargs):
        nonlocal skip_done
        if title == "Playback":
            if skip_done:
                return -2
            return opts.index("Skip Settings")
        if title == "Skip Settings":
            playback_calls.append(list(opts))
            if len(playback_calls) == 1:
                return next(i for i, opt in enumerate(opts) if opt.startswith("AniSkip:"))
            if len(playback_calls) == 2:
                return next(i for i, opt in enumerate(opts) if opt.startswith("Auto-Skip:"))
            if len(playback_calls) == 3:
                return next(i for i, opt in enumerate(opts) if opt.startswith("Custom Skips:"))
            skip_done = True
            return -2
        return -2

    monkeypatch.setattr(playback_menu, "run_details_menu", choose_playback_settings)
    monkeypatch.setattr(playback_menu, "tui_pick", fake_pick)
    monkeypatch.setattr(playback_menu.app_core, "ensure_episode_ids", lambda *a, **k: ["1", "2"])
    monkeypatch.setattr(playback_menu.app_core, "get_show_anilist_id", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "get_resume_time", lambda *a, **k: 0)
    monkeypatch.setattr(playback_menu.app_core, "get_local_progress", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "build_info_panel", lambda *a, **k: None)
    monkeypatch.setattr(playback_menu.app_core, "get_custom_skips", lambda *a, **k: [])

    state = playback_menu.handle_action_menu_state(
        flags,
        ui,
        ms,
        {},
        args,
        "sub",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    assert args.aniskip is False
    assert args.auto_skip is False
    assert title_key in ms.custom_skip_disabled_titles
    assert any("AniSkip: OFF" in opt for opt in playback_calls[-1])
    assert any("Auto-Skip: OFF" in opt for opt in playback_calls[-1])
    assert any("Custom Skips: OFF" in opt for opt in playback_calls[-1])


def test_episode_menu_uses_loading_catalog_entrypoint(monkeypatch):
    from media_cli.app import playback_episodes

    flags = CliFlags()
    ui = UiState()
    show = {
        "_id": "show-1",
        "_provider": "animexin",
        "name": "Demo",
        "availableEpisodes": {"sub": 2},
    }
    ui.ui_show_ctx = show
    ui.ep_prev_state = "DETAILS"
    ms = MachineState(show_title="Demo")
    ms.current_ep = "1"
    ms.current_ep_index = 0
    ms.total_eps = 2
    called = {}

    def fake_load_episode_ids(show_arg, ttype_arg):
        called["show"] = show_arg
        called["ttype"] = ttype_arg
        show_arg["_episode_ids_ttype"] = ttype_arg
        show_arg["_episode_ids"] = ["1", "2"]
        show_arg["_episode_labels"] = {"1": "1", "2": "2"}
        return ["1", "2"]

    def fail_direct_ensure(*args, **kwargs):
        raise AssertionError("episode menu should use the loading-aware catalog entrypoint")

    loading_messages = []

    def fake_with_loading(message, fn, *args, **kwargs):
        loading_messages.append(message)
        return fn(*args, **kwargs)

    monkeypatch.setattr(playback_episodes.app_core, "load_episode_ids_for_selection", fake_load_episode_ids)
    monkeypatch.setattr(playback_episodes.app_core, "with_loading", fake_with_loading)
    monkeypatch.setattr(playback_episodes.app_core, "ensure_episode_ids", fail_direct_ensure)
    monkeypatch.setattr(playback_episodes.app_core, "build_info_panel", lambda *a, **k: None)
    from media_cli.app.details_menu_controller import DetailsMenuResult
    monkeypatch.setattr(playback_episodes, "run_details_menu", lambda *a, **k: DetailsMenuResult("back"))

    state = playback_episodes.handle_episode_state(
        flags,
        ui,
        ms,
        {},
        argparse.Namespace(download=False),
        "sub",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    assert called == {"show": show, "ttype": "sub"}
    assert loading_messages == [episode_indexing()]


def test_details_entry_wraps_episode_catalog_loading(monkeypatch):
    from media_cli.app import details
    from media_cli.app import playback_menu
    from media_cli.app.details_menu_controller import DetailsMenuResult

    flags = CliFlags()
    ui = UiState()
    show = {
        "_id": "show-1",
        "_provider": "animexin",
        "_has_provider_link": True,
        "name": "Demo",
        "description": "Known",
        "genres": ["Action"],
        "availableEpisodes": {"sub": 2},
    }
    ui.ui_show_ctx = show
    ui.ui_ttype_ctx = "sub"
    ui.search_prev_state = "SEARCH"
    ms = MachineState(show_title="Demo")
    ms.just_picked_anime = True
    args = argparse.Namespace(sync=False, no_sync=True)
    loading_messages = []

    def fake_with_loading(message, fn, *args, **kwargs):
        loading_messages.append(message)
        return fn(*args, **kwargs)

    monkeypatch.setattr(details.app_core, "with_loading", fake_with_loading)
    monkeypatch.setattr(details.app_core, "refresh_history_entry_provider_catalog", lambda entry: None)
    monkeypatch.setattr(details.app_core, "ensure_episode_ids", lambda *a, **k: ["1", "2"])
    monkeypatch.setattr(details.app_core, "patch_history_entry_show", lambda *a, **k: None)
    monkeypatch.setattr(details.app_core, "get_show_anilist_id", lambda *a, **k: None)
    monkeypatch.setattr(
        playback_menu,
        "run_details_menu",
        lambda flags, ui, *, read_view, switch_translation, information, **kwargs: (
            read_view(), DetailsMenuResult("back")
        )[1],
    )

    state = details.handle_details_state(
        flags,
        ui,
        ms,
        {},
        args,
        "sub",
        lambda *a, **k: False,
    )

    assert state == "SEARCH"
    assert "Loading SUB episodes…" in loading_messages


def test_history_selection_loads_episode_catalog_inside_picker(monkeypatch):
    from media_cli.app import search

    flags = CliFlags()
    flags.plain_mode = True
    ui = UiState()
    ms = MachineState()
    args = argparse.Namespace()
    show = {
        "_id": "show-1",
        "_provider": "animexin",
        "name": "Demo",
        "availableEpisodes": {"sub": 2},
    }
    hist = [{"show": show, "translation_type": "sub", "episode": "1"}]
    select_messages = []
    selected = []

    def fake_tui_pick(*args, **kwargs):
        assert kwargs["select_fn"](0) is True
        return 0

    monkeypatch.setattr(search, "tui_pick", fake_tui_pick)
    monkeypatch.setattr(search.app_core, "load_history", lambda **kwargs: hist)
    monkeypatch.setattr(search.app_core, "batch_prepare_shows_display_state", lambda *a, **k: None)
    monkeypatch.setattr(search.app_core, "filter_history_entries", lambda entries, mode: list(entries))
    monkeypatch.setattr(search.app_core, "format_history_entry", lambda entry: "Demo")
    monkeypatch.setattr(search.app_core, "prepare_show_display_state", lambda *a, **k: None)
    monkeypatch.setattr(search.app_core, "refresh_history_entry_provider_catalog", lambda *a, **k: None)
    monkeypatch.setattr(search.app_core, "playback_ep_from_history_entry", lambda *a, **k: "1")

    def fake_ensure(show_arg, ttype_arg):
        selected.append((show_arg, ttype_arg))
        return ["1", "2"]

    monkeypatch.setattr(search.app_core, "ensure_episode_ids", fake_ensure)
    def loading(message, fn, *a, **k):
        select_messages.append(message)
        return fn(*a, **k)
    monkeypatch.setattr(search.app_core, "with_loading", loading)

    state = search.handle_history_state(
        flags,
        ui,
        ms,
        {},
        args,
        "sub",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    assert select_messages == ["Checking episode list…"]
    assert len(selected) == 1
    assert selected[0][0]["_id"] == show["_id"]
    assert selected[0][1] == "sub"
    assert selected[0][0] is not show


def test_large_episode_menu_wraps_preparation_in_loading(monkeypatch):
    from media_cli.app import playback_episodes

    flags = CliFlags()
    ui = UiState()
    episode_ids = [str(i) for i in range(1, 121)]
    show = {
        "_id": "show-1",
        "_provider": "animexin",
        "name": "Demo",
        "_episode_ids": episode_ids,
        "_episode_ids_ttype": "sub",
        "_episode_labels": {ep: f"Episode {ep}" for ep in episode_ids},
        "availableEpisodes": {"sub": len(episode_ids)},
    }
    ui.ui_show_ctx = show
    ui.ep_prev_state = "DETAILS"
    ms = MachineState(show_title="Demo")
    ms.current_ep = "1"
    ms.current_ep_index = 0
    ms.total_eps = len(episode_ids)
    loading_messages = []

    def fake_with_loading(message, fn, *args, **kwargs):
        loading_messages.append(message)
        return fn(*args, **kwargs)

    monkeypatch.setattr(playback_episodes.app_core, "load_episode_ids_for_selection", lambda *a, **k: episode_ids)
    monkeypatch.setattr(playback_episodes.app_core, "with_loading", fake_with_loading)
    monkeypatch.setattr(playback_episodes.app_core, "build_info_panel", lambda *a, **k: None)
    monkeypatch.setattr(
        playback_episodes.app_core,
        "find_offline_file_for_episode",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("episode menu should not scan the download folder once per row")
        ),
    )
    from media_cli.app.details_menu_controller import DetailsMenuResult
    monkeypatch.setattr(playback_episodes, "run_details_menu", lambda *a, **k: DetailsMenuResult("back"))

    state = playback_episodes.handle_episode_state(
        flags,
        ui,
        ms,
        {},
        argparse.Namespace(download=False),
        "sub",
        lambda *a, **k: False,
    )

    assert state == "DETAILS"
    assert loading_messages == [episode_indexing(), episode_indexing(120)]
    assert "Preparing episodes…" not in loading_messages
    assert "Checking downloaded episodes…" not in loading_messages


def test_episode_picker_prefixes_plain_numeric_labels_only():
    from media_cli.app.playback_episodes import _episode_picker_label

    assert _episode_picker_label("1") == "Episode 1"
    assert _episode_picker_label("18 [194] [4K]") == "Episode 18 [194] [4K]"
    assert _episode_picker_label("Episode 7") == "Episode 7"
    assert _episode_picker_label("1. Deep Blue") == "1. Deep Blue"
    assert _episode_picker_label("OVA") == "OVA"


def test_manual_provider_match_header_uses_live_results(monkeypatch):
    from media_cli.domain import matching

    flags = CliFlags()
    ui = UiState()
    results = []
    rendered_headers = []

    def fake_live_fn(query=""):
        if not results:
            results.append(
                {
                    "_id": "show-1",
                    "_provider": "anikoto",
                    "name": "Live Provider Result",
                    "availableEpisodes": {"sub": 1},
                }
            )
        return ["Live Provider Result"], "", True

    def fake_make_search(query, ttype, provider_id):
        return fake_live_fn, lambda: results, lambda: "", lambda: ""

    def fake_tui_pick(flags, ui, title, options, **kwargs):
        if kwargs.get("return_query_on_enter"):
            return "live query"
        live_fn = kwargs["live_fn"]
        header_fn = kwargs["header_fn"]
        live_fn("")
        rendered_headers.append(header_fn(0))
        return -2

    monkeypatch.setattr("media_cli.app.search_coordinator.make_provider_oneshot_search", fake_make_search)
    monkeypatch.setattr("media_cli.ui.picker.tui_pick", fake_tui_pick)
    monkeypatch.setattr(matching, "extract_franchise_query", lambda title: title)

    matching._run_manual_match_search(
        flags,
        ui,
        {"_id": "al-1", "name": "AniList Show"},
        "sub",
        provider_id="anikoto",
        allow_provider_change=False,
    )

    assert rendered_headers
    assert "Live Provider Result" in rendered_headers[0]
