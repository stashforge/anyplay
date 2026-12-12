"""Watch-history formatting and filtering."""

import time

from .episodes import clean_episode_identifier, episode_id_at, episode_index_for_id, explicit_episode_number
from .metadata import positive_int, provider_status_is_authoritative
from .titles import get_show_display_title


def format_relative_time(timestamp, now=None):
    try:
        if not timestamp:
            return ""
        seconds = int((time.time() if now is None else now) - float(timestamp))
        if seconds < 60:
            return "just now"
        if seconds < 3600:
            return f"{seconds // 60}m ago"
        if seconds < 86400:
            return f"{seconds // 3600}h ago"
        if seconds < 604800:
            return f"{seconds // 86400}d ago"
        return f"{seconds // 604800}w ago"
    except Exception:
        return ""


def _episode_ids_for_translation(show, translation_type):
    if not show:
        return []
    stored_type = show.get("_episode_ids_ttype")
    if stored_type and stored_type != translation_type:
        return []
    return show.get("_episode_ids") or []

def local_progress(entries, show, translation_type="sub"):
    if not show:
        return None

    def numeric_identifier(value):
        cleaned = clean_episode_identifier(str(value))
        return cleaned if cleaned and cleaned.replace(".", "", 1).isdigit() else None

    from .matching import is_same_show
    target_entry = None
    fallback_entry = None
    for entry in entries:
        entry_show = entry.get("show", {})
        if not is_same_show(entry_show, show):
            continue

        if entry.get("translation_type", "sub") == translation_type:
            target_entry = entry
            break
        elif fallback_entry is None:
            fallback_entry = entry
    if target_entry is None:
        target_entry = fallback_entry
    if not target_entry:
        return None
    episode_id = target_entry.get("episode", 0)
    if str(episode_id) in ("0", "0.0"):
        return 0
    episode_ids = (
        _episode_ids_for_translation(show, translation_type)
        or _episode_ids_for_translation(target_entry.get("show", {}), translation_type)
        or []
    )
    labels = (
        show.get("_episode_labels")
        or target_entry.get("show", {}).get("_episode_labels")
        or {}
    )
    if episode_ids:
        if labels and str(episode_id) in labels:
            clean_lbl = numeric_identifier(labels[str(episode_id)])
            if clean_lbl is not None:
                return clean_lbl

        clean_eid = numeric_identifier(episode_id)
        if clean_eid is not None and not str(episode_id).startswith(("http://", "https://", "/")):
            return clean_eid

        index = episode_index_for_id(
            [str(episode) for episode in episode_ids],
            episode_id,
            labels=labels,
        )
        if index is not None:
            cand_id = episode_ids[index]
            candidate_label = labels.get(str(cand_id))
            if candidate_label:
                clean_lbl = numeric_identifier(candidate_label)
                if clean_lbl is not None:
                    return clean_lbl
            else:
                # Partial catalogues may start at episode 12, not episode 1.
                clean_id = (
                    explicit_episode_number(str(cand_id))
                    if str(cand_id).startswith(("http://", "https://", "/"))
                    else numeric_identifier(cand_id)
                )
                if clean_id is not None:
                    return clean_id
            # Movie/OVA/named labels remain presentation data, not progress.
            return index + 1
        return None
    stored_progress = numeric_identifier(target_entry.get("progress"))
    if stored_progress is not None:
        return int(stored_progress) if stored_progress.isdigit() else stored_progress
    try:
        return max(0, int(float(str(episode_id))))
    except (TypeError, ValueError):
        return None
    return None



