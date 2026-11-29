import pytest

from media_cli.core.api import ProviderDependencyError
from media_cli.playback.selection import select_desktop_player


def installed(*players):
    return lambda name: f"/usr/bin/{name}" if name in players else None


def test_default_prefers_mpv_and_falls_back_to_vlc():
    assert select_desktop_player(find=installed('mpv', 'vlc')) == 'mpv'
    assert select_desktop_player(find=installed('vlc')) == 'vlc'


def test_flag_overrides_saved_player():
    assert select_desktop_player('vlc', 'mpv', find=installed('mpv', 'vlc')) == 'vlc'


@pytest.mark.parametrize('kwargs', [{'explicit': 'mpv'}, {'configured': 'mpv'}])
def test_missing_chosen_player_does_not_silently_switch(kwargs):
    with pytest.raises(ProviderDependencyError, match='requires mpv'):
        select_desktop_player(**kwargs, find=installed('vlc'))


@pytest.mark.parametrize('player', ['next', 'rex', 'mpvrx', 'mpvrex'])
def test_android_choices_are_rejected_on_desktop(player):
    with pytest.raises(ProviderDependencyError, match='not supported on desktop'):
        select_desktop_player(player, find=installed('mpv', 'vlc'))


def test_neither_installed_has_actionable_error():
    with pytest.raises(ProviderDependencyError, match='Install either'):
        select_desktop_player(find=installed())


@pytest.mark.parametrize('argv', [
    ['--player', 'vlc'], ['-p', 'vlc', 'search', 'slime'],
    ['search', 'slime', '-p', 'vlc'], ['-p', 'vlc', 'anilist', 'search', 'slime'],
    ['anilist', 'search', 'slime', '--player=vlc'], ['history', '-p', 'vlc'],
])
def test_player_flag_is_session_wide(argv):
    from media_cli.cli.args import parse_cli_args
    args, _ = parse_cli_args(argv)
    assert args.player == 'vlc'


def test_player_setting_uses_platform_choices_and_callback():
    from media_cli.playback.selection import player_setting
    changed = []
    control = player_setting(None, 'mpv', changed.append)
    assert [value for value, _ in control.choices] == ['mpv', 'vlc']
    control.change()
    assert changed == ['vlc']
    android = player_setting(None, 'next', changed.append, termux=True)
    assert android.value == 'next'
    assert 'rex' in [value for value, _ in android.choices]
