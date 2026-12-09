import logging

from media_cli.core.anilist import fetch_anilist_by_ids
from media_cli.core.storage import get_source_anilist_matches, save_source_anilist_matches
from media_cli.domain.titles import title_provider_key
from media_cli.state.preferences import _provider_title_key
from media_cli.domain.matching import anilist_match_contradiction, choose_confident_match, reset_title_cache
from media_cli.domain.metadata import provider_status_is_authoritative, title_metadata_complete


def _merge_anilist_into_provider(provider_show, anilist_show):
    """
    Merges AniList metadata into a provider show in a strictly additive manner.
    It will not overwrite fields that the provider already populated,
    unless they are empty or 'Unknown'.
    """
    # Essential tracking fields
    provider_show["_allanime_name"] = provider_show.get("name")
    # Tracker normalizers identify languages explicitly; never relabel generic name.
    for field, alias in (("romajiName", "_display_name"), ("englishName", "_display_english_name")):
        if anilist_show.get(field):
            provider_show[alias] = anilist_show[field]
    for field in ("_anilist_list", "_anilist_progress", "_anilist_score"):
        if field in anilist_show:
            provider_show[field] = anilist_show[field]

    match_source = provider_show.get("_match_source") or "fuzzy"
    provider_show["anilistMatch"] = {
        "id": anilist_show.get("_id"),
        "idMal": anilist_show.get("malId"),
        "source": match_source,
    }
    if anilist_show.get("_id"):
        provider_show["aniListId"] = str(anilist_show.get("_id"))
    if anilist_show.get("malId"):
        provider_show["malId"] = int(anilist_show["malId"])

    if anilist_show.get("_next_airing_ep"):
        provider_show["_next_airing_ep"] = anilist_show["_next_airing_ep"]
        provider_show["_next_airing_time"] = anilist_show["_next_airing_time"]
        provider_show["_next_airing_at"] = anilist_show.get("_next_airing_at")

    if "relations" in anilist_show:
        provider_show["relations"] = anilist_show["relations"]

    # Additive metadata merging
    for field in ("thumbnail", "score", "genres", "episodeCount", "airedStart",
                  "airedEnd", "season", "status", "type", "format", "description", "durationMinutes", "studios", "sourceMaterial"):
        provider_val = provider_show.get(field)
        al_val = anilist_show.get(field)
        if (not provider_val or provider_val == "Unknown" or provider_val == []) and al_val:
            provider_show[field] = al_val

    # Keep provider date components, filling missing precision from the matched title.
    from ..domain.metadata import merge_date_precision
    for field in ('airedStart', 'airedEnd'):
        if anilist_show.get(field):
            provider_show[field] = merge_date_precision(provider_show.get(field), anilist_show[field])
    for field in ('romajiName', 'englishName', 'nativeName'):
        if not provider_show.get(field) and anilist_show.get(field):
            provider_show[field] = anilist_show[field]

    if isinstance(provider_show.get('season'), dict) and isinstance(anilist_show.get('season'), dict):
        for key, value in anilist_show['season'].items():
            if value and not provider_show['season'].get(key):
                provider_show['season'][key] = value

    if anilist_show.get("status"):
        provider_show["_anilist_status"] = anilist_show["status"]
        if anilist_show["status"] == "FINISHED" and not provider_status_is_authoritative(provider_show):
            provider_show["status"] = "FINISHED"
    if any(term in str(provider_show.get("status") or "").upper() for term in ("FINISHED", "COMPLETED", "ENDED")):
        provider_show["status"] = "FINISHED"

    # Advanced Alt-Title logic (swapping english/romaji based on provider's primary name)
    main_name = provider_show.get("_display_name")

    al_romaji = anilist_show.get("romajiName")
    al_english = anilist_show.get("englishName")

    alt_names = []
    if main_name == al_romaji and al_english:
        alt_names = [al_english]
    elif main_name == al_english and al_romaji:
        alt_names = [al_romaji]

    if not alt_names:
        alt_names = list(anilist_show.get("altNames") or [])

    provider_val = provider_show.get("altNames")
    if (not provider_val or provider_val == []) and alt_names:
        provider_show["altNames"] = alt_names

    loaded = set(provider_show.get("_metadata_fields_loaded") or ())
    loaded.update(field for field in ("description", "genres") if field in anilist_show)
    provider_show["_metadata_fields_loaded"] = tuple(sorted(loaded))

    return provider_show