def playback_episode(
        entry,
        *,
        translation_type=None,
        episode_ids,
        resume_time):
    show = entry.get("show", {})
    show_id = show.get("_id")
    history_episode = entry.get("episode", 1)
    (
        translation_type
        or entry.get("translation_type", "sub")
    )
    if episode_ids:
        if str(history_episode) in ("0", "0.0"):
            return episode_id_at(episode_ids, 0)
        history_index = episode_index_for_id(
            episode_ids,
            history_episode,
            labels=show.get("_episode_labels"),
        )
        if history_index is None:
            import decimal
            try:
                hist_num = decimal.Decimal(str(history_episode))
                for idx, eid in enumerate(episode_ids):
                    try:
                        if decimal.Decimal(str(eid)) == hist_num:
                            history_index = idx
                            break
                    except decimal.InvalidOperation:
                        continue
            except decimal.InvalidOperation:
                pass
        if history_index is None:
            return episode_id_at(episode_ids, 0)
        if show_id and resume_time(show_id, history_episode) > 0:
            return episode_id_at(episode_ids, history_index)
        return episode_id_at(
            episode_ids,
            min(history_index + 1, len(episode_ids) - 1),
        )

    try:
        history_episode = max(1, int(float(str(history_episode))))
    except (TypeError, ValueError):
        history_episode = 1
    if show_id and resume_time(show_id, history_episode) > 0:
        return history_episode
    return history_episode + 1

def history_entry_progress(
        entry,
        *,
        prepare_display_state=None,
        get_local_progress=None):
    show = entry.get("show", {})
    translation_type = entry.get("translation_type", "sub")
    resolved_progress = local_progress((entry,), show, translation_type)
    if "_local_progress" not in show:
        show["_local_progress"] = resolved_progress if resolved_progress is not None else entry.get("episode", 0)
    if "_local_episode_label" not in show:
        show["_local_episode_label"] = entry.get("episode", 0)
    if callable(prepare_display_state):
        prepare_display_state(show, translation_type)
    label = "LOCAL"
    raw_val = resolved_progress if resolved_progress is not None else entry.get("episode")
    from .episodes import clean_episode_identifier
    progress_val = clean_episode_identifier(raw_val) if raw_val else "0"

    import decimal
    try:
        progress_num = decimal.Decimal(str(progress_val))
    except decimal.InvalidOperation:
        progress_val = "0"
        progress_num = decimal.Decimal(0)

    available = history_available_episode_count(entry)
    full = history_full_episode_count(entry)

    total = full or available

    if total is not None:
        try:
            total_dec = decimal.Decimal(str(total))
            if progress_num > total_dec:
                total = progress_val
        except decimal.InvalidOperation:
            pass

    return label, progress_val, total


def format_history_entry(
        entry,
        *,
        prepare_display_state=None,
        get_local_progress=None,
        now=None):
    show = entry.get("show", {})
    translation_type = entry.get("translation_type", "sub")
    name = get_show_display_title(show, "?")

    suffix = f" ({translation_type})" if translation_type != "sub" else ""
    return f"{name}{suffix}"


def history_provider_is_completed(show):
    if provider_status_is_authoritative(show):
        status = str(show.get("status") or "").upper()
        return any(term in status for term in ("COMPLETED", "FINISHED", "ENDED"))
    al_status = str(show.get("_anilist_status") or "").upper()
    if any(term in al_status for term in ("COMPLETED", "FINISHED", "ENDED")):
        return True
    status = str(show.get("status") or "").upper()
    if any(term in status for term in ("COMPLETED", "FINISHED", "ENDED")):
        return True
    return False


def history_can_skip_finished_provider_refresh(show, *, require_genres=False):
    if provider_status_is_authoritative(show):
        return False
    status = str((show or {}).get("status") or "").upper()
    if not any(term in status for term in ("FINISHED", "COMPLETED", "ENDED")):
        return False
    if not ((show or {}).get("episodeCount") and (show or {}).get("description")):
        return False
    if require_genres and not (show or {}).get("genres"):
        return False
    return True


HISTORY_REFRESH_COOLDOWN_SECONDS = 60 * 60


def configure_history_refresh(config):
    """One cadence for every automatic history checker in this process."""
    from ..state.config import normalize_config
    value = normalize_config(config)['history_refresh_minutes']
    global HISTORY_REFRESH_COOLDOWN_SECONDS
    HISTORY_REFRESH_COOLDOWN_SECONDS = value * 60


