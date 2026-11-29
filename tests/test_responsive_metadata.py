from media_cli.ui.responsive_metadata import header_metadata, date_choices
from media_cli.ui.styled_text import resolve_responsive_text
from media_cli.ui.detail_panel import render_detail_lines
from media_cli.core.terminal import strip_ansi, display_width
from media_cli.state.theme import MINT_SCREEN_THEME


def show():
    return dict(name='Example', status='FINISHED', type='TV', score=8.2,
                airedStart={'year': 2021, 'month': 7, 'date': 6},
                airedEnd={'year': 2021, 'month': 9, 'date': 21},
                season={'year': 2021, 'quarter': 'Summer'}, durationMinutes=24,
                studios=['Example Studio'], sourceMaterial='LIGHT_NOVEL')


def test_rich_metadata_fits_and_falls_back_without_changing_height():
    value = header_metadata(show())
    rich = resolve_responsive_text(value, 240).text
    assert '6 Jul - 21 Sep 2021' in rich
    assert '24m/ep' in rich and 'Summer' in rich
    assert 'Studio ' not in rich and 'Source ' not in rich
    assert 'Summer 2021' not in rich
    for width in (30, 60, 80, 100, 140, 240):
        lines = render_detail_lines(primary='Title', secondary='Alternate', details=value, width=width, theme=MINT_SCREEN_THEME)
        assert len(lines) == 3
        assert all(display_width(strip_ansi(line)) <= width - 1 for line in lines)
    assert resolve_responsive_text(value, 1).text == value.text


def test_airing_end_date_not_presented_as_actual_and_invalid_dates_omitted():
    row = show()
    row['status'] = 'RELEASING'
    assert date_choices(row)[0] == '6 Jul 2021'
    assert all('21 Sep' not in part for part in date_choices(row))
    row['airedStart']['month'] = 13
    assert date_choices(row) == ('Summer 2021',)


def test_cross_year_dates_and_partial_dates():
    row = show()
    row['airedEnd'] = {'year': 2022, 'month': 1, 'date': 2}
    assert date_choices(row)[0] == '6 Jul 2021 - 2 Jan 2022'
    row['airedStart'] = {'year': 2021}
    assert date_choices(row) == ('Summer 2021',)


def test_shared_normalization_retains_existing_response_fields():
    from media_cli.services.normalize import normalize_media, apply_media_update
    raw = {'id': 1, 'duration': 24, 'source': 'LIGHT_NOVEL', 'studios': {'nodes': [{'name': 'Example Studio'}]}}
    normalized = normalize_media(raw)
    target = {'name': 'Existing'}
    apply_media_update(target, raw)
    for result in (normalized, target):
        assert result['durationMinutes'] == 24
        assert result['studios'] == ['Example Studio']
        assert result['sourceMaterial'] == 'LIGHT_NOVEL'


def test_short_fields_can_fit_when_studio_is_too_long():
    row = show()
    row['studios'] = ['An extremely long studio name ' * 10]
    value = resolve_responsive_text(header_metadata(row), 110).text
    assert '24m/ep' in value
    assert 'Studio ' not in value
    assert 'Source ' not in value


def test_cover_reservation_is_the_header_text_budget():
    from media_cli.ui.list_screen import info_text_width
    from media_cli.ui.covers import info_cover_size
    assert info_text_width(120, 40, True) == 120 - info_cover_size()[0] - 1
    assert info_text_width(50, 40, True) == 50
    assert info_text_width(120, 20, True) == 120


def test_month_precision_is_preserved_without_invented_days():
    row = show()
    row['airedStart'] = {'year': 2020, 'month': 10}
    row['airedEnd'] = {'year': 2021, 'month': 3}
    assert date_choices(row)[0] == 'Oct 2020 - Mar 2021'


