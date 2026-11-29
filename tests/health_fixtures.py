"""Synthetic split-discovery adapter for generic health pipeline unit contracts.

Active provider/worker tests separately use the combined AniPM adapter. This
fixture deliberately needs neither a retired provider nor a streaming site.
"""
from unittest.mock import patch


def check_catalogue(provider_id, *args, **kwargs):
    from media_cli.health.catalogue import check_catalogue as check
    from media_cli.health.profiles import PROFILES
    profile = {'name': 'Fixture', 'identity': 'mal_id', 'combined': False,
               'default': 'http', 'levels': ('extraction', 'http', 'mpv')}
    with patch.dict(PROFILES, {'fixture': profile}):
        return check('fixture', *args, **kwargs)