def history_refresh_last_checked_at(show):
    show = show or {}
    values = []
    for key in (
        "_provider_catalog_attempted_at",
        "_provider_catalog_failed_at",
        "_anilist_airing_attempted_at",
        "_provider_catalog_checked_at",
        "_anilist_airing_checked_at",
        "_allanime_checked_at",
    ):
        try:
            value = int(float(show.get(key) or 0))
        except (TypeError, ValueError, OverflowError):
            value = 0
        if value > 0:
            values.append(value)
    return max(values) if values else 0


def history_entry_refresh_is_stale(
    entry,
    *,
    now=None,
    cooldown=None,
):
    now = int(time.time() if now is None else now)
    return now >= history_entry_refresh_due_at(entry, now=now, cooldown=cooldown)


def history_entry_refresh_due_at(entry, *, now=None, cooldown=None):
    """Derive a restart-safe due time from persisted attempts and known airing.

    An explicit cooldown retains the caller's exact interval. Scheduled future
    releases need at most a daily schedule check, or a check when release is due.
    Estimates affect queue order only; they must never suppress a real check.
    """
    now = int(time.time() if now is None else now)
    show = (entry or {}).get("show") or {}
    checked = history_refresh_last_checked_at(show)
    if checked <= 0 or checked > now:
        return 0
    interval = HISTORY_REFRESH_COOLDOWN_SECONDS if cooldown is None else int(cooldown)
    normal = checked + interval
    release = _history_known_release_at(show)
    if cooldown is None and release and release > now and not show.get("_provider_catalog_failed_at"):
        return max(normal, min(release, checked + max(interval, 86400)))
    return normal


def _history_known_release_at(show):
    import math
    from .metadata import resolved_media_status
    if resolved_media_status(show) in {"FINISHED", "CANCELLED"}:
        return None
    try:
        value = float(show.get("_next_airing_at") or 0)
        return value if math.isfinite(value) and value > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def history_refresh_priority(entry, *, now=None):
    """Overdue known/estimated dates, unknown schedules, then future releases.

    Oldest actual check breaks ties; sorting a copy never reorders the UI list.
    """
    from datetime import datetime
    from .release_prediction import predict_next_release

    now = int(time.time() if now is None else now)
    show = (entry or {}).get("show") or {}
    release = _history_known_release_at(show)
    if release:
        rank = 0 if release <= now else 2
        release_key = release
    else:
        today = datetime.fromtimestamp(now).date()
        estimate = predict_next_release(show, entry.get("translation_type", "sub"), today=today)
        rank = (0 if estimate.day <= today else 2) if estimate else 1
        release_key = estimate.day.toordinal() if estimate else 0
    checked = min(history_refresh_last_checked_at(show), now)
    return rank, checked, release_key


def history_entry_supports_background_refresh(entry):
    """Torrent inventories are immutable; resolve them only when explicitly needed."""
    from .titles import title_provider_key

    show = (entry or {}).get("show", {})
    return title_provider_key(show).casefold() != "torrent" and not show.get("_torrent")


def history_entry_should_auto_refresh(
    entry,
    *,
    now=None,
    cooldown=None,
):
    if not history_entry_supports_background_refresh(entry):
        return False
    show = (entry or {}).get("show", {})
    if not (show.get("_id") or show.get("id")):
        return False
    category = history_entry_category(entry)
    if category not in ("Active", "Up to date"):
        return False
    return history_entry_refresh_is_stale(entry, now=now, cooldown=cooldown)


