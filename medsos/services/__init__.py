from .base import MedsosApiError, MedsosPublishPending  # noqa: F401
from .linkedin import LinkedInConnector
from .meta import FacebookConnector, InstagramConnector, ThreadsConnector
from .x import XConnector
from .tiktok import TikTokConnector
from .youtube import YouTubeConnector

CONNECTORS = {
    'facebook': FacebookConnector,
    'instagram': InstagramConnector,
    'threads': ThreadsConnector,
    'linkedin': LinkedInConnector,
    'x': XConnector,
    'tiktok': TikTokConnector,
    'youtube': YouTubeConnector,
}


def get_connector(account):
    """Return the API connector instance for a ``medsos.account`` record."""
    code = account.platform_id.code
    connector_class = CONNECTORS.get(code)
    if not connector_class:
        raise MedsosApiError(f'No connector available for platform "{code}".')
    return connector_class(account)
