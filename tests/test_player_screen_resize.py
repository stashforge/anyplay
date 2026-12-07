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
    assert '\033[4;1HNATIVE-COVER' in f.frames[-1]
    assert 'Anyplay' in f.frames[-1]
    assert 'cancel' in body(f.frames[-1])[-1]
    screen.update_mpv_props(props)
    assert '\033[4;1HNATIVE-COVER' in f.frames[-1]
    assert 'Anyplay' in f.frames[-1]
