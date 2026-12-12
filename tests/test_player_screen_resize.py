import os
import re
from types import SimpleNamespace

import pytest

from media_cli.context import FLAGS
from media_cli.core.terminal import strip_ansi
from media_cli.ui import player_screen as screen


@pytest.fixture
def player_frame(monkeypatch):
    size = [os.terminal_size((100, 42))]
    frames = []
    images = []
    monkeypatch.setattr(FLAGS, "plain_mode", False)
    monkeypatch.setattr(screen.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(screen.sys.stdin, "fileno", lambda: 0)
    monkeypatch.setattr(screen.os, "get_terminal_size", lambda *a: size[0])
    monkeypatch.setattr(screen, "_safe_stdout_write", lambda text, **kw: frames.append(text) or True)
    monkeypatch.setattr(screen, "_poster_uses_native_protocol", lambda value: value == "NATIVE-COVER")
    monkeypatch.setattr(screen, "_poster_symbol_lines", lambda *a: [])
    monkeypatch.setattr(screen.terminal_images, "replace_for_frame",
                        lambda **kw: images.append(kw["has_image"]) or "")
    state = {"active": True, "show": {"name": "Example anime", "_provider": "animethemes",
                                      "description": "A long synopsis. " * 200},
             "current_ep": "OP1", "total_eps": 1, "status_lines": [],
             "stream_info": {}, "mpv_props": {"playback-time": 30, "duration": 90, "pause": True},
             "content_title": "Example anime", "content_secondary": "English title",
             "content_metadata": "TV • Spring 2023", "content_stream": "Song by Artist • OP 1 • 1080p",
             "audio_only": True, "versions_available": True}
    monkeypatch.setattr(screen, "_player_ui_state", state)
    poster = SimpleNamespace(enabled=lambda: True, get=lambda show: "NATIVE-COVER")
    return SimpleNamespace(size=size, frames=frames, state=state, images=images, poster=poster)


def body(frame):
    # Frames now use absolute viewport coordinates, including internal padding.
    # Decode physical rows rather than treating cursor-positioned output as CRLF.
    parts = re.split(r"\x1b\[(\d+);(\d+)H", frame.split("\033[J", 1)[0])
    if len(parts) == 1:
        return strip_ansi(parts[0]).split("\r\n")
    rows = []
    for offset in range(1, len(parts), 3):
        row, column = int(parts[offset]), int(parts[offset + 1])
        while len(rows) < row:
            rows.append("")
        rows[row - 1] = " " * (column - 1) + strip_ansi(parts[offset + 2])
    return rows


@pytest.mark.parametrize("width,height", [(100, 42), (80, 24), (70, 20), (40, 18), (40, 12)])
def test_frame_fits_terminal_and_keeps_playback_controls(player_frame, width, height):
    f = player_frame
    f.size[0] = os.terminal_size((width, height))
    screen.render(f.poster)
    rows = body(f.frames[-1])
    text = "\n".join(rows)
    assert len(rows) <= height
    assert "Paused" in text and "00:30 / 01:30" in text
    assert "Q Quit" in text and "M " in text
    assert any("─" in row for row in rows[-len(screen._player_shortcuts(f.state['show'], f.state, width)) - 1:])
    assert len(rows) == height
    assert "Anyplay" in text and "Playing" in text
    if height >= 16:
        assert "R Repeat" in text and "Space Pause" in text
        assert "Seek 5s" in text and "Previous/Next" in text
    for key, expected in [("_row_state", "Paused"), ("_row_time", "00:30")]:
        assert 1 <= f.state[key] < height
        assert expected in rows[f.state[key] - 1]


def test_shrink_and_grow_clear_stale_frame_and_redraw_same_native_cover(player_frame):
    f = player_frame
    f.state["_poster_manager"] = f.poster
    for width, height, cover in [(100, 42, True), (70, 20, False), (90, 40, True), (80, 36, True)]:
        f.size[0] = os.terminal_size((width, height))
        screen.update_mpv_props(f.state["mpv_props"])
        frame = f.frames[-1]
        assert "\033[2J" in frame
        assert ("NATIVE-COVER" in frame) is cover
        assert len(body(frame)) <= height
    screen.update_mpv_props({"playback-time": 31, "duration": 90, "pause": True})
    assert "00:31" in f.frames[-1]
    assert "Example anime" not in f.frames[-1]  # ordinary ticks stay partial


def test_tiny_terminal_never_scrolls_even_when_all_hints_cannot_fit(player_frame):
    f = player_frame
    f.size[0] = os.terminal_size((25, 8))
    screen.render(f.poster)
    assert len(body(f.frames[-1])) <= 8
    assert "Paused" in "\n".join(body(f.frames[-1]))


def test_audio_loading_label_is_correct_on_full_and_partial_frames(player_frame):
    f = player_frame
    f.state["mpv_props"]["_startup_elapsed"] = 8
    screen.render(f.poster)
    assert "Loading audio… (8s)" in strip_ansi(f.frames[-1])
    screen.update_mpv_props({"_startup_elapsed": 9})
    assert "Loading audio… (9s)" in strip_ansi(f.frames[-1])
    assert "Loading video" not in f.frames[-1]


def test_capped_width_resize_redraws_entire_player(player_frame, monkeypatch):
    from media_cli.ui import viewport
    f = player_frame
    monkeypatch.setattr(viewport, "configured_max_width", lambda: 80)
    for width in (140, 160):
        f.size[0] = os.terminal_size((width, 42))
        screen.update_mpv_props(f.state["mpv_props"])
        assert "Example anime" in f.frames[-1]
        assert "\033[2J" in f.frames[-1]
    screen.update_mpv_props(f.state["mpv_props"])
    assert "Example anime" not in f.frames[-1]


def test_loading_to_playing_uses_same_chrome_and_cover_position(player_frame):
    f = player_frame
    props = f.state["mpv_props"]
    f.state["mpv_props"] = None
    screen.render(f.poster)
    assert '\033[3;1HNATIVE-COVER' in f.frames[-1]
    assert 'Anyplay' in f.frames[-1]
    assert 'cancel' in body(f.frames[-1])[-1]
    screen.update_mpv_props(props)
    assert '\033[3;1HNATIVE-COVER' in f.frames[-1]
    assert 'Anyplay' in f.frames[-1]


def test_wide_player_places_summary_beside_cover_and_description_below(player_frame):
    f = player_frame
    screen.render(f.poster)
    rows = body(f.frames[-1])
    title_row = next(i for i, line in enumerate(rows) if 'Example anime' in line)
    description_row = next(i for i, line in enumerate(rows) if 'Description' in line)
    assert title_row == 2
    assert rows[title_row].startswith(' ' * 14)
    playing_row = next(i for i, line in enumerate(rows) if 'Currently' in line)
    assert playing_row >= 10
    assert not rows[playing_row].startswith(' ' * 14)
    assert description_row >= 11
    assert not rows[description_row].startswith(' ' * 14)
    screen.update_mpv_props({'playback-time': 31, 'duration': 90, 'pause': True})
    update = f.frames[-1]
    assert ';1H\033[2K' in update
    assert f'\033[{f.state["_row_state"]};1H' in update
    assert f.state['_row_state'] > 10
    assert '00:31' in update


def test_narrow_cover_stacks_and_resize_restores_side_column(player_frame):
    f = player_frame
    for width, expected_column in [(60, 0), (100, 14), (60, 0)]:
        f.size[0] = os.terminal_size((width, 42))
        screen.render(f.poster)
        assert f.state['_summary_column'] == 0
        rows = body(f.frames[-1])
        title_row = next(i for i, line in enumerate(rows) if 'Example anime' in line)
        assert (title_row >= 11) is (expected_column == 0)


def test_loading_summary_uses_side_column_and_logs_stay_below_cover(player_frame):
    f = player_frame
    f.state['mpv_props'] = None
    f.state['status_lines'] = ['FIRST LOG', 'LATEST LOG']
    screen.render(f.poster)
    rows = body(f.frames[-1])
    assert 'Example anime' in rows[2]
    assert next(i for i, line in enumerate(rows) if 'FIRST LOG' in line) >= 11
    assert 'cancel' in rows[-1]


@pytest.mark.parametrize('width,height', [(40, 14), (50, 18), (70, 20)])
def test_expanded_metadata_keeps_progress_visible_in_short_windows(player_frame, width, height):
    f = player_frame
    f.size[0] = os.terminal_size((width, height))
    f.state.pop('content_metadata', None)
    f.state['show'].update(status='AIRING',type='ONA',episodeCount=30,
        availableEpisodes={'sub':23},durationMinutes=20,score=6.5,studios=['CG Year'])
    screen.render(f.poster)
    text = '\n'.join(body(f.frames[-1]))
    assert 'Paused' in text and '00:30 / 01:30' in text
    assert 'Q Quit' in text


def test_combined_playback_identity_survives_partial_updates(player_frame):
    f = player_frame
    f.state['content_stream'] = ''
    f.state['current_ep_label'] = '16'
    screen.render(f.poster)
    assert 'Paused · Episode 16' in strip_ansi(f.frames[-1])
    screen.update_mpv_props({'playback-time':31, 'duration':90, 'pause':False})
    text = strip_ansi(f.frames[-1])
    assert 'Playing · Episode 16' in text
    assert 'Example anime' not in text


def test_combined_playback_wraps_without_losing_episode():
    from media_cli.core.terminal import display_width
    lines = screen._playback_lines({'current_ep':'16'}, {'pause':True}, 20)
    assert len(lines) > 1
    assert 'Episode 16' in ' '.join(lines)
    assert all(display_width(line) <= 16 for line in lines)


def test_playback_state_is_colored_without_coloring_episode():
    from media_cli.ui.cover_summary import full_air_dates
    line = screen._paint_playback_line('Paused · Episode 16')
    assert line.startswith(screen._style('player.status') + 'Paused' + screen.RESET)
    assert strip_ansi(line) == 'Paused · Episode 16'
    assert full_air_dates({'airedStart':{'year':2026,'month':4,'date':7}}) == '2026-04-07'


@pytest.mark.parametrize('playing', [True, False])
def test_player_cover_is_english_first_independent_of_row_preference(player_frame, monkeypatch, playing):
    from media_cli.domain import titles
    monkeypatch.setattr(titles, '_cached_title_lang', 'romaji')
    f = player_frame
    f.state.update(content_title=None, content_secondary=None, content_metadata=None)
    f.state['show'].update(englishName='English cover title', romajiName='Romaji cover title')
    if not playing:
        f.state['mpv_props'] = None
    screen.render(f.poster)
    text = strip_ansi(f.frames[-1])
    assert text.index('English cover title') < text.index('Romaji cover title')


@pytest.mark.parametrize('playing',[True,False])
def test_cover_title_color_and_missing_alternate_match_other_summaries(player_frame,playing):
    from media_cli.ui.cover_summary import summary_title_prefix
    from media_cli.ui.info_screen import _build_content
    f = player_frame
    show = {'name':'Only title','description':'Synopsis'}
    f.state.update(show=show,content_title=None,content_secondary=None,content_metadata=None)
    if not playing:
        f.state['mpv_props'] = None
    screen.render(f.poster)
    frame = f.frames[-1]
    assert summary_title_prefix() + 'Only title' in frame
    assert 'No alternative title' in strip_ansi(frame)
    info = _build_content(show,100)
    assert info[0].startswith(summary_title_prefix())
    assert strip_ansi(info[1]) == 'No alternative title'


def test_download_count_change_forces_header_repaint(player_frame, monkeypatch):
    f = player_frame
    value = ['']
    monkeypatch.setattr(screen, '_download_indicator', lambda: value[0])
    screen.render(f.poster)
    repaints = []
    monkeypatch.setattr(screen, 'render', lambda *a, **k: repaints.append(True))
    value[0] = '↓ 1'
    screen.update_mpv_props({'playback-time': 31})
    assert repaints == [True]