def _provider_tracker_ids(show):
    """Explicit tracker IDs only; never treat a provider-local ID as a tracker ID."""
    def positive(value):
        text = str(value or '')
        return text if text.isdecimal() and int(text) > 0 else None
    return (positive(show.get('aniListId') or show.get('_anilist_id')),
            positive(show.get('malId') or show.get('myanimelist_id')))


def _needs_search_metadata(show, include_relations=False):
    relations = show.get('relations')
    has_relations = isinstance(relations, dict) and isinstance(relations.get('edges'), (list, tuple))
    return not title_metadata_complete(show) or (include_relations and not has_relations)


def enrich_provider_results_fast(results, fuzzy_anilist_results=None, *, include_relations=False):
    """
    Fast in-memory matching pass. Matches provider results against the AniList search results
    already in RAM without making any extra network calls.
    Returns (results, unmatched_shows_with_ids).
    """
    if not results:
        return results, []

    reset_title_cache()

    al_shows = fuzzy_anilist_results or []
    by_anilist_id = {str(m["_id"]): m for m in al_shows if m.get("_id")}
    by_mal_id = {str(m["malId"]): m for m in al_shows if m.get("malId")}

    stored_lookup = {}
    if al_shows:
        sources = [s for s in results if s.get("_id")]
        if sources:
            stored_lookup = get_source_anilist_matches(sources)

    unmatched_shows_with_ids = []
    to_save = []
    for s in results:
        stored = stored_lookup.get(
            _provider_title_key(str(s.get("_id")), title_provider_key(s))
        ) or {}
        stored_id = str(stored.get("_id") or "")
        manual = stored_id and stored.get("match_source") == "manual"
        matched = None
        match_source = ""

        if manual:
            # Do not replace an explicit choice merely because it is absent
            # from this search result batch. A later explicit lookup can load it.
            matched = by_anilist_id.get(stored_id)
            if not matched:
                continue
            match_source = "manual"
        else:
            al_id = str(s.get("aniListId") or s.get("_anilist_id") or "")
            mal_id = str(s.get("malId") or s.get("myanimelist_id") or "")
            direct = by_anilist_id.get(al_id) or by_mal_id.get(mal_id)
            if direct and not anilist_match_contradiction(s, direct):
                matched, match_source = direct, "id"

            if not matched and not title_metadata_complete(s) and al_shows:
                saved = by_anilist_id.get(stored_id)
                if saved and not anilist_match_contradiction(s, saved):
                    matched, match_source = saved, "stored"
                else:
                    compatible = [c for c in al_shows if not anilist_match_contradiction(s, c)]
                    matched = choose_confident_match(s, compatible)
                    if matched:
                        match_source = "fuzzy"

        if matched:
            s["_match_source"] = match_source
            to_save.append((s, matched))
            _merge_anilist_into_provider(s, matched)
        elif _needs_search_metadata(s, include_relations) and any(_provider_tracker_ids(s)):
            unmatched_shows_with_ids.append(s)

    if to_save:
        save_source_anilist_matches(to_save)

    return results, unmatched_shows_with_ids


def enrich_provider_results_background(unmatched_shows, token="", on_updated_callback=None, *, include_relations=False):
    """
    Background worker that quietly backfills AniList metadata for shows whose IDs
    were not present in the initial query results.
    """
    unmatched_shows = [show for show in (unmatched_shows or ()) if _needs_search_metadata(show, include_relations)]
    if not unmatched_shows:
        return

    identities = [_provider_tracker_ids(show) for show in unmatched_shows]
    al_ids = list(dict.fromkeys(al for al, mal in identities if al))
    mal_ids = list(dict.fromkeys(mal for al, mal in identities if mal and not al))

    if not al_ids and not mal_ids:
        return

    try:
        mal_matches = []
        if include_relations:
            from .franchise_metadata import fetch_parallel_metadata
            all_mal_ids = list(dict.fromkeys(mal for al, mal in identities if mal))
            exact_matches, mal_matches = fetch_parallel_metadata(al_ids, mal_ids, all_mal_ids, token, fetch_anilist_by_ids)
        else:
            exact_matches = fetch_anilist_by_ids(token or "", anilist_ids=al_ids, mal_ids=mal_ids)
        if not exact_matches and not mal_matches:
            return

        by_al = {str(m["_id"]): m for m in exact_matches if m.get("_id")}
        by_mal = {str(m["malId"]): m for m in exact_matches if m.get("malId")}
        mal_titles = {str(m["malId"]): m for m in mal_matches if m.get("malId")}

        to_save = []
        updated = False
        for s in unmatched_shows:
            matched = None
            al_id, mal_id = _provider_tracker_ids(s)
            if al_id:
                matched = by_al.get(al_id)
            elif mal_id:
                matched = by_mal.get(mal_id)

            if matched and not anilist_match_contradiction(s, matched):
                s["_match_source"] = "id"
                to_save.append((s, matched))
                _merge_anilist_into_provider(s, matched)
                # Reuse the parallel MAL response for names absent from AniList.
                fallback = mal_titles.get(str(s.get('malId') or mal_id)) or {}
                for field in ('englishName', 'romajiName', 'nativeName'):
                    if not s.get(field) and fallback.get(field):
                        s[field] = fallback[field]
                updated = True
            elif not matched and include_relations and mal_id:
                fallback = next((row for row in mal_matches if str(row.get('malId')) == mal_id), None)
                if fallback:
                    # MAL identity stays MAL: never manufacture an AniList match or progress.
                    for field in ('relations', 'airedStart', 'description', 'genres', 'episodeCount',
                                  'englishName', 'nativeName', 'type', 'score', 'airedEnd', 'durationMinutes', 'studios', 'sourceMaterial', 'season'):
                        if fallback.get(field) and not s.get(field):
                            s[field] = fallback[field]
                    s['_franchise_source'] = 'tenrai'
                    updated = True

        if to_save:
            save_source_anilist_matches(to_save)

        if updated and on_updated_callback:
            on_updated_callback()
    except Exception as e:
        logging.getLogger(__name__).debug(f"Background AniList enrich error: {e}")