def history_available_episode_count(entry):
    from media_cli.domain.episodes import highest_episode_number
    show = entry.get("show", {})
    ttype = entry.get("translation_type", "sub")

    if show.get("_episode_ids_ttype") == ttype:
        ep_ids = show.get("_episode_ids") or []
        if ep_ids:
            return highest_episode_number(ep_ids)

    avail = (show.get("availableEpisodes") or {}).get(ttype)
    import decimal
    try:
        if avail is not None:
            avail_dec = decimal.Decimal(str(avail))
            if avail_dec >= 0:
                return int(avail_dec) if avail_dec % 1 == 0 else str(avail_dec)
    except decimal.InvalidOperation:
        pass

    next_episode = positive_int(show.get("_next_airing_ep"))
    if next_episode:
        airing_at = show.get("_next_airing_at")
        try:
            airing_passed = bool(airing_at and float(airing_at) <= time.time())
        except (TypeError, ValueError):
            airing_passed = False
        return next_episode if airing_passed else max(0, next_episode - 1)

    return None

def history_full_episode_count(entry):
    show = entry.get("show", {})
    try:
        count = int(show.get("episodeCount") or show.get("_anilist_episode_count") or 0)
        if count > 0:
            return count
    except (TypeError, ValueError):
        pass
    return history_available_episode_count(entry)

def decimal_progress_at_least(entry, count):
    from decimal import Decimal, InvalidOperation
    try:
        return Decimal(str(history_entry_progress(entry)[1])) >= Decimal(str(count))
    except (InvalidOperation, TypeError, ValueError):
        return False


def history_entry_category(
        entry,
        *,
        prepare_display_state=None,
        get_local_progress=None):
    show = entry.get("show", {})

    _, local_progress, _ = history_entry_progress(
        entry,
        prepare_display_state=prepare_display_state,
        get_local_progress=get_local_progress,
    )

    import decimal
    try:
        local_num = decimal.Decimal(str(local_progress))
    except decimal.InvalidOperation:
        local_num = decimal.Decimal(0)

    available_count = history_available_episode_count(entry)
    full_count = history_full_episode_count(entry)
    provider_completed = history_provider_is_completed(show)

    target_count = full_count if provider_completed else available_count
    try:
        target_dec = decimal.Decimal(str(target_count)) if target_count is not None else None
    except decimal.InvalidOperation:
        target_dec = None

    # Marks acknowledge a confirmed release, not an indefinitely sticky flag.
    event = show.get("_release_notification") or {}
    previous_available = entry.get("release_available")
    try:
        if (previous_available is not None and available_count is not None
                and float(available_count) > float(previous_available)
                and not show.get("_provider_catalog_refresh_error")):
            event = {"previous": float(previous_available), "available": float(available_count),
                     "progress": str(local_num), "translation": entry.get("translation_type", "sub"),
                     "detected_at": int(time.time())}
            show["_release_notification"] = event
    except (TypeError, ValueError):
        pass
    seen = (show.get("_release_seen") or {}).get(entry.get("translation_type", "sub"), 0)
    previous = event.get("previous")
    latest = event.get("available")
    try:
        entry["has_new_release"] = bool(
            event.get("translation") == entry.get("translation_type", "sub")
            and previous is not None and latest is not None
            and 0 <= decimal.Decimal(str(previous)) - decimal.Decimal(str(event.get("progress", local_num))) <= 3
            and local_num < decimal.Decimal(str(latest))
            and decimal.Decimal(str(latest)) > decimal.Decimal(str(seen)))
    except (decimal.InvalidOperation, TypeError, ValueError):
        entry["has_new_release"] = False
    if available_count is not None:
        entry["release_available"] = available_count

    if provider_completed:
        if target_dec is not None and local_num >= target_dec:
            entry["was_caught_up"] = False
            entry["has_new_release"] = False
            return "Completed"
        return "Active"

    if target_dec is not None:
        if local_num < target_dec:
            return "Active"
        entry["was_caught_up"] = True
        entry["has_new_release"] = False
        return "Up to date"

    return "Active"

def filter_history_entries(
        history,
        mode,
        *,
        prepare_display_state=None,
        get_local_progress=None):
    mode = str(mode or "Active").capitalize()
    if mode == "Up To Date":
        mode = "Up to date"
    if mode == "All":
        for entry in history:
            history_entry_category(entry)
        return list(history)

    return [
        entry
        for entry in history
        if history_entry_category(
            entry,
            prepare_display_state=None,
            get_local_progress=None,
        ) == mode
    ]


