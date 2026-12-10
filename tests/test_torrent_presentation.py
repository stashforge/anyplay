"""Torrent display cleanup never changes release identity or hides editions."""

from copy import deepcopy

import pytest

from media_cli.core.terminal import display_width
from media_cli.state.theme import MINT_SCREEN_THEME
from media_cli.torrents.formatting import release_details
from media_cli.ui.torrent_results import information, information_content, make_table


@pytest.mark.parametrize(
    "raw,clean",
    [
        ("[ToonsHub] Oshi no Ko S03E08 1080p ABEMA WEB-DL AAC2.0 H.264", "[ToonsHub] Oshi no Ko S03E08"),
        ("[SubsPlease] Oshi no Ko S3 - 11 (1080p) [293951AE].mkv", "[SubsPlease] Oshi no Ko S3 - 11"),
        ("[Trix] Oshi no Ko S03 v2 (Batch) [WEBRip 1080p AV1 Opus] [Multi-Subs]", "[Trix] Oshi no Ko S03 v2 (Batch)"),
        ("[EMBER] Title (Season 2) [BD 1080p HEVC DDP5.1] (Uncensored)", "[EMBER] Title (Season 2) (Uncensored)"),
        ("Example.Show.S01E13.5.REPACK.1080p.WEB-DL.x264.mkv", "Example Show S01E13.5 REPACK"),
        ("[Group] Title - 01-12 (COMPLETE) [Director Cut] 720p", "[Group] Title - 01-12 (COMPLETE) [Director Cut]"),
    ],
)
def test_clean_title_preserves_release_identity(raw, clean):
    assert release_details(raw)["title"] == clean


def show(**changes):
    data = dict(
        infohash="a" * 40,
        name="[ToonsHub] Oshi no Ko S03E08 1080p WEB-DL AAC2.0 H.264",
        source="knaben",
        size_bytes=711_000_000,
        seeders=101,
        leechers=5,
        tracker_urls=["udp://one", "udp://two"],
    )
    data.update(changes)
    return dict(_id="a" * 40, name=data["name"], _provider="torrent", _torrent=data)


def test_header_has_original_name_known_metadata_and_no_internal_noise():
    record = show()
    lines = [line.text for line in information_content(record)]
    assert lines == [
        record["name"],
        "1080p · WEB-DL · H.264 · AAC 2.0",
        "Size 711 MB · Seeds 101 · Leechers 5",
        "Source knaben · Group ToonsHub",
        "Magnet ready · 2 trackers",
    ]
    assert "trust unknown" not in "\n".join(lines)
    assert "score" not in "\n".join(lines) and "No title warnings" not in "\n".join(lines)


def test_warning_replaces_status_and_survives_history_context():
    record = show(seeders=0)
    rows = information_content(record, watched=4, context="Updated today")
    assert "zero reported seeds" in rows[4].text
    assert "Updated today" in rows[3].text
    assert "Watched 4" in rows[2].text
    assert rows[4].runs[0].role == "warning"


@pytest.mark.parametrize(
    "width,keys",
    [
        (140, ["title", "quality", "size", "seeds", "source"]),
        (60, ["title", "size", "seeds"]),
        (44, ["title", "seeds"]),
        (30, ["title"]),
    ],
)
def test_responsive_table_columns_and_raw_records_stay_unchanged(width, keys):
    record = show()
    original = deepcopy(record)
    table, rows = make_table([record], width)
    assert [column.key for column in table.columns] == keys
    assert rows[0]["title"].text == "[ToonsHub] Oshi no Ko S03E08"
    assert rows[0]["quality"] == "1080p WEB-DL H.264"
    assert "●" not in rows[0]["title"].text and "○" not in rows[0]["title"].text
    assert display_width(table.render(rows[0], theme=MINT_SCREEN_THEME)) <= width - 3
    assert record == original


def test_unknown_metadata_is_omitted_without_claiming_ready_or_trusted():
    rows = information_content({"name": "Original title", "_torrent": {}})
    assert len(rows) == 5
    assert rows[0].text == "Original title"
    assert all(not line.text for line in rows[1:])


def test_panel_uses_shared_theme_colors():
    record = show(trusted=True)
    lines = information(record, 140, MINT_SCREEN_THEME)
    assert MINT_SCREEN_THEME.prefix(MINT_SCREEN_THEME.row_normal) + record["name"] in lines[0]
    assert MINT_SCREEN_THEME.prefix(MINT_SCREEN_THEME.resolve_style("library.value")) + "1080p" in lines[1]
    assert MINT_SCREEN_THEME.prefix(MINT_SCREEN_THEME.success) + "Trusted" in lines[3]


def test_meaningful_opus_title_is_not_mistaken_for_audio_codec():
    assert release_details("Opus.COLORs - 01.mkv")["title"] == "Opus COLORs - 01"
    assert release_details("Show [Opus]")["technical"] == ("Opus",)
