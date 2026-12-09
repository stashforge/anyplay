"""Title selection, alternate-title choice, and display wrapping."""

import re

from ..core.terminal import (
    display_width,
    sanitize_terminal_text,
    split_display_prefix,
)


def title_provider_key(title, default="allanime"):
    from ..providers.shared.models import title_provider_key as _tpk
    return _tpk(title, default)


def wrap_title(text, columns, max_lines=2):
    """Wrap text within a fixed number of terminal display rows, word-aware."""
    if columns <= 0 or max_lines <= 0:
        return ""
    if display_width(text) <= columns:
        return text

    lines = []
    for paragraph in str(text).splitlines():
        words = paragraph.split()
        if not words:
            lines.append("")
            continue

        current_line = []
        current_width = 0

        for word in words:
            word_width = display_width(word)
            space_width = 1 if current_line else 0

            if current_width + space_width + word_width > columns:
                if current_line:
                    lines.append(" ".join(current_line))
                    current_line = []
                    current_width = 0

                while display_width(word) > columns:
                    w_line, remainder = split_display_prefix(word, columns)
                    if remainder == word:
                        # A wide glyph cannot fit a one-cell viewport. Consume
                        # it with a bounded placeholder instead of looping.
                        w_line, remainder = "…", word[1:]
                    word = remainder
                    lines.append(w_line)

                if word:
                    current_line.append(word)
                    current_width = display_width(word)
            else:
                current_line.append(word)
                current_width += space_width + word_width

        if current_line:
            lines.append(" ".join(current_line))

    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last_line = lines[-1]
        if display_width(last_line) < columns:
            lines[-1] = last_line + "…"
        else:
            w_line, _ = split_display_prefix(last_line, columns - 1)
            lines[-1] = w_line + "…"

    return "\n".join(lines)


def extract_title_parts(title):
    """Return clean title, season number, and trailing show type."""
    if not title:
        return "", "", ""
    title = str(title)
    show_type = ""
    match = re.search(r"\s*\(([A-Z][A-Za-z ]+)\)\s*$", title)
    if match:
        show_type = match.group(1)
        title = title[:match.start()].strip()

    season = ""
    match = re.search(
        r"(?i)\s*(?::?\s*|-\s*)season\s*(\d+)(?:[:\-]?\s*.*)?$",
        title,
    )
    if match:
        season = match.group(1)
        title = title[:match.start()].strip()
    else:
        match = re.search(
            r"(?i)\s*(?::?\s*|-\s*)(\d+)(?:st|nd|rd|th)\s+season\s*$",
            title,
        )
        if match:
            season = match.group(1)
            title = title[:match.start()].strip()
    return title, season, show_type


def preferred_title_language(cfg=None) -> str:
    """Return user-configured title language ('romaji' or 'english')."""
    if cfg is None:
        try:
            from ..core.storage import load_config
            cfg = load_config()
        except Exception:
            cfg = {}
    return str((cfg or {}).get("title_language", "romaji") or "romaji").strip().lower()


_cached_title_lang: str | None = None


def get_cached_title_language(cfg=None) -> str:
    """Fast in-memory getter for configured title language avoiding repeated disk/keyring access."""
    global _cached_title_lang
    if cfg is not None:
        return preferred_title_language(cfg)
    if _cached_title_lang is None:
        _cached_title_lang = preferred_title_language()
    return _cached_title_lang


def invalidate_title_language_cache():
    """Clear cached title language so config updates take effect immediately."""
    global _cached_title_lang
    _cached_title_lang = None