def test_production_fields_use_quiet_context_and_drop_whole_fields():
    from media_cli.ui.responsive_metadata import with_production_context
    from media_cli.ui.library_info import finish_info_panel
    context = with_production_context('AniPM', show())
    assert context == 'AniPM  Studio Example Studio  Source Light Novel'
    wide = strip_ansi(finish_info_panel(('Title', 'Alt', 'Metadata'), 'Action', context, 120)[4])
    assert 'Studio Example Studio' in wide and 'Source Light Novel' in wide
    narrow = strip_ansi(finish_info_panel(('Title', 'Alt', 'Metadata'), 'Action', context, 20)[4])
    assert narrow == 'AniPM'


def test_duration_next_to_progress_and_score_rounding_preserves_original():
    row = show()
    row.update(_local_progress=3, episodeCount=12, score=8.28)
    line = resolve_responsive_text(header_metadata(row, local_only=True), 240).text
    assert line.index('Watched') < line.index('24m/ep') < line.index('Jul') < line.index('⋆ 8.3')
    assert row['score'] == 8.28


def test_tenrai_header_fields_from_existing_full_payload():
    from media_cli.services.tenrai import normalize_title
    raw = {'mal_id': 1, 'duration': '1 hr 24 min', 'source': 'Light novel', 'season': 'summer', 'year': 2021,
           'studios': [{'name': 'Example'}], 'aired': {'prop': {'to': {'year': 2021, 'month': 9, 'day': 21}}}}
    row = normalize_title(raw)
    assert row['durationMinutes'] == 84
    assert row['sourceMaterial'] == 'Light novel'
    assert row['studios'] == ['Example']
    assert row['season'] == {'year': 2021, 'quarter': 'Summer'}
    assert row['airedEnd'] == {'year': 2021, 'month': 9, 'date': 21}


def test_compact_years_progress_and_complete_rating_on_narrow_widths():
    row = show()
    row.update(airedStart={'year': 2018, 'month': 10, 'date': 2},
               airedEnd={'year': 2019, 'month': 3, 'date': 19},
               season={'year': 2018, 'quarter': 'Fall'}, _local_progress=24, episodeCount=24)
    text = header_metadata(row, local_only=True)
    outputs = [resolve_responsive_text(text, width).text for width in range(35, 141)]
    assert any('2018-19' in line for line in outputs)
    assert any('Seen 24/24' in line for line in outputs)
    assert any('24/24' in line and 'Watched' not in line and 'Seen' not in line for line in outputs)
    for width in range(45, 141):
        rendered = render_detail_lines(primary='', secondary='', details=text, width=width, theme=MINT_SCREEN_THEME)[2]
        assert '⋆ 8.2' in strip_ansi(rendered)


def test_rating_is_one_decimal_out_of_ten_without_mutating_score():
    from media_cli.domain.metadata import format_info_metadata_line
    for score, expected in ((7.18, '⋆ 7.2'), (8.5, '⋆ 8.5'), (9.9, '⋆ 9.9')):
        row = show()
        row['score'] = score
        assert expected in format_info_metadata_line(row)
        assert row['score'] == score


def test_header_variants_reused_but_visible_changes_invalidate():
    from media_cli.ui.responsive_metadata import _header_variants
    _header_variants.cache_clear()
    row = show()
    row.update(_local_progress=3, episodeCount=12)
    first = header_metadata(row, local_only=True)
    assert header_metadata(row, local_only=True) is first
    row['_poster_raw'] = object()  # Image lifecycle is not a metadata dependency.
    assert header_metadata(row, local_only=True) is first
    for key, value in (('_local_progress',4), ('score',9.1), ('durationMinutes',25),
                       ('status','RELEASING'), ('airedStart',{'year':2020,'month':1,'date':2})):
        row[key] = value
        updated = header_metadata(row, local_only=True)
        assert updated is not first
        assert header_metadata(row, local_only=True) is updated
        first = updated
    assert _header_variants.cache_info().currsize <= 256
