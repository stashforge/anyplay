"""Retired layout preferences cannot change the application's fixed list layout."""
from types import SimpleNamespace

import pytest


def test_layout_setting_is_absent_from_supported_config_and_expanded_editor():
    from media_cli.state.config import DEFAULT_CONFIG, CONFIG_CHOICES, normalize_config, serialize_conf
    from media_cli.state.config_editor import expanded_view
    assert 'tui_layout' not in DEFAULT_CONFIG
    assert 'tui_layout' not in CONFIG_CHOICES
    assert 'tui_layout' not in normalize_config({'tui_layout': 'bottom'})
    assert 'tui_layout' not in serialize_conf({'tui_layout': 'bottom'})
    assert 'tui_layout' not in expanded_view('tui_layout = bottom\nquality = best\n')


def test_existing_layout_override_is_removed_without_reordering_custom_config(tmp_path):
    from media_cli.state.config import load_config_file
    path = tmp_path / 'config.conf'
    path.write_text('# My settings\ncustom = kept\ntui_layout = bottom\nquality = 720p\n')
    config = load_config_file(str(path))
    assert 'tui_layout' not in config
    assert path.read_text() == '# My settings\ncustom = kept\nquality = 720p\n'


def test_setting_retired_layout_reports_fixed_behavior(capsys):
    from media_cli.app.orchestrator import handle_config_command
    with pytest.raises(SystemExit) as exc:
        handle_config_command(SimpleNamespace(config_action='set', config_key='tui_layout', config_value='bottom'))
    assert exc.value.code == 2
    assert 'always uses top layout' in capsys.readouterr().err
