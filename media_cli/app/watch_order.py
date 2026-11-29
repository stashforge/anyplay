"""Read-only watch-order view, returning to the originating title details."""
from copy import deepcopy
from dataclasses import replace
import logging

from ..services.watch_order import WatchOrderError, fetch_order, order_lines, entry_metadata


def entry_show(entry):
    return {'name': entry.title, 'englishName': entry.alternate_title,
            'malId': entry.mal_id, 'aniListId': entry.anilist_id,
            'thumbnail': entry.cover, 'type': entry.format, 'score': entry.score,
            'episodeCount': entry.episode_count, 'durationMinutes': entry.duration_minutes}


def load_entry_info(entry):
    """Public metadata only; opening Info never writes tracking or provider matches."""
    from ..core.franchise_metadata import _cached
    from ..core.anilist import fetch_anilist_by_ids
    from ..services.tenrai import fetch_titles
    pairs = [('al', str(entry.anilist_id))] if entry.anilist_id else [('mal', str(entry.mal_id))]
    rows = []
    try:
        rows = _cached('anilist', pairs, lambda _: fetch_anilist_by_ids(
            '', anilist_ids=[entry.anilist_id] if entry.anilist_id else [],
            mal_ids=[] if entry.anilist_id else [entry.mal_id], raise_errors=True))
    except Exception as exc:
        logging.getLogger(__name__).debug('Watch-order AniList info lookup failed: %s', exc)
    from ..domain.matching import tracker_id_contradiction
    rows = [row for row in rows if not tracker_id_contradiction(entry_show(entry), row)]
    if not rows:
        rows = _cached('tenrai', [('mal', str(entry.mal_id))], lambda _: fetch_titles([entry.mal_id]))
    show = entry_show(entry)
    if rows:
        if not tracker_id_contradiction(show, rows[0]):
            show.update({key: value for key, value in rows[0].items() if value is not None and (key != 'thumbnail' or value)})
    show['_enrichment_attempted'] = True
    return show


def build_order_view(order):
    from ..ui.view_model import ViewSpec, ViewItem, ViewAction, DetailLines, Content, Blank, ImageSpec
    from ..ui.help import picker_help
    items = tuple(ViewItem(
        f'order:{entry.mal_id}', f'{index}. {entry.title}', reference=entry,
        details=DetailLines(Content(entry.title), Content(entry.alternate_title) if entry.alternate_title else Blank,
                            Content(entry_metadata(entry)) if entry_metadata(entry) else Blank),
        image=ImageSpec(f'order:{entry.mal_id}', 'available', entry.cover) if entry.cover else None,
        extra_details=entry.aired,
        footer_context=(f'MAL {entry.mal_id}' + (f'  AniList {entry.anilist_id}' if entry.anilist_id else ''),),
    ) for index, entry in enumerate(order.entries, 1))
    return ViewSpec('watch-order', 'Watch order', items, screen_title='Watch order · release order',
                    screen_badge='Chiaki', context=(order.title,), details=DetailLines(Blank, Blank, Blank),
                    actions=(ViewAction('select', 'Open', ('ENTER', 'RIGHT')),
                             ViewAction('information', 'Info', ('CTRL_O',)),
                             ViewAction('back', 'Back', ('ESC', 'LEFT')),
                             ViewAction('quit', 'Back', ('CTRL_C',))),
                    help=tuple(picker_help('Open selected title', 'Return to title', 'Return to title').items()))


