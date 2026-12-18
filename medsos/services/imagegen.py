"""Render a social media image (gradient background + text + brand) with Pillow.

No AI image model and no network call: the picture is drawn in-process, in a few tens of
milliseconds. The fonts are the ones Odoo itself ships (web/static/fonts/google).
"""
import io
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from odoo.tools import file_path

# key -> (label, font folder, regular file, bold file)
FONTS = {
    'montserrat': ('Montserrat', 'Montserrat', 'Montserrat-Medium.ttf', 'Montserrat-ExtraBold.ttf'),
    'roboto': ('Roboto', 'Roboto', 'Roboto-Regular.ttf', 'Roboto-Black.ttf'),
    'open_sans': ('Open Sans', 'Open_Sans', 'Open_Sans-Regular.ttf', 'Open_Sans-ExtraBold.ttf'),
    'raleway': ('Raleway', 'Raleway', 'Raleway-Medium.ttf', 'Raleway-ExtraBold.ttf'),
    'oswald': ('Oswald', 'Oswald', 'Oswald-Regular.ttf', 'Oswald-Bold.ttf'),
}

# key -> (label, first color, second color)
PRESETS = {
    'violet': ('Violet', '#6D28D9', '#EC4899'),
    'sunset': ('Sunset', '#F97316', '#DB2777'),
    'ocean': ('Ocean', '#0EA5E9', '#1E3A8A'),
    'forest': ('Forest', '#10B981', '#064E3B'),
    'midnight': ('Midnight', '#1E293B', '#4338CA'),
    'gold': ('Gold', '#F59E0B', '#B45309'),
}
DEFAULT_PRESET = 'violet'

# key -> (label, width, height)
SIZES = {
    'square': ('Square 1080x1080', 1080, 1080),
    'portrait': ('Portrait 1080x1350', 1080, 1350),
    'story': ('Story / Reel 1080x1920', 1080, 1920),
    'landscape': ('Landscape 1200x630', 1200, 630),
}

HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
MAX_LOGO_SIDE = 512
MAX_TEXT_LENGTH = 600


# emoji and symbols that the fonts above cannot draw (they would show as empty boxes)
_UNDRAWABLE = re.compile('[\U00010000-\U0010ffff\u2190-\u21ff\u2300-\u23ff\u2600-\u27bf\u2b00-\u2bff'
                         '\ufe00-\ufe0f\u200d\ud800-\udfff]')


def clean_text(text):
    """Text that the fonts can draw: no emoji, no markdown emphasis, no stray spaces."""
    text = _UNDRAWABLE.sub('', text or '')
    text = re.sub(r'[*_`#]+', '', text)
    return re.sub(r'[ \t]+', ' ', text).strip()


def hex_to_rgb(value, fallback='#6D28D9'):
    value = value if value and HEX_RE.match(value) else fallback
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def luminance(rgb):
    """Relative luminance, 0 (black) to 1 (white)."""
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@lru_cache(maxsize=64)
def _font(key, bold, size):
    _label, folder, regular, heavy = FONTS.get(key) or FONTS['montserrat']
    return ImageFont.truetype(file_path('web/static/fonts/google/%s/%s' % (folder, heavy if bold else regular)), size)


def _gradient(width, height, color_a, color_b):
    """Diagonal gradient. The blend mask is computed on a tiny grid and scaled up."""
    n = 48
    mask = Image.new('L', (n, n))
    mask.putdata([int(255 * (x + y) / (2 * (n - 1))) for y in range(n) for x in range(n)])
    mask = mask.resize((width, height), Image.BICUBIC)
    return Image.composite(Image.new('RGB', (width, height), color_b),
                           Image.new('RGB', (width, height), color_a), mask)


