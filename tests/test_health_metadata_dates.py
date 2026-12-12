"""Shared health metadata date parsing."""

def test_date_string_metadata_uses_existing_year_parser():
    from media_cli.health.profiles import matching_rows
    result=matching_rows('animegg',{'title':'Movie','year':2010},
        [{'name':'Movie','provider_id':'movie','airedStart':'2010-01-01'}])
    assert result[0]['match_method']=='metadata'
