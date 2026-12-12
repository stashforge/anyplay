"""Torrent records projected into shared table and five-line information panel."""

from .table_layout import COLUMN_GAP, content_width

from ..core.terminal import sanitize_terminal_text, truncate_display
from ..torrents.formatting import quality_from_name
from ..torrents.ranking import decimal_size
from .styled_text import StyledText, TextRun, render_styled_text
from .table import Column, Table


def styled(*parts):
    def clean(text):
        text = str(text)
        if not text.strip():
            return " " * len(text)
        return (
            " " * (len(text) - len(text.lstrip(" ")))
            + sanitize_terminal_text(text)
            + " " * (len(text) - len(text.rstrip(" ")))
        )

    return StyledText(tuple(TextRun(clean(text), role) for text, role in parts))


def make_table(shows, width):
    from ..core.terminal import display_width
    from ..torrents.formatting import release_details

    rows = []
    for show in shows:
        data = show.get("_torrent") or {}
        release = release_details(data.get("name") or show.get("name", ""), data.get("group") or "")
        seeds = data.get("seeders")
        seed_role = (
            "torrent.rose" if seeds == 0 else "torrent.amber" if seeds is not None and seeds <= 2 else "library.value"
        )
        source = str(data.get("source") or "-")
        rows.append(
            dict(
                title=styled((release["title"], "row_normal")),
                quality=truncate_display(" ".join(release["quality"]) or "-", 24),
                size=decimal_size(data["size_bytes"]) if data.get("size_bytes") else "-",
                seeds=styled((str(seeds) if seeds is not None else "-", seed_role)),
                source=truncate_display(source, 14),
            )
        )
    budget = content_width(width)
    title_min = min(budget, max(28, min(48, int(budget * 0.6))))

    def size(key, minimum):
        return max(
            minimum,
            max(
                (display_width(row[key].text if isinstance(row[key], StyledText) else row[key]) for row in rows),
                default=0,
            ),
        )

    seed_width, size_width = size("seeds", 5), size("size", 8)
    quality_width, source_width = size("quality", 7), size("source", 6)
    columns = [Column("title", "Title", title_min, optional=False)]
    has_seeds = title_min + seed_width + COLUMN_GAP <= budget
    has_size = has_seeds and title_min + size_width + seed_width + 2 * COLUMN_GAP <= budget
    has_quality = has_size and title_min + quality_width + size_width + seed_width + 3 * COLUMN_GAP <= budget
    has_source = has_quality and title_min + quality_width + size_width + seed_width + source_width + 4 * COLUMN_GAP <= budget
    if has_quality:
        columns.append(Column("quality", "Quality", quality_width, role="table.secondary", optional=False))
    if has_size:
        columns.append(Column("size", "Size", size_width, role="table.secondary", optional=False, align="right"))
    if has_seeds:
        columns.append(Column("seeds", "Seeds", seed_width, optional=False, align="right"))
    if has_source:
        columns.append(Column("source", "Source", source_width, role="table.secondary", optional=False, align="right"))
    return Table(columns, rows, budget, stretch="title"), rows


def source_summary(shows):
    outcomes = next((show.get("_torrent_sources") for show in shows if show.get("_torrent_sources")), {})
    runs = []
    merged = sum(max(0, len(str((show.get("_torrent") or {}).get("source", "")).split("+")) - 1) for show in shows)
    if merged:
        runs.append((f"{merged} merged", "muted"))
    for source in ("knaben", "nyaa", "yts"):
        status = outcomes.get(source)
        if status and status["state"] == "ready" and status["count"]:
            if runs:
                runs.append((" · ", "muted"))
            runs.append((f"{status['count']} {source}", "summary.context"))
        elif status and status["state"] == "failed":
            if runs:
                runs.append((" · ", "muted"))
            runs.append((f"{source} unavailable", "torrent.amber"))
    return styled(*runs)


def information_content(show, *, watched=None, context=""):
    import re

    from ..torrents.formatting import release_details
    from ..torrents.models import DEFAULT_TRACKERS
    from ..torrents.ranking import assess

    data = show.get("_torrent") or {}
    name = data.get("name") or show.get("name") or ""
    release = release_details(name, data.get("group") or "")
    if watched is None:
        watched = show.get("_local_progress")
    assessment = data.get("ranking") or assess(
        name, seeders=data.get("seeders"), leechers=data.get("leechers"), trusted=data.get("trusted")
    )

    def fields(values):
        runs = []
        for label, value, role in values:
            if value is None or value == "":
                continue
            if runs:
                runs.append((" · ", "library.separator"))
            if label:
                runs.append((label + " ", "library.label"))
            runs.append((str(value), role))
        return styled(*runs)

    technical = [("", value, "library.value") for value in release["technical"]]
    for label, key in (("Audio", "audio_langs"), ("Subs", "sub_langs")):
        if data.get(key):
            technical.append((label, ", ".join(data[key]), "library.value"))
    stats = [
        ("Size", decimal_size(data["size_bytes"]) if data.get("size_bytes") else None, "library.value"),
        ("Seeds", data.get("seeders"), "library.value"),
        ("Leechers", data.get("leechers"), "library.value"),
        ("Watched", watched, "library.value"),
        ("Downloads", data.get("completed"), "library.value"),
    ]
    context_fields = [("Source", data.get("source"), "summary.context"), ("Group", release["group"], "summary.context")]
    if data.get("trusted") is True:
        context_fields.append(("", "Trusted", "success"))
    if context:
        context_fields.append(("", context, "summary.context"))
    identity = str(data.get("infohash") or show.get("_id") or "")
    ready = bool(
        re.fullmatch(r"[a-fA-F0-9]{40}|[A-Z2-7]{32}", identity, re.I)
        or str(data.get("magnet") or "").startswith("magnet:?")
    )
    status = []
    if ready:
        status = [
            ("", "Magnet ready", "library.value"),
            ("", str(len(data.get("tracker_urls") or DEFAULT_TRACKERS)) + " trackers", "summary.context"),
        ]
    warnings = assessment.get("warnings") or ()
    last = styled(("Warning · " + ", ".join(warnings), "warning")) if warnings else fields(status)
    return (styled((name, "row_normal")), fields(technical), fields(stats), fields(context_fields), last)


def information(show, width, theme):
    return tuple(render_styled_text(line, width=width, theme=theme) for line in information_content(show))


def filter_values(show):
    """Filter only returned index metadata or the existing release-name tags."""
    import re

    from ..torrents.ranking import tags

    data = show.get("_torrent") or {}
    name = show.get("name") or ""
    release_tags = tags(name)
    codec = next((tag for tag in release_tags if re.fullmatch(r"HEVC|AVC|AV1|x264|x265|H[.]?26[45]", tag, re.I)), None)
    aliases = {"hevc": ("hevc", "x265", "h265", "h.265"), "avc": ("avc", "x264", "h264", "h.264")}
    codecs = next(
        (group for group in aliases.values() if codec and codec.casefold() in group), (codec,) if codec else ()
    )
    return tuple(
        dict(
            title=tuple(filter(None, (name, show.get("englishName"), show.get("romajiName")))),
            size=data.get("size_bytes") or None,
            seeds=data.get("seeders"),
            leechers=data.get("leechers"),
            res=quality_from_name(name) or None,
            source=tuple(str(data.get("source") or "").split("+")),
            codec=codecs,
            audio=tuple(data.get("audio_langs") or ()),
            subs=tuple(data.get("sub_langs") or ()),
            trusted=data.get("trusted"),
        ).items()
    )
