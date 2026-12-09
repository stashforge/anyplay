"""Native and symbol covers share the same responsive text geometry."""
import pytest
from media_cli.core.terminal import display_width, strip_ansi
from media_cli.ui.cover_summary import cover_summary, summary_indent


@pytest.mark.parametrize('width,indent', [(40, 0), (60, 0), (66, 14), (100, 14)])
def test_breakpoint_reserves_readable_summary_width(width, indent):
    assert summary_indent(width, True) == indent
    assert summary_indent(width, False) == 0


def test_symbol_cover_and_long_text_are_bounded_in_separate_columns():
    rows, row, column = cover_summary(['Title ' * 40], 'cover', 80, indent=14, cover_lines=['IMAGE'] * 8)
    assert (row, column) == (0, 14)
    assert len(rows) == 8
    assert rows[0].startswith('IMAGE' + ' ' * 9 + 'Title')
    assert all(display_width(line) < 80 for line in rows)


def test_stacked_cover_preserves_summary_and_no_cover_has_no_reserved_slot():
    summary = ['Title', 'Metadata']
    rows, row, column = cover_summary(summary, 'cover', 50, cover_lines=['IMAGE'] * 8)
    assert rows[8:] == summary and (row, column) == (8, 0)
    assert cover_summary(summary, '', 80) == (summary, 0, 0)


def test_expanded_metadata_reuses_dates_and_optional_title_fields():
    from media_cli.ui.cover_summary import metadata_lines
    lines = metadata_lines(dict(status='FINISHED', type='TV', episodeCount=12,
        availableEpisodes={'sub':12}, airedStart={'year':2020,'month':1,'day':2},
        airedEnd={'year':2020,'month':3,'day':4}, score=8.25,
        durationMinutes=24, studios=['Studio'], sourceMaterial='LIGHT_NOVEL'), 'sub')
    styled = list(lines)
    lines = list(map(strip_ansi, lines))
    assert '\033[' in styled[0]
    assert lines[0] == 'FINISHED · 2020 · TV · SUB · ⋆ 8.2'
    assert lines[1] == '12/12 episodes available · 24m/ep'
    assert len(lines) == 2


@pytest.mark.parametrize('width', [20, 32, 50, 80])
def test_semantic_fields_pack_to_width_without_losing_values(width):
    from media_cli.ui.cover_summary import metadata_lines
    show = dict(status='AIRING', type='ONA', episodeCount=30,
                availableEpisodes={'sub':23}, durationMinutes=20, score=6.5,
                studios=['CG Year'], sourceMaterial='LIGHT_NOVEL')
    rendered = metadata_lines(show, 'sub', width=width)
    plain = list(map(strip_ansi, rendered))
    assert all(display_width(line) <= width for line in plain)
    text = ' '.join(' '.join(plain).split())
    for value in ('AIRING', '23/30 episodes available', '20m/ep', '6.5'):
        assert value in text
    if width >= 50:
        assert '23/30 episodes available · 20m/ep' in plain
        assert 'Studio CG Year' not in text


def test_metadata_uses_status_labels_values_and_rating_theme_roles():
    from media_cli.ui.cover_summary import metadata_lines
    from media_cli.ui.cover_summary import REFERENCE_THEME as theme
    def prefix(role):
        return theme.prefix(theme.resolve_style(role))
    rows = metadata_lines(dict(status='AIRING', episodeCount=30, score=6.5), width=80)
    text = '\n'.join(rows)
    assert prefix('library.airing') + 'AIRING' in text
    assert prefix('library.value') + '30 episodes' in text
    assert prefix('metadata.rating') + '⋆' in text


def test_info_facts_are_unique_and_details_follow_description():
    from media_cli.ui.info_screen import _build_content
    show = dict(name='Romaji', englishName='English', altNames=['English', 'ROMAJI', 'Other'],
                status='FINISHED', episodeCount=12, availableEpisodes={'sub':12},
                genres=['Adventure'], description='Synopsis text.',
                airedStart={'year':2020,'month':1,'day':2}, studios=['Studio Name'])
    text = '\n'.join(map(strip_ansi, _build_content(show, 100)))
    assert text.count('Adventure') == 1
    assert text.count('English') == 1
    assert text.count('Romaji') == 1
    assert '12/12 episodes available' in text
    assert text.index('Description') < text.index('Aired') < text.index('Studio Name')
    assert 'Synonyms: Other' in text
    assert '\nEpisodes\n' not in text


