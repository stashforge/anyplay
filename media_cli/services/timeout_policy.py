"""Shared operation limits in seconds; transport-specific limits stay local.

These are budgets/waits, not new timeout enforcement. Callers retain their
existing provider eligibility, shorter configured waits and torrent exceptions.
"""

PROVIDER_REQUEST_SECONDS = 30.0
CATALOG_WAIT_SECONDS = 30.0
BROWSER_CATALOG_WAIT_SECONDS = 120.0
HISTORY_AUTO_CHECK_SECONDS = 20.0
HISTORY_AUTO_BATCH_SECONDS = 60.0
PLAYBACK_METADATA_SECONDS = 30.0
PLAYBACK_MIRROR_SECONDS = 30.0

PLAYBACK_DEADLINE_PROVIDERS = frozenset({
    "animexin", "animekhor", "anipm", "reanime", "anidb", "anidbapp", "gotaku",
})
