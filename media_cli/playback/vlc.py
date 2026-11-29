"""Owned VLC process with authenticated, loopback-only HTTP control."""
from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import select
import socket
import subprocess
import sys
import tempfile
import termios
import time
import tty
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler

from .mpv import MpvIpc, MpvStartupError

log = logging.getLogger(__name__)


class VlcPlayer(MpvIpc):
    name = "vlc"

    def __init__(self, redraw_callback=None):
        super().__init__(redraw_callback)
        self._opener = build_opener(ProxyHandler({}))
        self._output = None
        self._endpoint = ""
        self._authorization = ""
        self.skip_intervals = []
        self.skipped_intervals = set()
        self.aniskip_auto = True

    def _status(self, **command):
        url = self._endpoint + ("?" + urlencode(command) if command else "")
        request = Request(url, headers={"Authorization": self._authorization})
        with self._opener.open(request, timeout=0.3) as response:
            return json.load(response)

    def load(self, url, title, headers, referer, start_time, osd_msg,
             audio_url, subtitle_url, *, subtitles=(), skip_intervals=(),
             aniskip_auto=True, audio_tracks=(), suppress_chapters=False,
             skip_lookup=None):
        self.quit()
        self.startup_error = ""
        self.file_loaded = False
        self._load_serial += 1
        self.skip_intervals = list(skip_intervals or ())
        self.skipped_intervals = set()
        self.aniskip_auto = aniskip_auto
        self._remote_skip_lookup = None
        if skip_lookup:
            from .skip_lookup import SkipLookup
            self._remote_skip_lookup = SkipLookup()
            self._remote_skip_lookup.reset(*skip_lookup, self.skip_intervals)
        self.props.update({"playback-time": 0, "duration": 0, "percent-pos": 0,
                           "pause": False, "_startup_elapsed": 0})
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        password = secrets.token_urlsafe(24)
        self._endpoint = f"http://127.0.0.1:{port}/requests/status.json"
        self._authorization = "Basic " + base64.b64encode((":" + password).encode()).decode()
        command = ["vlc", "--no-one-instance", "--no-video-title-show",
                   "--no-loop", "--no-repeat", "--no-random", "--no-play-and-exit",
                   "--qt-continue=0", "--extraintf=http",
                   "--http-host=127.0.0.1", f"--http-port={port}",
                   f"--http-password={password}", f"--meta-title={title}",
                   f"--start-time={max(0, start_time or 0)}"]
        if self.fullscreen_override is not None:
            command.append("--fullscreen" if self.fullscreen_override else "--no-fullscreen")
        if self.audio_only:
            command.append("--no-video")
        # Arbitrary authentication headers are handled by the shared local proxy.
        if referer:
            command.append("--http-referrer=" + referer)
        agent = next((v for k, v in headers.items() if k.lower() == "user-agent"), None)
        if agent:
            command.append("--http-user-agent=" + agent)
        slaves = [t["url"] for t in audio_tracks or () if t.get("url")] or ([audio_url] if audio_url else [])
        if slaves:
            command.append("--input-slave=" + "#".join(slaves))
        if subtitle_url:
            command.append("--sub-file=" + subtitle_url)
        self._subtitles = list(subtitles or ())
        command.extend(("--", url))
        self._output = tempfile.TemporaryFile()
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                                            stdout=self._output, stderr=subprocess.STDOUT)
        except OSError as exc:
            self.quit()
            raise MpvStartupError("VLC could not start. Check that VLC is installed.") from exc
        self.running = True
        self._started = time.monotonic()
        self._requested_start = max(0, start_time or 0)
        self._attached = {subtitle_url} if subtitle_url else set()
        log.info("VLC started with private loopback control; output captured")

    def queue_subtitles(self, tracks, *, load_serial=None):
        if load_serial is not None and load_serial != self._load_serial:
            return
        for track in tracks:
            url = track.get("url") or track.get("file")
            if url and url not in self._attached:
                try:
                    self._status(command="addsubtitle", val=url)
                    self._attached.add(url)
                except (OSError, ValueError):
                    log.debug("VLC subtitle attachment deferred")

    def send_cmd(self, *args):
        if not self.running or not args:
            return
        command = None
        values = {}
        if args[0] == "stop":
            command = "pl_stop"
        elif args[0] == "cycle" and args[1] == "pause":
            command = "pl_pause"
        elif args[0] == "set_property" and args[1] == "pause":
            command = "pl_forcepause" if args[2] else "pl_forceresume"
        elif args[0] == "seek":
            command = "seek"
            values["val"] = str(int(args[1])) if len(args) > 2 and args[2] == "absolute" else f"{int(args[1]):+d}"
        elif args[0] == "set_property" and args[1] == "fullscreen":
            try:
                if bool(self._status().get("fullscreen")) != bool(args[2]):
                    self._status(command="fullscreen")
            except (OSError, ValueError):
                pass
            return
        elif args[0] == "cycle" and args[1] == "fullscreen":
            command = "fullscreen"
        if command:
            try:
                self._status(command=command, **values)
            except (OSError, ValueError):
                log.debug("VLC control temporarily unavailable")

    def _observe(self, status):
        duration = float(status.get("length") or 0)
        fraction = status.get("position")
        position = (max(0.0, min(1.0, float(fraction))) * duration
                    if fraction is not None and duration > 0 else float(status.get("time") or 0))
        self.props.update({"playback-time": position, "duration": duration,
                           "percent-pos": 100 * position / duration if duration > 0 else 0,
                           "pause": status.get("state") == "paused",
                           "fullscreen": bool(status.get("fullscreen"))})
        if status.get("state") in ("playing", "paused") and duration > 0:
            self.file_loaded = True
        self.props["_startup_elapsed"] = None if self.file_loaded else time.monotonic() - self._started

    def poll_playback_end(self):
        """Let a playback-owned picker observe VLC ending without a socket reader."""
        now = time.monotonic()
        if now - getattr(self, '_last_menu_poll', 0) < 0.25:
            return False
        self._last_menu_poll = now
        try:
            status = self._status()
        except (OSError, ValueError):
            return False
        if status.get('state') == 'stopped' and self.file_loaded:
            duration = self.props.get('duration', 0)
            position = self.props.get('playback-time', 0)
            eof = duration > 0 and position >= duration - 2
            self.props['_menu_end_reason'] = 'eof' if eof else 'quit'
            if eof:
                self.props.update({'playback-time': duration, 'percent-pos': 100})
            return True
        self._observe(status)
        return False

    def wait_for_playback(self, ui_info, current_ep, total_eps, fetch_callback,
                          is_binge=False, *, terminal_managed=False, poll_subtitles=None):
        fd = sys.stdin.fileno()
        interactive = os.isatty(fd)
        old = termios.tcgetattr(fd) if interactive and not terminal_managed else None
        if old is not None:
            tty.setcbreak(fd)
        played = 0.0
        last_tick = time.monotonic()
        last_position = 0.0
        last_position_change = last_tick
        last_duration = 0.0
        ready = False
        result = "QUIT"
        control_failures = 0
        try:
            while True:
                now = time.monotonic()
                if self.process.poll() is not None:
                    log.info("VLC exited: code=%s ready=%s", self.process.returncode, ready)
                    result = "QUIT" if ready else "ERROR"
                    break
                try:
                    status = self._status()
                    self._observe(status)
                except (OSError, ValueError):
                    control_failures += 1
                    if not ready and now - self._started > 15:
                        self.startup_error = "VLC control could not connect. Check VLC's HTTP interface installation."
                        result = "STARTUP_FAILED"
                        break
                    status = None
                if status:
                    state = status.get("state")
                    position = self.props["playback-time"]
                    duration = self.props["duration"]
                    if self.file_loaded and not ready:
                        ready = True
                        log.info("VLC ready: startup_s=%.3f requested_resume_s=%.3f position_s=%.3f duration_s=%.3f",
                                 now - self._started, getattr(self, '_requested_start', 0), position, duration)
                    if position != last_position:
                        last_position_change = now
                    if state == "playing" and position > 0 and now - last_position_change < 2.5:
                        played += max(0, min(now - last_tick, 1.0))
                    if state in ("playing", "paused"):
                        last_position, last_duration = position, duration
                    elif not ready and state == "stopped" and self._captured_errors().get("input"):
                        log.warning("VLC rejected the media input before playback")
                        result = "ERROR"
                        break
                    elif ready and state == "stopped":
                        # A close/stop before the end must never mark an episode complete.
                        eof = last_duration > 0 and last_position >= last_duration - 2
                        if eof:
                            last_position = last_duration
                        self.props.update({"playback-time": last_position, "duration": last_duration,
                                           "percent-pos": 100 * last_position / last_duration if last_duration else 0})
                        result = "EOF" if eof else "QUIT"
                        break
                    if ready and self._subtitles:
                        self.queue_subtitles(self._subtitles)
                        if all((t.get("url") or t.get("file")) in self._attached for t in self._subtitles):
                            self._subtitles = []
                    if self._remote_skip_lookup is not None and duration > 0:
                        intervals = list(self._remote_skip_lookup.poll(duration))
                        if intervals != self.skip_intervals:
                            self.skip_intervals = intervals
                            self.skipped_intervals.clear()
                    for index, interval in enumerate(self.skip_intervals):
                        end = interval.get("end")
                        if self.aniskip_auto and end and index not in self.skipped_intervals and interval["start"] <= position < end:
                            self.skipped_intervals.add(index)
                            self.send_cmd("seek", end, "absolute")
                last_tick = now
                if poll_subtitles and ready:
                    poll_subtitles()
                if self.redraw_callback:
                    self.redraw_callback(self.props)
                if interactive and select.select([sys.stdin], [], [], 0.1)[0]:
                    from ..ui.picker_render import get_key
                    key = get_key(fd)
                    if key in ("CTRL_C", "\x03"):
                        raise KeyboardInterrupt
                    action = self.song_key(key)
                    if action == "HANDLED":
                        continue
                    if key in ("SHIFT_LEFT", "SHIFT_RIGHT"):
                        action = "PREV" if key == "SHIFT_LEFT" else "NEXT"
                    if action in ("NEXT", "PREV"):
                        index = ui_info.get("episode_index", 0)
                        if (action == "NEXT" and index + 1 < total_eps) or (action == "PREV" and index > 0):
                            result = action
                            break
                        continue
                    if key == "ESC":
                        result = "CANCELLED" if not ready else "QUIT"
                        break
                    if key.lower() == "q":
                        break
                    if key == " ":
                        self.send_cmd("cycle", "pause")
                    elif key.lower() == "f":
                        self.send_cmd("cycle", "fullscreen")
                    elif key in ("LEFT", "RIGHT"):
                        self.send_cmd("seek", -5 if key == "LEFT" else 5, "relative")
                    elif key.lower() in ("m", "v") and self.playback_menu:
                        outcome, chosen = self.playback_menu(key.lower())
                        if outcome == "SELECT":
                            self.menu_selection = chosen
                            result = "MENU_SELECTION"
                            break
                        if outcome == "ENDED":
                            result = "MENU_ENDED" if self.props.pop("_menu_end_reason", "quit") == "eof" else "QUIT"
                            break
                    elif key in ("ENTER", "\r", "\n") and not ready and now - self._started >= 60:
                        result = "NEXT_MIRROR"
                        break
                    elif key in ("TAB", "\t") and not self.aniskip_auto:
                        for interval in self.skip_intervals:
                            if interval.get("end") and interval["start"] <= last_position < interval["end"]:
                                self.send_cmd("seek", interval["end"], "absolute")
                                break
                elif not interactive:
                    time.sleep(0.1)
                if not ready and now - self._started >= 60:
                    self.props['_mirror_wait_message'] = 'Still loading… Press Enter to try the next mirror.'
        except KeyboardInterrupt:
            result = "INTERRUPTED"
            raise
        finally:
            log.info("VLC playback summary: result=%s ready=%s elapsed_s=%.3f played_s=%.3f position_s=%.3f duration_s=%.3f percent=%.3f control_failures=%d",
                     result, ready, time.monotonic() - self._started, played,
                     self.props.get('playback-time', 0), self.props.get('duration', 0),
                     self.props.get('percent-pos', 0), control_failures)
            if old is not None:
                termios.tcsetattr(fd, termios.TCSADRAIN, old)
            self.quit()
        return result, played

    def _captured_errors(self):
        if self._output is None:
            return {}
        # pread leaves the child's shared output offset untouched.
        size = os.fstat(self._output.fileno()).st_size
        captured = os.pread(self._output.fileno(), 65536, max(0, size - 65536)).lower()
        return {name: captured.count(pattern) for name, pattern in (
            ("decoder", b"decoder error"), ("access", b"access error"),
            ("http", b"http error"), ("input", b"input error"),
            ("buffer_deadlock", b"buffer deadlock prevented"),
            ("hardware_decode", b"hardware acceleration"),
            ("subtitle_open", b"unable to open the subtitle"))}

    def quit(self):
        if self._remote_skip_lookup is not None:
            self._remote_skip_lookup.close()
            self._remote_skip_lookup = None
        process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        self.process = None
        self.running = False
        if self._output is not None:
            failures = self._captured_errors()
            if any(failures.values()):
                log.warning("VLC captured error categories: %s", failures)
            self._output.close()
            self._output = None
