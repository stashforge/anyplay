"""Playback outcomes must be driven by player state, not log text."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from media_cli.playback.vlc import VlcPlayer


def run_statuses(monkeypatch, statuses):
    player = VlcPlayer()
    player.process = SimpleNamespace(poll=lambda: None)
    player.running = True
    player._started = 0
    player._subtitles = []
    clock = iter(range(1, 100))
    monkeypatch.setattr('media_cli.playback.vlc.time.monotonic', lambda: next(clock))
    monkeypatch.setattr('media_cli.playback.vlc.time.sleep', lambda _: None)
    monkeypatch.setattr('media_cli.playback.vlc.os.isatty', lambda _: False)
    monkeypatch.setattr('media_cli.playback.vlc.sys.stdin', SimpleNamespace(fileno=lambda: 0))
    rows = iter(statuses)
    player._status = lambda **_: next(rows)
    player.quit = Mock()
    return player, player.wait_for_playback({}, '1', 1, None)


def test_eof_retains_final_duration_and_completion(monkeypatch):
    player, (result, played) = run_statuses(monkeypatch, [
        {'state': 'playing', 'time': 0, 'length': 100},
        {'state': 'playing', 'time': 99, 'length': 100},
        {'state': 'stopped', 'time': 0, 'length': 0},
    ])
    assert result == 'EOF'
    assert player.props['percent-pos'] == 100
    assert player.props['playback-time'] == player.props['duration'] == 100
    assert played > 0
    player.quit.assert_called_once()


def test_stop_early_preserves_resume_without_completion(monkeypatch):
    player, (result, _) = run_statuses(monkeypatch, [
        {'state': 'playing', 'time': 40, 'length': 100},
        {'state': 'paused', 'time': 40, 'length': 100},
        {'state': 'stopped', 'time': 0, 'length': 0},
    ])
    assert result == 'QUIT'
    assert player.props['playback-time'] == 40
    assert player.props['percent-pos'] == 40


def test_missing_control_reports_startup_failure_and_cleans_up(monkeypatch):
    player = VlcPlayer()
    player.process = SimpleNamespace(poll=lambda: None)
    player._started = 0
    player._status = Mock(side_effect=OSError())
    player.quit = Mock()
    monkeypatch.setattr('media_cli.playback.vlc.time.monotonic', lambda: 20)
    monkeypatch.setattr('media_cli.playback.vlc.os.isatty', lambda _: False)
    monkeypatch.setattr('media_cli.playback.vlc.sys.stdin', SimpleNamespace(fileno=lambda: 0))
    assert player.wait_for_playback({}, '1', 1, None)[0] == 'STARTUP_FAILED'
    assert 'HTTP interface' in player.startup_error
    player.quit.assert_called_once()


def test_subtitle_serial_rejects_stale_tracks():
    player = VlcPlayer()
    player._load_serial = 2
    player._attached = set()
    player._status = Mock()
    player.queue_subtitles([{'url': 'https://example.test/sub.vtt'}], load_serial=1)
    player._status.assert_not_called()
    player.queue_subtitles([{'url': 'https://example.test/sub.vtt'}], load_serial=2)
    player._status.assert_called_once_with(command='addsubtitle', val='https://example.test/sub.vtt')


def test_controller_keeps_identity_and_copies_session_choices(monkeypatch):
    from media_cli.playback.controller import DesktopController
    controller = DesktopController()
    controller.playback_menu = menu = Mock()
    controller.fullscreen_override = False
    old = controller.active
    monkeypatch.setattr(old, 'quit', Mock())
    selected = controller.select('vlc')
    assert controller.active is selected
    assert controller.playback_menu is menu
    assert controller.fullscreen_override is False
    old.quit.assert_called_once()
    controller.quit()


def test_config_default_is_distinct_from_saved_player(tmp_path):
    from media_cli.state.config import configured_player, load_config_file
    path = tmp_path / 'config.conf'
    path.write_text('quality = best\n')
    cfg = load_config_file(str(path), disabled=True)
    assert cfg['player'] == 'mpv'
    assert configured_player(cfg) is None
    assert 'player' not in path.read_text()
    path.write_text('player = mpv\n')
    assert configured_player(load_config_file(str(path), disabled=True)) == 'mpv'
    path.write_text('player = vlc\n')
    assert configured_player(load_config_file(str(path), disabled=True)) == 'vlc'


def test_rex_alias_is_accepted_without_duplicate_menu_choice():
    from media_cli.playback.android import PLAYERS
    from media_cli.playback.selection import player_setting
    assert PLAYERS['mpvrex'] == PLAYERS['rex']
    setting = player_setting('mpvrex', None, lambda _: None, termux=True)
    assert setting.value == 'rex'
    assert 'mpvrex' not in dict(setting.choices)


def test_config_reload_updates_player_override_provenance():
    from media_cli.state.config import EffectiveConfig, configured_player
    cfg = EffectiveConfig({'player': 'mpv'})
    cfg.update(EffectiveConfig({'player': 'vlc'}, player_explicit=True))
    assert configured_player(cfg) == 'vlc'
    cfg.update(EffectiveConfig({'player': 'mpv'}))
    assert configured_player(cfg) is None


def test_engine_routes_vlc_through_shared_preparation(monkeypatch):
    from media_cli.playback import engine, selection
    monkeypatch.setattr(selection, 'select_desktop_player', lambda *args: 'vlc')
    controller = engine._ipc_player
    before = controller._name
    observed = {}
    def play(player, *args, **kwargs):
        observed.update(kwargs)
        assert player.name == 'vlc'
        return ('QUIT', 0, 0, 0, 0)
    monkeypatch.setattr(engine.desktop_playback, 'play_desktop', play)
    try:
        assert engine.play_desktop('Title', '1', {'link': '/tmp/video'}, player='vlc')[0] == 'QUIT'
        assert observed['start_player_fn'] is None
        assert observed['prepare_proxy_fn'] is engine._prepare_proxy_for_playback
        assert observed['prepare_torrent_fn'] is engine._prepare_torrent_for_playback
        assert observed['background_subtitles'] is False
    finally:
        controller.select(before)


def test_vlc_required_header_proxy_cannot_fall_back_to_unprotected_direct_load(monkeypatch):
    from media_cli.playback import desktop
    player = SimpleNamespace(name='vlc', load=Mock())
    def fail(*args, **kwargs):
        raise RuntimeError('proxy unavailable')
    result = desktop.play_desktop(player, 'Title', '1', {
        'link': 'https://example.test/video.mp4', 'headers': {'Authorization': 'secret'},
    }, get_resume_time=lambda *a: 0, get_preferred_mirror=lambda *a: {},
       update_stream_info=lambda *a: None, aniskip_enabled=False, prepare_proxy_fn=fail)
    assert result[0] == 'ERROR'
    player.load.assert_not_called()


def test_vlc_split_hls_uses_shared_proxy_and_does_not_attach_audio_twice(monkeypatch):
    from media_cli.playback import desktop
    from media_cli.media import local_proxy
    seen = {}
    def proxy(*args, **kwargs):
        seen.update(kwargs)
        return 'http://127.0.0.1/proxy.m3u8', object()
    player = SimpleNamespace(name='vlc', props={}, load=Mock(return_value=None),
                             wait_for_playback=lambda *a, **kw: ('QUIT', 0))
    monkeypatch.setattr(local_proxy, 'replace_active_local_proxy', lambda _: None)
    cleanup = Mock()
    monkeypatch.setattr(local_proxy, 'cleanup_active_local_proxy', cleanup)
    desktop.play_desktop(player, 'Title', '1', {
        'link': 'https://example.test/video.m3u8', 'type': 'hls',
        'audio_url': 'https://example.test/audio.m3u8',
    }, get_resume_time=lambda *a: 0, get_preferred_mirror=lambda *a: {},
       update_stream_info=lambda *a: None, aniskip_enabled=False, prepare_proxy_fn=proxy)
    assert seen['target_player'] == 'vlc'
    assert seen['audio_url'].endswith('/audio.m3u8')
    assert player.load.call_args.args[0] == 'http://127.0.0.1/proxy.m3u8'
    assert player.load.call_args.args[7] == ''
    cleanup.assert_called_once()


def test_player_menu_shows_automatic_fallback(monkeypatch):
    from media_cli.playback import selection
    monkeypatch.setattr(selection, 'select_desktop_player', lambda: 'vlc')
    assert selection.player_setting(None, None, lambda _: None).value == 'vlc'


@pytest.mark.parametrize('position,reason', [(99, 'eof'), (40, 'quit')])
def test_menu_poll_distinguishes_completion_from_early_stop(position, reason):
    player = VlcPlayer()
    player.file_loaded = True
    player.props.update({'duration': 100, 'playback-time': position})
    player._status = lambda: {'state': 'stopped', 'time': 0, 'length': 0}
    assert player.poll_playback_end()
    assert player.props['_menu_end_reason'] == reason
    assert player.props['playback-time'] == (100 if reason == 'eof' else 40)