def _decorate(img, light):
    """Two soft translucent circles: it avoids a flat look without competing with the text."""
    width, height = img.size
    overlay = Image.new('RGBA', img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    tone = (255, 255, 255, 38) if not light else (0, 0, 0, 22)
    r = int(min(width, height) * 0.55)
    draw.ellipse((width - r * 0.8, -r * 0.45, width + r * 0.2, r * 0.55 + r * 0.0), fill=tone)
    draw.ellipse((-r * 0.35, height - r * 0.55, r * 0.65, height + r * 0.45), fill=tone)
    return Image.alpha_composite(img.convert('RGBA'), overlay).convert('RGB')


def _wrap(draw, text, font, max_width):
    lines = []
    for paragraph in text.split('\n'):
        line = ''
        for word in paragraph.split():
            trial = f'{line} {word}'.strip()
            if draw.textlength(trial, font=font) <= max_width or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def _fit(draw, text, font_key, bold, max_width, max_height, start, minimum, spacing=1.18):
    """The biggest font size at which the wrapped text fits in the box."""
    size = start
    while True:
        font = _font(font_key, bold, size)
        lines = _wrap(draw, text, font, max_width)
        height = int(size * spacing) * len(lines)
        widest = max((draw.textlength(line, font=font) for line in lines), default=0)
        if (height <= max_height and widest <= max_width) or size <= minimum:
            return font, lines, int(size * spacing)
        size -= 2


def _draw_lines(draw, lines, font, line_height, x, y, width, align, fill):
    for line in lines:
        w = draw.textlength(line, font=font)
        lx = x if align == 'left' else x + (width - w) / 2
        draw.text((lx, y), line, font=font, fill=fill)
        y += line_height
    return y


def _prepare_logo(data, target_height):
    if not data:
        return None
    try:
        logo = Image.open(io.BytesIO(data))
        logo.thumbnail((MAX_LOGO_SIDE, MAX_LOGO_SIDE))
        logo = logo.convert('RGBA')
    except Exception:  # an unreadable logo must not block the image
        return None
    ratio = target_height / logo.height
    return logo.resize((max(1, int(logo.width * ratio)), target_height), Image.LANCZOS)


def _logo_needs_backdrop(logo, background_rgb):
    """True when the logo would blend into the background (similar brightness)."""
    pixels = [p for p in logo.resize((16, 16)).getdata() if p[3] > 128]
    if not pixels:
        return False
    avg = tuple(sum(p[i] for p in pixels) // len(pixels) for i in range(3))
    return abs(luminance(avg) - luminance(background_rgb)) < 0.3


def render(width, height, headline, support='', cta='', *, color_a=None, color_b=None,
           text_color=None, font='montserrat', align='left', logo=None, logo_position='top_left',
           brand_name='', tagline='', handle='', show_footer=True, quality=92):
    """Return the JPEG bytes of the image.

    :param headline: main sentence (required)
    :param support: optional supporting sentence under the headline
    :param cta: optional call to action, drawn as a pill
    :param logo: bytes of the logo image, or None
    :param logo_position: top_left, top_right, bottom_left, bottom_right or none
    """
    headline = clean_text(headline)[:MAX_TEXT_LENGTH]
    support = clean_text(support)[:MAX_TEXT_LENGTH]
    cta = clean_text(cta)[:80]
    if not headline:
        raise ValueError('The image needs a headline.')
    if font not in FONTS:
        font = 'montserrat'
    align = 'center' if align == 'center' else 'left'

    rgb_a = hex_to_rgb(color_a, PRESETS[DEFAULT_PRESET][1])
    rgb_b = hex_to_rgb(color_b, PRESETS[DEFAULT_PRESET][2])
    middle = tuple((a + b) // 2 for a, b in zip(rgb_a, rgb_b))
    light_bg = luminance(middle) > 0.55
    if text_color and HEX_RE.match(text_color):
        ink = hex_to_rgb(text_color)
    else:
        ink = (24, 24, 27) if light_bg else (255, 255, 255)
    soft_ink = ink + (215,)

    img = _decorate(_gradient(width, height, rgb_a, rgb_b), light_bg)
    draw = ImageDraw.Draw(img, 'RGBA')

    unit = min(width, height)
    margin = int(unit * 0.085)
    # tall formats (story/reel): the apps cover the top and the bottom with their own interface
    safe = int(height * 0.1) if height / width > 1.6 else 0
    top, bottom = margin + safe, height - margin - safe
    inner = width - 2 * margin

    # header (logo) and footer (name, handle, tagline) heights
    logo_h = int(unit * 0.085)
    logo_img = _prepare_logo(logo, logo_h) if logo_position != 'none' else None
    small = _font(font, False, max(18, int(unit * 0.026)))
    small_bold = _font(font, True, max(18, int(unit * 0.026)))
    footer_lines = []
    if show_footer:
        title = ' · '.join(p for p in (brand_name, handle) if p)
        if title:
            footer_lines.append((title, small_bold))
        if tagline:
            footer_lines.append((tagline, small))
    footer_h = sum(int(f.size * 1.4) for _t, f in footer_lines)

    logo_at_top = bool(logo_img) and logo_position.startswith('top')
    logo_at_bottom = bool(logo_img) and logo_position.startswith('bottom')
    pad = int(logo_h * 0.18)
    block_top = top + (logo_h + pad * 2 + margin // 3 if logo_at_top else 0)
    block_bottom = bottom - ((footer_h + margin // 2) if footer_lines else 0) \
        - (logo_h + pad * 2 + margin // 3 if logo_at_bottom else 0)

    # text block, vertically centered in the free area
    text_w = inner
    cta_h = int(unit * 0.075) if cta else 0
    gap = int(unit * 0.035)
    avail = max(block_bottom - block_top, int(unit * 0.3))
    support_share = 0.28 if support else 0
    head_font, head_lines, head_lh = _fit(
        draw, headline, font, True, text_w,
        int((avail - cta_h) * (1 - support_share)) - (gap if support else 0),
        int(unit * (0.095 if len(headline) < 60 else 0.075)), int(unit * 0.04))
    sup_font = sup_lines = sup_lh = None
    sup_total = 0
    if support:
        sup_font, sup_lines, sup_lh = _fit(
            draw, support, font, False, text_w, int(avail * support_share),
            int(unit * 0.04), int(unit * 0.024), 1.35)
        sup_total = sup_lh * len(sup_lines) + gap
    total = head_lh * len(head_lines) + sup_total + (cta_h + gap if cta else 0)
    y = block_top + max(0, (avail - total) // 2)

    y = _draw_lines(draw, head_lines, head_font, head_lh, margin, y, text_w, align, ink)
    if support:
        y += gap
        y = _draw_lines(draw, sup_lines, sup_font, sup_lh, margin, y, text_w, align, soft_ink)
    if cta:
        y += gap
        cta_font = _font(font, True, max(20, int(unit * 0.032)))
        pill_w = int(draw.textlength(cta, font=cta_font) + cta_h * 0.9)
        px = margin if align == 'left' else margin + (text_w - pill_w) // 2
        draw.rounded_rectangle((px, y, px + pill_w, y + cta_h), radius=cta_h // 2, fill=ink + (255,))
        pill_ink = (255, 255, 255) if luminance(ink) < 0.4 else (24, 24, 27)
        tw = draw.textlength(cta, font=cta_font)
        draw.text((px + (pill_w - tw) / 2, y + (cta_h - cta_font.size) / 2 - cta_font.size * 0.08),
                  cta, font=cta_font, fill=pill_ink)

    # logo, on a white rounded backdrop when it would blend into the background
    if logo_img:
        lx = margin if logo_position.endswith('left') else width - margin - logo_img.width
        ly = top if logo_at_top else bottom - logo_h
        if logo_at_bottom and footer_lines:
            ly -= footer_h + margin // 2
        if _logo_needs_backdrop(logo_img, middle):
            draw.rounded_rectangle(
                (lx - pad, ly - pad, lx + logo_img.width + pad, ly + logo_h + pad),
                radius=int((logo_h + 2 * pad) * 0.28), fill=(255, 255, 255, 235))
        img.paste(logo_img, (lx, ly), logo_img)

    # footer
    fy = bottom - footer_h
    for text, f in footer_lines:
        tw = draw.textlength(text, font=f)
        fx = margin if align == 'left' else (width - tw) / 2
        draw.text((fx, fy), text, font=f, fill=ink + (255,) if f is small_bold else soft_ink)
        fy += int(f.size * 1.4)

    out = io.BytesIO()
    img.save(out, 'JPEG', quality=quality, subsampling=0, optimize=True)
    return out.getvalue()
