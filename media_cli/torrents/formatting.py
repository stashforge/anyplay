"""Display helpers for torrent mirror rows."""

from __future__ import annotations

import re
from functools import lru_cache
from types import MappingProxyType

from .models import TorrentResult


def human_size(size: int) -> str:
    value = float(size or 0)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f}{unit}"
        value /= 1024
    return f"{value:.1f}TiB"


def quality_from_name(name: str) -> str:
    text = str(name or "")
    match = re.search(r"\b(2160|1440|1080|720|480|360)p\b", text, re.I)
    if match:
        return f"{match.group(1)}p"
    if re.search(r"\b4k\b", text, re.I):
        return "2160p"
    return ""


def _fmt_langs(langs: tuple[str, ...]) -> str:
    if not langs:
        return "Unknown"
    normalized = []
    for lang in langs[:3]:
        base = str(lang).split("-")[0].strip().upper()
        normalized.append(base or str(lang).upper())
    suffix = "+" if len(langs) > 3 else ""
    return ",".join(normalized) + suffix


def build_display_label(result: TorrentResult) -> str:
    group = result.group or "Unknown group"
    quality = quality_from_name(result.name)
    title = f"[Torrent] {group}"
    if quality:
        title = f"{title} {quality}"

    seeders = "seeders: Unknown" if result.seeders is None else f"{result.seeders} seeders"
    parts = [
        title,
        f"{_fmt_langs(result.audio_langs)} audio" if result.audio_langs else "audio: Unknown",
        f"{_fmt_langs(result.sub_langs)} subs" if result.sub_langs else "subs: Unknown",
        seeders,
        human_size(result.size_bytes),
    ]
    return " | ".join(parts)


# Display parsing is deliberately separate from torrent identity, matching and ranking.
_RESOLUTION = re.compile(r"(?<!\w)(?:2160|1440|1080|720|576|540|480|360|240)p(?!\w)|(?<!\w)4k(?!\w)", re.I)
_SOURCE = re.compile(
    r"(?<!\w)(?:WEB[ ._-]?DL|WEB[ ._-]?Rip|Blu[ ._-]?Ray|BDRip|HDTV|DVD|REMUX|HDCAM|CAM|HDTS|BD)(?!\w)", re.I
)
_CODEC = re.compile(r"(?<!\w)(?:x26[45]|H[ .]?26[45]|HEVC|AVC|AV1)(?!\w)", re.I)
_AUDIO = re.compile(
    r"(?<!\w)(?:AAC|FLAC|OPUS|E[ ._-]?AC3|AC3|DDP?|DTS(?:[ ._-]?HD)?|TRUEHD)(?:[ ._-]?(?:2\.0|5\.1|7\.1))?(?!\w)", re.I
)
_FLAGS = re.compile(
    r"(?<!\w)(?:Dual[ ._-]?Audio|Multi[ ._-]?Audio|Multi[ ._-]?Subs?|VOSTFR|10[ ._-]?bit|8[ ._-]?bit|HDR10\+?|HDR|SDR)(?!\w)",
    re.I,
)


@lru_cache(maxsize=2048)
def release_details(name, group=""):
    """Return a conservative display title and technical fields from literal tags."""
    from ..core.terminal import sanitize_terminal_text

    raw = sanitize_terminal_text(name)
    text = raw.replace("_", " ")
    leading = re.match(r"^\[([^\]]+)\]\s*", text)
    release_group = sanitize_terminal_text(group)
    protected = ""
    if (
        leading
        and not re.fullmatch(r"[0-9a-fA-F]{8}", leading[1])
        and not any(pattern.search(leading[1]) for pattern in (_RESOLUTION, _SOURCE, _CODEC, _AUDIO, _FLAGS))
    ):
        protected = leading[0].rstrip()
        release_group = release_group or leading[1]
        text = text[leading.end() :]
    has_quality = any(pattern.search(text) for pattern in (_RESOLUTION, _SOURCE, _CODEC))
    quality = []
    technical = []
    service = re.search(r"\b(ABEMA|AMZN|NF|DSNP|CR|ADN)\b(?=[ ._-]+WEB)", text, re.I)
    if service:
        text = text[: service.start()] + text[service.end() :]
    for pattern, kind in (
        (_RESOLUTION, "resolution"),
        (_SOURCE, "source"),
        (_CODEC, "codec"),
        (_AUDIO, "audio"),
        (_FLAGS, "flag"),
    ):
        matches = list(pattern.finditer(text))
        if kind == "audio" and not has_quality:
            matches = [
                match
                for match in matches
                if match[0].casefold() != "opus"
                or text.rfind("[", 0, match.start()) > text.rfind("]", 0, match.start())
                or text.rfind("(", 0, match.start()) > text.rfind(")", 0, match.start())
            ]
        for match in matches:
            value = match[0]
            if kind == "resolution":
                value = quality_from_name(value) or value.lower()
            elif kind == "source":
                key = re.sub(r"[ ._-]", "", value).casefold()
                value = {
                    "webdl": "WEB-DL",
                    "webrip": "WEBRip",
                    "bluray": "BluRay",
                    "bdrip": "BDRip",
                    "bd": "BluRay",
                }.get(key, value.upper())
            elif kind == "codec":
                value = re.sub(r"^h[ .]?(26[45])$", r"H.\1", value, flags=re.I)
                value = value.lower() if value.lower().startswith("x26") else value.upper()
            elif kind == "audio":
                value = re.sub(r"(?i)(AAC|DDP?|FLAC)([257]\.1|2\.0)", r"\1 \2", value.upper())
                value = "Opus" if value == "OPUS" else value
            else:
                key = re.sub(r"[ ._-]", "", value).lower()
                value = {
                    "dualaudio": "Dual Audio",
                    "multiaudio": "Multi Audio",
                    "multisubs": "Multi-Subs",
                    "multisub": "Multi-Subs",
                    "vostfr": "French Subs",
                    "10bit": "10-bit",
                    "8bit": "8-bit",
                }.get(key, value.upper())
            if value not in technical:
                technical.append(value)
            if kind in {"resolution", "source", "codec"} and value not in quality:
                quality.append(value)
        for match in reversed(matches):
            text = text[: match.start()] + " " + text[match.end() :]
    if service:
        technical.append(service[1].upper())
    text = re.sub(r"\[[0-9a-fA-F]{8}\]", " ", text)
    text = re.sub(r"\.(?:mkv|mp4|avi|webm|m4v|ts|torrent)\s*$", "", text, flags=re.I)
    # Remove only empty wrappers; unknown tags and meaningful edition names survive.
    text = re.sub(r"\[[\s,;+/-]*\]|\([\s,;+/-]*\)", " ", text)
    text = re.sub(r"(?<=[A-Za-z])\.(?=\w)|(?<=\w)\.(?=[A-Za-z])", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .-_")
    title = " ".join(part for part in (protected, text) if part)
    return MappingProxyType(
        dict(title=title or raw, quality=tuple(quality), technical=tuple(technical), group=release_group)
    )
