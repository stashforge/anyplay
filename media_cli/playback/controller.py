"""Stable desktop controller identity across session player changes."""
from .mpv import MpvIpc
from .vlc import VlcPlayer


class DesktopController:
    def __init__(self, redraw_callback=None):
        object.__setattr__(self, '_players', {'mpv': MpvIpc(redraw_callback), 'vlc': VlcPlayer(redraw_callback)})
        object.__setattr__(self, '_name', 'mpv')

    @property
    def active(self):
        return self._players[self._name]

    def select(self, name):
        previous = self.active
        if name != self._name:
            previous.quit()
            target = self._players[name]
            for field in ('playback_menu', 'fullscreen_override', 'audio_only', 'repeat_control',
                          'prefetched_ep', 'prefetched_stream', 'prefetched_res'):
                setattr(target, field, getattr(previous, field))
            object.__setattr__(self, '_name', name)
        return self.active

    def __getattr__(self, name):
        return getattr(self.active, name)

    def __setattr__(self, name, value):
        setattr(self.active, name, value)

    def quit(self):
        for player in self._players.values():
            player.quit()
