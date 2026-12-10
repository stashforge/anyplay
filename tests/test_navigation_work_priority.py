"""Held movement paints focus before accepting expensive background refreshes."""
from types import SimpleNamespace

import pytest

from media_cli.ui import action_picker as picker


@pytest.mark.parametrize('cover', [False, True])
def test_loading_spinner_animates_during_held_arrows_without_refresh_poll(monkeypatch, cover):
    import time

    from media_cli.core.terminal import strip_ansi
    from media_cli.ui import display, spinner
    from media_cli.ui.footer import FooterStatus, StatusKind
    from media_cli.ui.poster import PosterManager
    from media_cli.ui.view_model import Blank, DetailLines, ImageSpec, ViewItem, ViewSpec
    from media_cli.ui.view_presentation import ViewPresentation
    from media_cli.ui.view_session import ViewSession

    now = [0.0]
    frames = ['SPIN-A', 'SPIN-B', 'SPIN-C']
    monkeypatch.setattr(display, '_spinner_style', frames)
    monkeypatch.setattr(spinner, 'time', SimpleNamespace(time=lambda: now[0]))
    monkeypatch.setattr(picker, 'time', SimpleNamespace(monotonic=lambda: now[0], perf_counter=time.perf_counter))
    status = FooterStatus('Loading episodes', StatusKind.LOADING, frames[0])
    view = ViewSpec('spinner', 'Spinner', tuple(ViewItem(str(i), str(i), details=Blank) for i in range(3)),
                    details=DetailLines(Blank, Blank, Blank), footer_statuses=(status,),
                    image=ImageSpec('cover', 'available', 'https://example.test/cover.png') if cover else None)
    session = ViewSession(view)
    manager = PosterManager(enabled=lambda: cover, cache_dir=lambda: '', hovered_show_id=lambda: None,
                            request_redraw=lambda: None, loading_frame=lambda: frames[0])
    monkeypatch.setattr(manager, 'get', lambda show: '')
    monkeypatch.setattr(manager, 'footer_status', lambda *args, **kwargs: None)
    presentation = ViewPresentation(session, manager)
    polls, painted = [], []
    def run(render, key, **kwargs):
        render(65, 32, 0)
        for i in range(1, 4):
            now[0] = i * .1
            key('DOWN')
            frame = render(65, 32, 0)
            painted.append(strip_ansi(frame.lines[-1]))
        assert len(polls) == 1
        assert all('Loading episodes' in line for line in painted)
        assert len(set(painted)) == 3
        assert session.current.footer_statuses == (status,)
        return -5
    monkeypatch.setattr(picker, 'run_framed_screen', run)
    picker.action_picker(SimpleNamespace(), SimpleNamespace(), 'Spinner', ['0', '1', '2'],
        presentation=dict(info_fn=lambda index, width: (), status_from_header=True),
        header_fn=lambda index: presentation.details(str(index), 65, status_only=True),
        live_fn=lambda query: polls.append(query))


def test_held_arrows_defer_refresh_until_pause_and_other_input_resumes_it(monkeypatch):
    import time
    now = [1.0]
    monkeypatch.setattr(picker, 'time', SimpleNamespace(monotonic=lambda: now[0], perf_counter=time.perf_counter))
    polls = []
    pending = [False]
    def run(render, key, **kwargs):
        render(65, 32, 0)
        assert len(polls) == 1
        for i in range(8):
            now[0] += .04
            key('DOWN')
            render(65, 32, 0)
        assert len(polls) == 1
        now[0] += .2
        render(65, 32, .2)
        assert len(polls) == 2
        key('DOWN')
        key('/')
        render(65, 32, 0)
        assert len(polls) == 3
        pending[0] = True
        key('DOWN')
        render(65, 32, 0)
        assert len(polls) == 4
        return -5
    monkeypatch.setattr(picker, 'run_framed_screen', run)
    result = picker.action_picker(SimpleNamespace(), SimpleNamespace(), 'Menu', ['One', 'Two', 'Three'],
        presentation=dict(info_fn=lambda index, width: ()), header_fn=lambda index: '',
        live_fn=lambda query: polls.append(query), input_pending_fn=lambda: pending[0])
    assert result == -5


def test_actions_inheriting_same_anime_share_summary_but_real_changes_repaint(monkeypatch):
    from media_cli.app.details_menu_view import DetailsMenuOption, build_details_menu_view
    from media_cli.state.theme import MINT_SCREEN_THEME
    from media_cli.ui import compact_header, session_screen
    from media_cli.ui.view_presentation import ViewPresentation
    from media_cli.ui.view_session import ReplaceView, ViewSession

    show = dict(_id='shared-panel', name='Title', availableEpisodes={'sub': 3}, episodeCount=12)
    options = (DetailsMenuOption('REPLAY', 'Replay'), DetailsMenuOption('EPISODES', 'Episodes'))
    def view():
        return build_details_menu_view(show, options, view_id='details:shared-panel', image_key='shared', ttype='sub')
    session = ViewSession(view())
    presentation = ViewPresentation(session, SimpleNamespace(enabled=lambda: False), theme=MINT_SCREEN_THEME)
    calls = []
    original = compact_header.render_summary
    def render(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)
    monkeypatch.setattr(compact_header, 'render_summary', render)
    def action_picker(*args, presentation, **kwargs):
        info = presentation['info_fn']
        first = info(0, 65)
        assert info(1, 65) is first
        assert len(calls) == 1
        info(1, 40)
        assert len(calls) == 2
        show['availableEpisodes']['sub'] = 4
        session.apply(ReplaceView(session.current.id, session.generation, view()))
        updated = info(1, 65)
        assert updated != first and len(calls) == 3
        assert info(0, 65) is updated
    monkeypatch.setattr(session_screen, 'action_picker', action_picker)
    session_screen.session_screen_picker(SimpleNamespace(show_image=False), SimpleNamespace(), 'Menu', [],
                                        session=session, view_presentation=presentation)
