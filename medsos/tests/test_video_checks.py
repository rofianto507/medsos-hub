import io
import struct
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.medsos.services.video import video_info

IDENTITY = (0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
ROTATE_90 = (0, 0x10000, 0, -0x10000, 0, 0, 0, 0, 0x40000000)


def _box(kind, payload=b''):
    return struct.pack('>I4s', 8 + len(payload), kind) + payload


def mp4(width, height, seconds=10, fps=30, matrix=IDENTITY):
    """A minimal MP4 header: only what ``video_info`` reads."""
    frames = seconds * fps
    tkhd = struct.pack('>4xIIIII8xhhhh', 0, 0, 1, 0, 0, 0, 0, 0, 0) + struct.pack('>9i', *matrix) \
        + struct.pack('>II', width << 16, height << 16)
    mdhd = struct.pack('>4xIIII4x', 0, 0, 1000, seconds * 1000)
    hdlr = struct.pack('>4x4x4s', b'vide') + b'\0' * 12
    stts = struct.pack('>4xI', 1) + struct.pack('>II', frames, 1000 // fps)
    entry = _box(b'avc1', b'\0' * 6 + struct.pack('>H', 1) + b'\0' * 16 + struct.pack('>HH', width, height))
    stsd = struct.pack('>4xI', 1) + entry
    stbl = _box(b'stts', stts) + _box(b'stsd', stsd)
    mdia = _box(b'mdhd', mdhd) + _box(b'hdlr', hdlr) + _box(b'minf', _box(b'stbl', stbl))
    trak = _box(b'trak', _box(b'tkhd', tkhd) + _box(b'mdia', mdia))
    return _box(b'ftyp', b'isom\0\0\0\0') + _box(b'moov', trak)


@tagged('post_install', '-at_install')
class TestVideoChecks(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Platform = cls.env['medsos.platform']
        cls.youtube = Platform.search([('code', '=', 'youtube')])
        cls.linkedin = Platform.search([('code', '=', 'linkedin')])
        cls.content = cls.env['medsos.content'].create({'name': 'Video checks'})
        cls.accounts = {}
        for platform in (cls.youtube, cls.linkedin):
            cls.accounts[platform.code] = cls.env['medsos.account'].create({
                'name': f'{platform.name} account', 'platform_id': platform.id, 'external_id': 'X1',
                'state': 'connected', 'access_token': 'AT'})

    def test_video_info_reads_the_size_and_duration(self):
        info = video_info(io.BytesIO(mp4(1080, 1920, seconds=12)))
        self.assertEqual((info['width'], info['height'], round(info['duration']), round(info['fps'])),
                         (1080, 1920, 12, 30))

    def test_video_info_applies_the_rotation_of_phone_videos(self):
        # stored horizontal (1920x1080) but played vertical
        info = video_info(io.BytesIO(mp4(1920, 1080, matrix=ROTATE_90)))
        self.assertEqual((info['width'], info['height']), (1080, 1920))
        self.assertEqual(video_info(io.BytesIO(mp4(1920, 1080)))['width'], 1920)

    def _post(self, platform_code, width, height, seconds, **vals):
        media = self.env['medsos.media'].create({
            'content_id': self.content.id, 'name': 'clip', 'media_type': 'video',
            'external_url': 'https://example.com/clip.mp4'})
        post = self.env['medsos.post'].create(dict({
            'account_id': self.accounts[platform_code].id, 'content_id': self.content.id,
            'caption': 'Hello', 'post_type': 'reel', 'media_ids': [(6, 0, media.ids)]}, **vals))
        info = video_info(io.BytesIO(mp4(width, height, seconds=seconds, matrix=vals.pop('matrix', IDENTITY))))
        patcher = patch.object(type(media), '_video_info', lambda s: info)
        patcher.start()
        self.addCleanup(patcher.stop)
        return post

    def test_youtube_short_ok(self):
        post = self._post('youtube', 1080, 1920, 45)
        self.assertEqual(post._video_errors(), [])
        post._check_publishable()

    def test_youtube_short_too_long_and_horizontal(self):
        post = self._post('youtube', 1920, 1080, 200)
        errors = post._video_errors()
        self.assertEqual(len(errors), 2)
        self.assertIn('200 seconds', errors[0])
        self.assertIn('horizontal', errors[1])
        with self.assertRaises(UserError):
            post._check_publishable()

    def test_youtube_regular_video_has_no_short_limits(self):
        post = self._post('youtube', 1920, 1080, 600, post_type='video')
        self.assertEqual(post._video_errors(), [])

    def test_duration_limit_of_other_platforms(self):
        self.linkedin.sudo().max_video_duration = 60
        post = self._post('linkedin', 1080, 1080, 90)
        errors = post._video_errors()
        self.assertEqual(len(errors), 1)
        self.assertIn('LinkedIn accepts videos up to 60 seconds', errors[0])

    def test_unknown_video_is_not_blocked(self):
        post = self._post('youtube', 1080, 1920, 45)
        with patch.object(type(self.env['medsos.media']), '_video_info', lambda s: None):
            self.assertEqual(post._video_errors(), [])
