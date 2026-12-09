"""The reference header preserves episode meaning and fixed terminal geometry."""

from copy import deepcopy

import pytest

from media_cli.core.terminal import display_width, strip_ansi
from media_cli.ui.compact_header import episode_content, render_summary, summary_metadata


@pytest.mark.parametrize(
    "status,total,count,watched,expected",
    [
        ("AIRING", 208, 193, 157, "Watched 157 · Avail 193/208"),
        ("AIRING", None, 193, 157, "Watched 157 · Avail 193/-"),
        ("FINISHED", 208, 208, 157, "Watched 157/208"),
        ("FINISHED", 208, 193, 157, "Watched 157 · Avail 193/208"),
        ("AIRING", 208, 193, None, "Avail 193/208"),
        ("FINISHED", 208, 208, None, "208 eps"),
        ("FINISHED", 208, None, None, "208 eps"),
        ("FINISHED", 208, None, 157, "Watched 157/208"),
        ("FINISHED", 208, 193, None, "Avail 193/208"),
        ("AIRING", None, 193, None, "Avail 193/-"),
        ("AIRING", 208, 0, 0, "Watched 0 · Avail 0/208"),
    ],
)
def test_episode_display_rules(status, total, count, watched, expected):
    show = dict(status=status, episodeCount=total, availableEpisodes={"sub": count})
    if watched is not None:
        show["_local_progress"] = watched
    assert episode_content(show, local_only=True).text == expected


def test_reference_five_rows_and_colors():
    show = dict(
        name="Zhe Tian",
        romajiName="Zhe Tian",
        englishName="Shrouding the Heavens",
        status="AIRING",
        type="ONA",
        durationMinutes=22,
        score=7.4,
        airedStart="2023-05-03",
        episodeCount=208,
        availableEpisodes={"sub": 193},
        _local_progress=157,
    )
    before = deepcopy(show)
    metadata = summary_metadata(show, "sub", local_only=True)
    lines = render_summary(
        "ignored",
        "ignored",
        metadata,
        "Action • Adventure • Sci-Fi",
        "AnimeXin · Last release yesterday · Next expected Tue, 15 Dec · Updated 13h ago",
        140,
    )
    plain = list(map(strip_ansi, lines))
    assert plain == [
        "Shrouding the Heavens",
        "Zhe Tian",
        "AIRING · ONA · SUB · 22m/ep · 3 May 2023 · ⋆ 7.4",
        "Watched 157 · Avail 193/208 · Action · Adventure · Sci-Fi",
        "AnimeXin · Released yesterday · Next Tue, 15 Dec · Updated 13h ago",
    ]
    assert "\033[38;2;132;199;231mAIRING" in lines[2]
    assert "\033[38;2;226;197;127m⋆ 7.4" in lines[2]
    assert show == before


@pytest.mark.parametrize("width", [20, 40, 60, 80, 120])
def test_width_changes_do_not_add_rows_or_put_progress_in_identity(width):
    show = dict(
        name="Title",
        status="AIRING",
        airedStart="2023-05-03",
        episodeCount=208,
        availableEpisodes={"sub": 193},
        _local_progress=157,
        score=7.4,
    )
    lines = render_summary(
        "Title",
        "",
        summary_metadata(show, local_only=True),
        "Action • Fantasy",
        "Provider · Last release yesterday · Updated 13h ago · Studio Long optional studio",
        width,
    )
    assert len(lines) == 5
    assert all(display_width(line) < width for line in lines)
    assert "Watched" not in strip_ansi(lines[2])
    if width >= 40:
        assert "157 · Avail 193/208" in strip_ansi(lines[3])


def test_availability_uses_active_translation_and_keeps_dual_labels():
    show = dict(
        status="FINISHED",
        episodeCount=52,
        _local_progress=34,
        _local_episode_label="34 [64]",
        availableEpisodes={"sub": 52, "dub": 40},
    )
    assert episode_content(show, "sub", local_only=True).text == "Watched 34/52 [64]"
    assert episode_content(show, "dub", local_only=True).text == "Watched 34 [64] · Avail 40/52"
    assert (
        "Avail"
        not in episode_content(dict(status="FINISHED", episodeCount=12, availableEpisodes={"dub": 10}), "sub").text
    )


def test_progress_label_compacts_only_when_space_is_needed():
    show = dict(name="Title", status="AIRING", episodeCount=208, availableEpisodes={"sub": 193}, _local_progress=157)
    metadata = summary_metadata(show, local_only=True)
    wide = render_summary("Title", "", metadata, "Action • Fantasy", "", 100)
    narrow = render_summary("Title", "", metadata, "Action • Fantasy", "", 40)
    assert strip_ansi(wide[3]).startswith("Watched 157 · Avail 193/208")
    assert strip_ansi(narrow[3]).startswith("Seen 157 · Avail 193/208")
    assert strip_ansi(wide[1]) == "No alternative title"


@pytest.mark.parametrize("foreground", [None, (200, 150, 220), 115])
def test_summary_title_uses_list_option_foreground(foreground):
    from dataclasses import replace

    from media_cli.state.theme import MINT_SCREEN_THEME
    from media_cli.ui.cover_summary import summary_title_prefix
    from media_cli.ui.theme import TextStyle

    theme = replace(MINT_SCREEN_THEME, row_normal=TextStyle(foreground))
    metadata = summary_metadata({"name": "Title"})
    lines = render_summary("Title", "", metadata, "", "", 80, theme=theme)
    assert lines[0].startswith(summary_title_prefix(theme))
    assert strip_ansi(lines[0]) == "Title"


@pytest.mark.parametrize("width,label", [(100, "Downloaded"), (40, "DL")])
def test_download_count_moves_before_genres_and_compacts(width, label):
    metadata = summary_metadata(
        dict(name="Title", status="FINISHED", episodeCount=13, _local_progress=1), local_only=True
    )
    lines = render_summary(
        "Title", "", metadata, "Action • Drama", "AniPM · Activity 1w ago · 1 downloaded · Updated 1w ago", width
    )
    row = strip_ansi(lines[3])
    assert f"{label} 1" in row
    assert row.index("1/13") < row.index(f"{label} 1")
    if "Action" in row:
        assert row.index(f"{label} 1") < row.index("Action")
    assert "downloaded" not in strip_ansi(lines[4])
    assert "AniPM" in strip_ansi(lines[4])
    assert len(lines) == 5
    assert all(display_width(line) < width for line in lines)
