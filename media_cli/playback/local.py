"""Launch locally downloaded videos."""

import os
import subprocess
import urllib.request
from contextlib import nullcontext

from ..services.requirements import require_executable
from ..ui.terminal_runtime import current_runtime, terminal_application
from .android import PLAYERS


@terminal_application
def play_local_video(path, player, *, termux, error):
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        error("Downloaded file no longer exists.")
        return False

    title = os.path.basename(path)
    if termux:
        require_executable("am", "Android playback")
        chosen = player if player in PLAYERS else "mpv"
        package, activity = PLAYERS.get(chosen, PLAYERS["mpv"])
        file_uri = "file://" + urllib.request.pathname2url(path)
        command = [
            "am",
            "start",
            "-a",
            "android.intent.action.VIEW",
            "-d",
            file_uri,
            "-t",
            "video/*",
            "-n",
            f"{package}/{activity}",
            "--es",
            "title",
            title,
        ]
    else:
        from .selection import select_desktop_player
        chosen = select_desktop_player(player)
        require_executable(chosen, "Local playback")
        command = [chosen, path]

    try:
        runtime = current_runtime()
        with runtime.suspend() if runtime is not None else nullcontext():
            subprocess.run(command, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as exc:
        error(f"Could not open downloaded file: {exc}")
        return False
