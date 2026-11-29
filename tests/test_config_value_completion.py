"""Config completions share keys/values and complete the actual value position."""
import shutil
import subprocess

import pytest

from media_cli.cli.completion import generate_completion, CONFIG_KEYS, CONFIG_VALUES
from media_cli.state.config import DEFAULT_CONFIG
from media_cli.ui.selection_style import STYLES


def test_shared_definitions_cover_every_config_key_and_current_style():
    assert set(CONFIG_KEYS) == set(DEFAULT_CONFIG)
    assert CONFIG_VALUES['selection_style'] == STYLES
    assert CONFIG_VALUES['auto_download_next'] == ('adaptive', 'off')
    for shell in ('bash', 'fish', 'zsh'):
        text = generate_completion(shell)
        assert all(key in text for key in DEFAULT_CONFIG)
        assert all(style in text for style in STYLES)
        assert 'fade-none' not in text and 'fade-accent' not in text


@pytest.mark.parametrize('key,prefix,expected', [('selection_style','',set(STYLES)),
    ('selection-style','b',{'bar','bar-accent'}), ('auto_download_next','',{'adaptive','off'}),
    ('theme','',set(CONFIG_VALUES['theme']))])
def test_bash_completes_config_values(tmp_path, key, prefix, expected):
    script = tmp_path / 'completion.bash'
    script.write_text(generate_completion('bash'))
    result = subprocess.run(['bash','--noprofile','--norc','-c',
        'source "$1"; COMP_WORDS=(anyplay config set "$2" "$3"); COMP_CWORD=4; _anyplay_completion; printf "%s\\n" "${COMPREPLY[@]}"',
        'test', str(script), key, prefix], capture_output=True, text=True, check=True)
    assert set(result.stdout.split()) == expected


@pytest.mark.skipif(not shutil.which('fish'), reason='Fish not installed')
@pytest.mark.parametrize('line,expected', [('anyplay config set selection_style ',set(STYLES)),
    ('anyplay config set selection-style b',{'bar','bar-accent'}),
    ('anyplay config set theme ',set(CONFIG_VALUES['theme'])),
    ('anyplay config set auto_download_next ',{'adaptive','off'})])
def test_fish_completes_only_relevant_values(tmp_path, line, expected):
    script = tmp_path / 'completion.fish'
    script.write_text(generate_completion('fish'))
    result = subprocess.run(['fish','--no-config','-c', 'source $argv[1]; complete -C $argv[2]',
                             str(script), line], capture_output=True, text=True, check=True)
    assert {row.split('\t')[0] for row in result.stdout.splitlines()} == expected
    assert not result.stderr


@pytest.mark.parametrize('shell', ['bash','fish','zsh'])
def test_available_shell_syntax(tmp_path, shell):
    if not shutil.which(shell):
        pytest.skip(shell + ' not installed')
    script = tmp_path / ('completion.'+shell)
    script.write_text(generate_completion(shell))
    subprocess.run([shell, '-n', str(script)], check=True, capture_output=True)
