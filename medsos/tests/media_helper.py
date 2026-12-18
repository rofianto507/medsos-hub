import base64
from unittest.mock import patch

from odoo.tools import file_open

SAMPLE_URL = 'https://example.com/%s'


def sample_file(kind='image'):
    """Base64 file content and file name for a media of the given kind."""
    if kind == 'video':
        return base64.b64encode(b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 32), 'clip.mp4'
    with file_open('medsos/static/description/icon.png', 'rb') as f:
        return base64.b64encode(f.read()), 'picture.png'


def create_media(env, content, name, kind='image', **vals):
    """A media with an uploaded file (the media always needs one)."""
    raw, file_name = sample_file(kind)
    return env['medsos.media'].create(dict({
        'content_id': content.id, 'name': name, 'media_type': kind,
        'file': raw, 'file_name': file_name}, **vals))


def patch_public_url(case):
    """Platform tests: the public URL of a media is ``https://example.com/<name>``."""
    patcher = patch.object(type(case.env['medsos.media']), '_get_public_url',
                           lambda media, **kw: SAMPLE_URL % media.name)
    patcher.start()
    case.addCleanup(patcher.stop)