def get_display_titles(show, main_title):
    main_clean = str(main_title or "").strip().lower()

    if isinstance(show, dict) and show.get("_provider") == "torrent":
        summary = str(show.get("_torrent_summary") or "").strip()
        if summary:
            return sanitize_terminal_text(summary)

    romaji = show.get("romajiName") or show.get("_display_name") or show.get("name")
    if romaji:
        romaji = str(romaji).strip()
    english = show.get("_display_english_name") or show.get("englishName")
    if english:
        english = str(english).strip()

    preferred = show.get("preferredAltName")
    alternate = preferred.strip() if isinstance(preferred, str) and preferred.strip().lower() != main_clean else ""
    if english and romaji and english.casefold() != romaji.casefold():
        if main_clean == english.lower():
            alternate = romaji
        elif main_clean == romaji.lower():
            alternate = english
        elif not alternate:
            alternate = english

    if not alternate and show.get("altNames"):
        excluded = main_clean
        candidates = [
            name.strip()
            for name in show["altNames"]
            if name and name.strip().lower() != excluded
        ]
        ROMAJI_TOKENS = {
            "wo", "ga", "ni", "shi", "tsu", "chi", "shita", "datta",
            "naru", "suru", "kara", "desu", "masu", "dewa", "yori", "wa",
        }
        PINYIN_TOKENS = {
            "dou", "po", "cang", "qiong", "nian", "fan", "zhi", "lan",
            "yuan", "qi", "sha", "xiao", "zhan", "chen", "tang", "yao",
            "xuan", "jing", "feng", "lei", "ming", "hong", "ling", "wang",
            "liu", "zhang", "yang", "wei", "jun", "xue", "long", "shen",
            "wu", "zhou", "dao", "tian", "bei", "nan", "dong", "xi",
        }
        ENGLISH_STOPWORDS = {
            "the", "a", "an", "of", "and", "in", "on", "with", "for", "to",
            "is", "are", "was", "were", "my", "your", "his", "her", "their",
            "this", "that", "at", "from", "as", "it", "he", "she", "we",
        }

        non_latin = re.compile(r"[^\x00-\x7F]")
        word_re = re.compile(r"[a-zA-Z']+")

        def classify(name: str) -> str:
            if non_latin.search(name):
                return "native"

            words = [w.lower() for w in word_re.findall(name)]
            if not words:
                return "english"

            stop_hits   = sum(w in ENGLISH_STOPWORDS for w in words)
            romaji_hits = sum(w in ROMAJI_TOKENS for w in words)
            pinyin_hits = sum(w in PINYIN_TOKENS for w in words)

            if stop_hits >= 2 and stop_hits >= max(romaji_hits, pinyin_hits):
                return "english"

            if romaji_hits >= 2 and romaji_hits / len(words) >= 0.25:
                return "romaji"
            if pinyin_hits >= 2 and pinyin_hits / len(words) >= 0.25:
                return "pinyin"

            return "english"

        buckets = {"english": [], "romaji": [], "pinyin": [], "native": []}
        for name in candidates:
            buckets[classify(name)].append(name)

        for bucket in buckets.values():
            bucket.sort(key=len, reverse=True)

        for key in ("english", "romaji", "pinyin", "native"):
            if buckets[key]:
                alternate = buckets[key][0]
                break

    if not alternate:
        native = show.get("nativeName")
        if native and native.strip().lower() != main_clean:
            alternate = native.strip()
    return sanitize_terminal_text(alternate)


def get_show_display_title(show, fallback="Unknown", sync_enabled=None, title_lang=None):
    if not show:
        return sanitize_terminal_text(fallback)
    torrent = show.get("_torrent") or {}
    if torrent.get("name") and (not show.get("name") or str(show["name"]).casefold() == str(torrent.get("infohash") or show.get("_id")).casefold()):
        return sanitize_terminal_text(torrent["name"])
    if show.get("_anilist_context"):
        sync_enabled = True
    if sync_enabled is None:
        sync_enabled = bool(show.get("_sync_enabled"))

    lang = (title_lang or get_cached_title_language()).lower()

    english = (show.get("englishName") or show.get("_display_english_name") or "").strip()
    romaji = (show.get("romajiName") or show.get("_display_name") or "").strip()

    if lang == "english" and english:
        title = english
    elif lang == "romaji" and romaji:
        title = romaji
    elif sync_enabled:
        title = show.get("_display_name") or romaji or english or show.get("name") or fallback
    else:
        title = show.get("_allanime_name") or show.get("name") or romaji or english or fallback

    return sanitize_terminal_text(title)


def named_title_fields(show):
    """Read only language-labelled names; generic names/synonyms carry no language."""
    show = show or {}
    aliases = {
        'englishName': ('_display_english_name', 'englishName', 'english_name', 'title_english'),
        'romajiName': ('_display_name', 'romajiName', 'romaji_name', 'title_romaji'),
        'nativeName': ('nativeName', 'native_name', 'title_japanese'),
    }
    result = {}
    for field, keys in aliases.items():
        for key in keys:
            value = show.get(key)
            if isinstance(value, str):
                value = sanitize_terminal_text(value).strip()
                if value and value.casefold() not in {'unknown', 'n/a', 'none', '-'}:
                    result[field] = value
                    break
    return result


def get_summary_titles(show):
    """Explicit English first, then romanized name, without guessing synonym language."""
    show = show or {}
    if show.get('_torrent') or show.get('_provider') == 'torrent':
        title = get_show_display_title(show)
        return title, get_display_titles(show, title)
    names = named_title_fields(show)
    primary = names.get('englishName') or names.get('romajiName')
    if not primary:
        primary = sanitize_terminal_text(show.get('name') or 'Unknown').strip()
    candidates = (names.get('romajiName'), names.get('englishName'), show.get('name'),
                  show.get('preferredAltName'), *(show.get('altNames') or ()), names.get('nativeName'))
    for value in candidates:
        if isinstance(value, str):
            value = sanitize_terminal_text(value).strip()
            if value and value.casefold() != primary.casefold() and value.casefold() not in {'unknown', 'n/a', 'none', '-'}:
                return primary, value
    return primary, ''