def test_summary_labels_reuse_table_heading_color():
    from media_cli.ui.cover_summary import summary_heading, detail_field_line
    from media_cli.state.theme import MINT_SCREEN_THEME as theme
    prefix = theme.prefix(theme.resolve_style('screen.column'))
    assert summary_heading('info') == prefix + 'Info\033[0m'
    assert detail_field_line('Studio CG Year').startswith(prefix + 'Studio ')
    from media_cli.ui.info_screen import _build_content
    lines = _build_content(dict(name='Title', genres=['Adventure']), 80)
    assert summary_heading('info') not in lines
    assert summary_heading('genres') not in lines


def test_info_uses_shared_alternate_title_and_full_available_dates():
    from media_cli.ui.info_screen import _build_content
    text = '\n'.join(map(strip_ansi, _build_content(dict(
        name='English provider title', englishName='English provider title',
        _display_name='Romaji title', preferredAltName='Romaji title',
        airedStart={'year':2026}, startDate={'year':2026,'month':4,'day':7},
        airedEnd={'year':2026,'month':6,'day':23}), 100)))
    assert text.index('Romaji title') < text.index('2026')
    assert '2026-04-07 - 2026-06-23' in text


def test_additive_enrichment_fills_date_precision_and_title_fields():
    from media_cli.core.enrichment import _merge_anilist_into_provider
    show = dict(name='English', airedStart={'year':2026})
    _merge_anilist_into_provider(show, dict(_id='1', name='Romaji', romajiName='Romaji',
        englishName='English', airedStart={'year':2026,'month':4,'date':7}))
    assert show['airedStart'] == {'year':2026,'month':4,'day':7}
    assert show['romajiName'] == 'Romaji'
    from media_cli.domain.metadata import merge_date_precision
    assert merge_date_precision({'year':2025}, {'year':2026,'month':4}) == {'year':2025}


def test_reference_palette_is_local_and_does_not_change_application_theme():
    from media_cli.ui.cover_summary import metadata_lines, REFERENCE_THEME
    from media_cli.state.theme import MINT_SCREEN_THEME
    assert REFERENCE_THEME.resolve_style('library.airing').foreground == (132, 199, 231)
    assert REFERENCE_THEME.resolve_style('metadata.rating').foreground == (226, 197, 127)
    assert MINT_SCREEN_THEME.resolve_style('library.airing').foreground == 117
    rows = metadata_lines({'availableEpisodes':{'sub':193}})
    assert '193/- episodes available' in strip_ansi(' '.join(rows))


@pytest.mark.parametrize('language,main,alternate', [
    ('english', 'A Good Day to Ascend', 'Zeri Feisheng'),
    ('romaji', 'Zeri Feisheng', 'A Good Day to Ascend'),
])
def test_title_language_orders_canonical_pair(language, main, alternate, monkeypatch):
    from media_cli.domain import titles
    monkeypatch.setattr(titles, '_cached_title_lang', language)
    show = dict(name='Provider name', englishName='A Good Day to Ascend',
                romajiName='Zeri Feisheng', preferredAltName='Unrelated synonym')
    assert titles.get_show_display_title(show) == main
    assert titles.get_display_titles(show, main) == alternate
    from media_cli.ui.info_screen import _build_content
    rows = list(map(strip_ansi, _build_content(show, 100)))
    assert rows[:2] == ['A Good Day to Ascend', 'Zeri Feisheng']


def test_preferred_title_falls_back_and_duplicate_alternate_is_hidden(monkeypatch):
    from media_cli.domain import titles
    monkeypatch.setattr(titles, '_cached_title_lang', 'english')
    assert titles.get_summary_titles(dict(name='Provider', romajiName='Romaji'))[0] == 'Romaji'
    show = dict(name='Same', englishName='Same', romajiName='Same')
    assert titles.get_display_titles(show, 'Same') == ''


def test_summary_order_is_english_first_even_with_romaji_list_preference(monkeypatch):
    from media_cli.domain import titles
    monkeypatch.setattr(titles, '_cached_title_lang', 'romaji')
    show = dict(name='English provider title', englishName='English title',
                romajiName='Romaji title')
    assert titles.get_show_display_title(show) == 'Romaji title'
    assert titles.get_summary_titles(show) == ('English title', 'Romaji title')
    assert titles.get_summary_titles({'romajiName':'Romaji only'}) == ('Romaji only', '')
