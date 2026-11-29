"""Desktop player policy, independent of player launch and terminal rendering."""

from __future__ import annotations

import shutil
from collections.abc import Callable

from ..core.api import ProviderDependencyError


def select_desktop_player(
    explicit: str | None = None,
    configured: str | None = None,
    *,
    find: Callable[[str], str | None] = shutil.which,
) -> str:
    """Honor an explicit choice; only automatic selection may fall back to VLC.

    ``configured`` means a saved override, not a materialized config default.
    Android player selection remains owned by the Android adapter.
    """
    requested = explicit if explicit is not None else configured
    if requested is not None:
        if requested not in ("mpv", "vlc"):
            raise ProviderDependencyError(
                f"Player '{requested}' is not supported on desktop. Choose mpv or vlc with --player."
            )
        if find(requested):
            return requested
        raise ProviderDependencyError(
            f"Desktop playback requires {requested}. Install it, or choose another player with --player."
        )
    for player in ("mpv", "vlc"):
        if find(player):
            return player
    raise ProviderDependencyError("Desktop playback requires mpv or VLC. Install either player and retry.")


def player_setting(explicit, configured, on_change, *, termux=False, id="action:PLAYER"):
    """Shared session choice control; platform adapters own launching it."""
    from ..ui.setting_control import ChoiceSetting

    values = ("mpv", "vlc", "next", "rex", "mpvrx") if termux else ("mpv", "vlc")
    current = explicit or configured or 'mpv'
    if not termux and not explicit and not configured:
        try:
            current = select_desktop_player()
        except ProviderDependencyError:
            pass
    if termux and current == 'mpvrex':
        current = 'rex'
    # Keep an incompatible saved choice visible so the user can replace it;
    # playback validation will reject it until changed.
    choices = tuple((value, 'VLC' if value == 'vlc' else value) for value in values)
    if current not in values:
        choices = ((current, f"{current} (unsupported)"), *choices)
    return ChoiceSetting(id, "Player", current, choices, on_change,
                         hint="session only; applies on next playback")