def playback_ep_from_history_entry(h, ttype=None, *, episode_ids=None, episode_labels=None,
                                   ensure_episode_ids_fn=None, get_resume_time_fn=None):
    show = h.get("show", {})
    tt = ttype or h.get("translation_type", "sub")
    if episode_ids is None:
        if ensure_episode_ids_fn is None:
            from ..services.catalog import ensure_episode_ids as ensure_episode_ids_fn
        episode_ids = ensure_episode_ids_fn(show, tt)
    if get_resume_time_fn is None:
        from ..core.storage import get_resume_time
        from .titles import title_provider_key

        provider = title_provider_key(show)
        get_resume_time_fn = lambda sid, episode: get_resume_time(sid, episode, provider)
    if episode_labels is not None:
        h = {**h, "show": {**show, "_episode_labels": episode_labels}}
    return playback_episode(
        h,
        translation_type=tt,
        episode_ids=episode_ids,
        resume_time=get_resume_time_fn,
    )


def refresh_history_entry_provider_catalog(entry, *, enrich=True):
    """Serialize each provider across the CLI and scheduled worker."""
    import os
    if os.name != "posix":
        return _refresh_history_entry_provider_catalog(entry, enrich=enrich)
    import fcntl
    from pathlib import Path
    from ..state.paths import STATE_DIR
    root = Path(STATE_DIR)
    root.mkdir(parents=True, exist_ok=True)
    from hashlib import sha256
    from .titles import title_provider_key
    provider = title_provider_key((entry or {}).get("show") or {})
    lock_key = sha256(provider.encode("utf-8")).hexdigest()[:24]
    with (root / f"history-provider-refresh-{lock_key}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return _refresh_history_entry_provider_catalog(entry, enrich=enrich)


_METADATA_CHANGE_FIELDS = (
    "name", "englishName", "romajiName", "nativeName", "altNames", "preferredAltName", "description", "genres",
    "status", "_anilist_status", "type", "format", "episodeCount", "availableEpisodes",
    "thumbnail", "banner", "season", "airedStart", "airedEnd", "durationMinutes", "studios", "sourceMaterial", "score", "_anilist_score",
    "_episode_release_observations",
)


def _refresh_history_entry_provider_catalog(entry, *, enrich=True):
    from copy import deepcopy
    show = entry.get("show") or {}
    before = deepcopy({key: show.get(key) for key in _METADATA_CHANGE_FIELDS})
    result = _refresh_history_entry_provider_catalog_impl(entry, enrich=enrich)
    show = entry.get("show") or {}
    after = {key: show.get(key) for key in _METADATA_CHANGE_FIELDS}
    if before != after:
        show["_metadata_updated_at"] = int(time.time())
        return True
    return result


def _refresh_history_entry_provider_catalog_impl(entry, *, enrich=True):
    import time
    from contextlib import contextmanager, nullcontext

    from ..core.reporting import debug_warn
    from ..providers.shared.models import title_provider_key
    from ..services.catalog import (
        _provider_for_title,
        fetch_episode_catalog,
        update_available_count_from_episode_ids,
    )
    from .metadata import apply_provider_metadata_to_history_show

    show = (entry or {}).get("show", {})
    ttype = entry.get("translation_type", "sub")
    show_id = show.get("_id")

    torrent = show.get("_torrent") or {}
    recovered_name = get_show_display_title(show) if torrent else None
    changed = bool(recovered_name and recovered_name != show.get("name"))
    if changed:
        show["name"] = recovered_name
    catalog_succeeded = False
    notification_previous = history_available_episode_count(entry)
    history_entry_category(entry)
    if not show_id:
        return False

    def record_success():
        nonlocal changed, catalog_succeeded
        now = int(time.time())
        show.update(_provider_catalog_attempted_at=now, _provider_catalog_checked_at=now,
                    _provider_catalog_failed_at=0, _provider_catalog_refresh_error="",
                    _episode_catalog_state="loaded")
        show["_episode_catalog_error"] = ""
        changed = catalog_succeeded = True

    def record_failure(error):
        nonlocal changed
        now = int(time.time())
        show.update(_provider_catalog_attempted_at=now, _provider_catalog_failed_at=now,
                    _provider_catalog_refresh_error=str(error))
        changed = True

    @contextmanager
    def _cached_provider_fetch(provider):
        fetch_fn = getattr(provider, "_fetch", None)
        if not callable(fetch_fn):
            yield
            return
        cache = {}

        def cached_fetch(url, *args, **kwargs):
            key = (url, args, tuple(sorted(kwargs.items())))
            try:
                hash(key)
            except TypeError:
                # API providers may pass mutable headers/payloads. This small
                # page cache must never change whether a valid request works.
                return fetch_fn(url, *args, **kwargs)
            if key not in cache:
                cache[key] = fetch_fn(url, *args, **kwargs)
            return cache[key]

        provider._fetch = cached_fetch
        try:
            parsing_cache = getattr(provider, "page_parsing_cache", None)
            with parsing_cache() if callable(parsing_cache) else nullcontext():
                yield
        finally:
            provider._fetch = fetch_fn

    pkey = title_provider_key(show)
    from ..provider_manifest import RETIRED_PROVIDERS
    if pkey in RETIRED_PROVIDERS:
        record_failure("Provider is no longer included; choose another provider.")
        return changed
    try:
        prov = _provider_for_title(show)
        invalidate = getattr(prov, "invalidate_title_cache", None)
        if callable(invalidate):
            invalidate(show_id)
        prov_show = None
        with _cached_provider_fetch(prov):
            if hasattr(prov, "get_title"):
                try:
                    prov_show = prov.get_title(show_id)
                except Exception as e:
                    debug_warn(f"Failed to refresh title metadata for {pkey}", e)

            catalog = prov.episode_catalog(show_id, ttype=ttype)
        if catalog and catalog.get("state") == "loaded":
            if isinstance(prov_show, dict):
                apply_provider_metadata_to_history_show(show, prov_show)
            episode_ids = catalog.get("ids", [])
            labels = catalog.get("labels", {})
            from .episodes import highest_episode_number
            new_avail = highest_episode_number(episode_ids, labels)
            changed = update_available_count_from_episode_ids(
                show, ttype, episode_ids, catalog.get("detail"), labels,
                episodes_map=(catalog.get("episodes_map_by_ttype") or {}).get(ttype, catalog.get("episodes_map") or {}),
                by_number=(catalog.get("by_number_by_ttype") or {}).get(ttype, catalog.get("by_number") or {}),
            ) or changed
            if notification_previous is not None:
                try:
                    if float(new_avail) > float(notification_previous):
                        show["_release_notification"] = {
                            "previous": float(notification_previous), "available": float(new_avail),
                            "detected_at": int(time.time()), "translation": ttype,
                            "progress": history_entry_progress(entry)[1],
                        }
                except (TypeError, ValueError):
                    pass
            record_success()
        else:
            record_failure((catalog or {}).get("error") or "Episode catalogue unavailable")
        if "aniListId" not in show and catalog and catalog.get("aniListId"):
            show["aniListId"] = str(catalog["aniListId"])
            changed = True
    except Exception as e:
        debug_warn(f"Failed to refresh episode catalog for {pkey}", e)
        record_failure(e)

    if enrich and catalog_succeeded and (not show.get("description") or not show.get("genres")):
        try:
            from ..core.enrichment import enrich_show_if_missing
            if enrich_show_if_missing(show):
                changed = True
        except Exception:
            pass

    history_entry_category(entry)
    return changed


refresh_history_entry_allanime_catalog = refresh_history_entry_provider_catalog
