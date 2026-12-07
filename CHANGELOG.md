# Changelog

## 0.12.2 — 2026-12-07

### Added

- Installable `anyplay(1)` manual page.
- Smart filters for mirror source, quality and format.

### Fixed

- Shared player layout during loading and playback, Info layout, and resize alignment.
- Mirror loading animations, live status messages and the first-open loading frame.
- Slash-only filtering and filter-state preservation across terminal screens.
- Default focus after background loading, while preserving deliberate selections across updates and reopened screens.
- Text wrapping when terminals report zero width or cannot fit a wide character.

## 0.12.1 — 2026-11-30

### Fixed

- Reload saved History when reopening the screen so newly watched titles appear without restarting Anyplay.
- Preserve private-session history during reloads and add History-entry diagnostics.

## 0.12.0 — 2026-11-29

### Added

- Desktop VLC playback, with mpv preferred and VLC as the automatic fallback.
- Watch-order browsing and terminal lookup by title, MAL ID or AniList ID.
- Franchise grouping in search results using AniList and MAL metadata.
- Provider episode dates and adaptive next-release estimates in title details and History.
- Configurable arrow, bar, solid and fading selection styles, with shell value completion.

### Fixed

- History theme consistency, release indicators and completed-title notifications.
- Search input, tab navigation, rapid scrolling and shared metadata presentation.
- Cover ownership, image-process cleanup and cancellation of background work.
- Provider metadata refresh handling and AnimeThemes navigation.

### Changed

- Standardized the top layout and responsive dates, duration and ratings.
- Reconciled regression coverage with current provider, player and UI contracts.

## 0.11.0 — 2026-11-20

### Added

- Shared search home, provider tables, responsive headers, themes, padding and centered layouts.
- Smart filters with field suggestions across search, History, Downloads, AniList and AnimeThemes.
- Persistent download queue, supported transfer resume, and a simplified download manager.
- Scheduled History and AniList checks through systemd user services and desktop notifications.
- Gotaku provider and current signed AniDB playback API support.
- Theme commands and an expanded configuration editor.

### Fixed

- History navigation stalls, repeated cover rendering and inconsistent watched-episode styling.
- Download recovery, track merging, skip timing handling and provider playback failures.
- AniList navigation, tab loading, help formatting and option validation.
- AnimeThemes direct audio selection and playback labels.

### Changed

- Retired Senshi; provider archives remain local reference material.
- Unified UI styling and configuration defaults; updated user documentation.

## 0.10.0 — 2026-11-10

### Added

- AnimeThemes browsing through its GraphQL API, including artists, series,
  studios, public playlists, and shared song details.
- AnimeThemes audio-only playback using terminal mpv on desktop and Termux.
  Player-screen controls include seeking, pause, repeat, and previous/next songs.
- Playback shortcuts for the existing quality, mirror, and version menus,
  with return-on-Esc, inactivity return, and playback-end handling.
- A session fullscreen toggle for desktop playback.

### Fixed

- HLS downloads containing extensionless WebVTT subtitle segments, including
  the reported AniPM Auto-stream failure.
- FFmpeg download diagnostics now retain sanitized error details.
- Player-screen resizing, stale cover overlays, and short-terminal overflow.
- AnimeThemes metadata, cover status, Studio playback covers, and repeated
  catalogue requests where complete data is already available.
- Removed unreachable duplicate details-menu code.

### Distribution

- Updated the dependency lockfile to include the current installation requirements.
- Synced and smoke-tested the CLI changes on Termux; the companion APK and
  existing pairing do not need to change for this update.
