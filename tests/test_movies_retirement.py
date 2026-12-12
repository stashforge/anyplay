"""Retiring Movies removes network integration without reassigning old titles."""
import pytest


def test_movies_removed_from_registry_and_health_but_identity_retained():
    from media_cli.providers import get_provider, get_provider_registry, provider_key
    from media_cli.health.profiles import PROFILES
    from media_cli.health.catalogue import HEALTH_SAMPLES

    assert 'movies' not in get_provider_registry()
    assert 'movies' not in PROFILES and 'movies' not in HEALTH_SAMPLES
    assert provider_key('movies') == 'movies'
    with pytest.raises(ValueError, match='no longer included'):
        get_provider('movies')
    assert 'torrent' in get_provider_registry()
