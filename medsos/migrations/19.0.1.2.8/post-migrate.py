"""The thumbnail of a media is now stored at up to 640 px (it was 128 px, blurry in the gallery). Images are made
again from their file; the frame of a video cannot be captured again here (upload the video again to get a
sharper frame)."""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for media in env['medsos.media'].with_context(active_test=False).search([('media_type', '=', 'image')]):
        if media.file:
            media.avatar_128 = media.file