def open_watch_order(flags, ui, show, *, ms=None, cfg=None, args=None, ttype='sub'):
    from .. import app_core
    from ..ui.transition import PreparationCancelled
    snapshot = deepcopy(show)
    provider_id = show.get('_provider') or show.get('provider') or getattr(args, 'provider', None) or (cfg or {}).get('provider')
    if provider_id in ('anilist', 'animethemes'):
        provider_id = getattr(args, '_anilist_stream_provider', None) or (cfg or {}).get('provider')
    def prepare():
        mal = app_core.get_show_mal_id(snapshot)
        if not mal:
            raise WatchOrderError('Watch order needs a verified MAL or AniList match for this title.')
        return fetch_order(mal)
    try:
        order = app_core.with_loading('Loading watch order…', prepare)
    except PreparationCancelled:
        return 'DETAILS'
    except WatchOrderError as exc:
        app_core.set_action_feedback(show, str(exc))
        return 'DETAILS'
    if getattr(flags, 'plain_mode', False):
        print('\n'.join(order_lines(order)))
        return 'DETAILS'
    from ..ui.view_session import ViewSession, ExitSession, ReplaceView
    from ..ui.view_picker import run_view_session
    def handle(event):
        if event.kind in {'back', 'quit'}:
            return ExitSession('back')
        if event.kind == 'action' and event.value == 'information':
            entry = session.item(event.item_id).reference
            from ..ui.info_screen import show_info_screen
            try:
                info = app_core.with_loading('Loading info…', load_entry_info, entry)
                from ..ui import display
                show_info_screen(info, ui=ui, poster_manager=display._poster_manager if getattr(flags, 'show_image', False) else None)
            except PreparationCancelled:
                pass
            except Exception as exc:
                return ReplaceView(session.current.id, session.generation, replace(session.current, message=f'Could not load title information: {exc}'))
        if event.kind == 'select' and ms is not None:
            entry = session.item(event.item_id).reference
            try:
                chosen = open_entry(flags, ui, entry, provider_id, ttype)
            except PreparationCancelled:
                return None
            except WatchOrderError as exc:
                return ReplaceView(session.current.id, session.generation, replace(session.current, message=str(exc)))
            if chosen:
                ui.ui_show_ctx = chosen
                ui.ui_ttype_ctx = ttype
                ms.shows = [chosen]
                ms.show_id = chosen['_id']
                ms.show_title = chosen.get('name') or entry.title
                ms.current_ep = None
                ms.current_ep_index = None
                ms.total_eps = 0
                ms.selected_stream = None
                ms._is_downloads = False
                ms.just_picked_anime = True
                return ExitSession('opened')
        return None
    session = ViewSession(build_order_view(order), handle)
    run_view_session(flags, ui, session, position_key=('watch-order', ','.join(str(entry.mal_id) for entry in order.entries)))
    return 'DETAILS'


def open_entry(flags, ui, entry, provider_id, ttype):
    """Use supported direct IDs; otherwise require verified IDs or a manual choice."""
    from .. import app_core
    from ..services.catalog import get_show_by_id, search_anime
    from ..domain.matching import tracker_id_contradiction
    from .search_results_controller import run_search_results
    reference = entry_show(entry)
    def verified(row):
        return not tracker_id_contradiction(reference, row) and (
            (entry.anilist_id and str(row.get('aniListId') or '') == str(entry.anilist_id)) or
            str(row.get('malId') or row.get('myanimelist_id') or '') == str(entry.mal_id))
    def prepare():
        if provider_id in ('anikoto', 'miruro', 'anipm') and entry.anilist_id:
            direct = get_show_by_id(str(entry.anilist_id), provider_id=provider_id)
            if direct and verified(direct):
                return [direct]
        if provider_id == 'anipm' and not entry.anilist_id:
            direct = get_show_by_id(f'mal-{entry.mal_id}', provider_id=provider_id)
            if direct and verified(direct):
                return [direct]
        rows = search_anime(entry.title, ttype, provider_id=provider_id, raise_errors=True) or []
        if not rows and entry.alternate_title:
            rows = search_anime(entry.alternate_title, ttype, provider_id=provider_id, raise_errors=True) or []
        return rows
    try:
        rows = app_core.with_loading('Finding title…', prepare)
    except Exception as exc:
        from ..ui.transition import PreparationCancelled
        if isinstance(exc, PreparationCancelled):
            raise
        raise WatchOrderError(f'Could not find title: {exc}') from exc
    exact = [row for row in rows if verified(row)]
    if len(exact) == 1:
        return exact[0]
    result = run_search_results(flags, ui, live_fn=None, get_results=lambda: rows,
        get_loading=lambda: False, get_error=lambda: '', provider_id=provider_id,
        provider_name=app_core.provider_display_name(provider_id), query=entry.title, ttype=ttype,
        prompt='Choose title', auto_single=False, select=lambda row: True,
        information=lambda row: app_core.make_info_fn(lambda: [row], ui)(0))
    return result.show if result.kind == 'selected' else None