def _persist_enrichment_state(show: dict):
    """Persist enrichment attempts and known field coverage to history."""
    if not show:
        return
    # Try multiple ID fields for matching
    show_id = str(show.get("_id") or show.get("_provider_id") or show.get("id") or "")
    if not show_id:
        return
    try:
        from ..core.storage import patch_history_entry_show
        patch_history_entry_show(
            show_id, None, show,
            fields=("_title_enriched", "_enrichment_attempted", "_metadata_fields_loaded"),
        )
    except Exception as e:
        from ..core.reporting import debug_warn
        debug_warn(f"Failed to persist enrichment state for {show_id}", e)


def enrich_provider_results(results, token, fuzzy_anilist_results=None):
    """
    Legacy sync wrapper. Performs fast in-memory enrichment first, and fetches any missing
    IDs synchronously if requested.
    """
    enriched, unmatched = enrich_provider_results_fast(results, fuzzy_anilist_results)
    if unmatched:
        enrich_provider_results_background(unmatched, token=token)
    return enriched


def enrich_show_if_missing(show: dict) -> bool:
    if not show or not isinstance(show, dict):
        return False

    has_desc = bool(show.get("description"))
    has_genres = bool(show.get("genres"))
    has_al = bool(show.get("aniListId") or show.get("anilistMatch"))

    if title_metadata_complete(show):
        already_recorded = show.get("_title_enriched") and show.get("_enrichment_attempted")
        show["_title_enriched"] = True
        show["_enrichment_attempted"] = True
        # Persist the enriched state to history
        if not already_recorded:
            _persist_enrichment_state(show)
        return False

    # Don't re-attempt enrichment if we already tried and failed (no data to show for it)
    if show.get("_enrichment_attempted") and not (has_desc and has_genres and has_al):
        return False

    if show.get("_enrichment_in_progress"):
        return False

    show["_enrichment_in_progress"] = True
    show["_enrichment_attempted"] = True
    _persist_enrichment_state(show)
    updated = False

    try:
        from ..core.anilist import search_anilist
        from ..core.reporting import debug_warn
        from ..core.storage import load_config
        from ..domain.matching import choose_confident_match
        from ..providers import get_provider
        from ..providers.shared.models import title_provider_id, title_provider_key
        from ..services.http import request_json as _req

        show_id = title_provider_id(show)
        pkey = title_provider_key(show)

        # 1. Provider title fetch (if provider implements get_title)
        if show_id and pkey:
            try:
                provider = get_provider(pkey, _req)
                get_title_fn = getattr(provider, "get_title", None)
                if get_title_fn:
                    title_data = get_title_fn(show_id)
                    if title_data and isinstance(title_data, dict):
                        for k, v in title_data.items():
                            if k == "_metadata_fields_loaded":
                                loaded = tuple(sorted(set(show.get(k) or ()) | set(v or ())))
                                if show.get(k) != loaded:
                                    show[k] = loaded
                                    updated = True
                            elif k in ("status", "episodeCount", "_next_airing_ep", "_next_airing_at", "_next_airing_time", "aniListId", "malId", "format", "score") and v:
                                if show.get(k) != v:
                                    show[k] = v
                                    updated = True
                            elif v and not show.get(k):
                                show[k] = v
                                updated = True
                            elif k == "availableEpisodes" and isinstance(v, dict):
                                show.setdefault(k, {})
                                for ep_k, ep_v in v.items():
                                    if ep_v > show[k].get(ep_k, 0):
                                        show[k][ep_k] = ep_v
                                        updated = True
            except Exception as e:
                debug_warn("Provider get_title enrichment failed", e)

        # 2. Direct AniList ID lookup
        al_id = show.get("aniListId")
        if not al_id and show_id and str(show_id).isdigit() and pkey in ("anikoto", "miruro"):
            al_id = str(show_id)
        mal_id = show.get("malId")

        token = ""
        try:
            token = load_config().get("anilist_token") or ""
        except Exception:
            pass

        if (al_id or mal_id) and not title_metadata_complete(show):
            try:
                al_ids = [int(al_id)] if al_id else None
                mal_ids = [int(mal_id)] if mal_id else None
                al_data = fetch_anilist_by_ids(token, anilist_ids=al_ids, mal_ids=mal_ids)
                if al_data:
                    _merge_anilist_into_provider(show, al_data[0])
                    updated = True
            except Exception as e:
                debug_warn("AniList ID enrichment failed", e)

        # 3. Fallback AniList search if description or ID is still missing
        if not title_metadata_complete(show) and (
            not show.get("description") or not (show.get("aniListId") or show.get("anilistMatch"))
        ):
            titles_to_try = []
            for t in (
                show.get("name"),
                show.get("englishName"),
                show.get("romajiName"),
                title_data.get("name") if 'title_data' in locals() and title_data else None,
                show.get("name", "").replace("-", "") if "-" in show.get("name", "") else None,
            ):
                if t and t not in titles_to_try:
                    titles_to_try.append(t)

            for title_name in titles_to_try:
                try:
                    candidates = search_anilist(token, title_name)
                    if not candidates:
                        import re
                        clean_name = re.sub(r'\s*[\(\[]\s*\d{4}\s*[\)\]]', '', title_name).strip()
                        if clean_name and clean_name != title_name:
                            candidates = search_anilist(token, clean_name)
                    if candidates:
                        best = choose_confident_match(show, candidates)
                        if best is None:
                            continue
                        _merge_anilist_into_provider(show, best)
                        updated = True
                        break
                except Exception as e:
                    debug_warn("AniList fallback title search failed", e)

        # 4. Cache poster image to disk
        thumb_url = show.get("thumbnail")
        if thumb_url and thumb_url.startswith("http"):
            try:
                import hashlib
                import os

                from ..core.storage import cover_cache_dir
                from ..ui.covers import enforce_cache_limits, fetch_cover_bytes
                w_dir = cover_cache_dir()
                os.makedirs(w_dir, exist_ok=True)
                out_path = os.path.join(w_dir, f"{hashlib.sha256(thumb_url.encode('utf-8')).hexdigest()[:32]}.jpg")
                if not os.path.exists(out_path):
                    img_data = fetch_cover_bytes(thumb_url)
                    if img_data:
                        with open(out_path, "wb") as f:
                            f.write(img_data)
                        enforce_cache_limits(w_dir)
            except Exception:
                pass

        # 5. Persist to history.json if this show is present in history
        # Only mark as enriched if we actually got useful data
        if title_metadata_complete(show):
            show["_title_enriched"] = True

        if show_id:
            try:
                from ..core.storage import patch_history_entry_show
                patch_history_entry_show(
                    show_id, None, show,
                    fields=(
                        "description", "genres", "banner", "format", "type", "score",
                        "status", "season", "airedStart", "airedEnd", "durationMinutes", "studios", "sourceMaterial", "thumbnail",
                        "englishName", "romajiName", "nativeName", "altNames", "preferredAltName", "aniListId", "malId",
                        "anilistMatch", "_next_airing_ep", "_next_airing_at", "_next_airing_time",
                        "_anilist_score", "_title_enriched", "_enrichment_attempted",
                        "_metadata_fields_loaded",
                    ),
                )
            except Exception as e:
                debug_warn("Failed to persist enriched show to history", e)

        if updated:
            try:
                from ..ui.info_panel import invalidate_panel_cache
                invalidate_panel_cache()
            except Exception:
                pass

        return updated
    finally:
        show.pop("_enrichment_in_progress", None)
