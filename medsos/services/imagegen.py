"""Render a social media image (gradient background + text + brand) with Pillow.

No AI image model and no network call: the picture is drawn in-process, in a few tens of
milliseconds. The fonts are the ones Odoo itself ships (web/static/fonts/google).
"""
import io
import math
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

# key -> label
LAYOUTS = {
    'bold': 'Bold',
    'minimal': 'Minimal',
    'quote': 'Quote',
    'split': 'Split',
}
# key -> label
PATTERNS = {
    'bubbles': 'Bubbles',
    'dots': 'Dots',
    'grid': 'Grid',
    'stripes': 'Stripes',
    'waves': 'Waves',
    'rings': 'Rings',
    'geometric': 'Geometric',
    'none': 'None',
}
TEXT_SCALES = {'small': 0.8, 'medium': 1.0, 'large': 1.2}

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


def _decorate(img, light, pattern='bubbles'):
    """Pattern drawn over the gradient, soft enough not to compete with the text. It is drawn at twice
    the size and scaled down, so that the edges are smooth."""
    if pattern not in PATTERNS or pattern == 'none':
        return img
    width, height = img.size
    k = 2
    w, h = width * k, height * k
    u = min(w, h)
    overlay = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    rgb = (0, 0, 0) if light else (255, 255, 255)

    def tone(alpha):
        return rgb + (int(alpha),)

    if pattern == 'bubbles':
        r = int(u * 0.55)
        draw.ellipse((w - r * 0.8, -r * 0.45, w + r * 0.2, r * 0.55), fill=tone(38 if not light else 22))
        draw.ellipse((-r * 0.35, h - r * 0.55, r * 0.65, h + r * 0.45), fill=tone(38 if not light else 22))
    elif pattern == 'dots':
        step, radius = u * 0.055, u * 0.0065
        diag = (w * w + h * h) ** 0.5
        y = step / 2
        while y < h:
            x = step / 2
            while x < w:
                fade = max(0.0, 1 - (((w - x) ** 2 + y ** 2) ** 0.5) / (diag * 0.95))
                if fade > 0.05:
                    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=tone(130 * fade))
                x += step
            y += step
    elif pattern == 'grid':
        step, line = u * 0.09, max(2, int(u * 0.0025))
        x = step / 2
        while x < w:
            draw.line((x, 0, x, h), fill=tone(34), width=line)
            x += step
        y = step / 2
        while y < h:
            draw.line((0, y, w, y), fill=tone(34), width=line)
            y += step
    elif pattern == 'stripes':
        step, line = u * 0.085, max(3, int(u * 0.022))
        x = -h
        while x < w:
            draw.line((x, h, x + h, 0), fill=tone(26), width=line)
            x += step
    elif pattern == 'waves':
        for i, (base, alpha) in enumerate(((0.70, 26), (0.79, 32), (0.88, 40))):
            amp, period = u * 0.035, w / (1.3 + i * 0.4)
            points = [(0, h)]
            x = 0
            while x <= w + 8:
                points.append((x, h * base + amp * math.sin(2 * math.pi * x / period + i * 1.7)))
                x += 8
            points.append((w, h))
            draw.polygon(points, fill=tone(alpha))
    elif pattern == 'rings':
        line = max(3, int(u * 0.0045))
        for cx, cy, gap, count, alpha in ((w * 0.94, h * 0.06, u * 0.13, 7, 70), (w * 0.04, h * 0.97, u * 0.11, 5, 45)):
            for n in range(1, count + 1):
                r = gap * n
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=tone(alpha), width=line)
    elif pattern == 'geometric':
        draw.polygon([(w, 0), (w, h * 0.48), (w * 0.52, 0)], fill=tone(34 if not light else 20))
        draw.polygon([(0, h), (0, h * 0.58), (w * 0.4, h)], fill=tone(28 if not light else 16))
        d = u * 0.07
        cx, cy = w * 0.86, h * 0.8
        draw.polygon([(cx, cy - d), (cx + d, cy), (cx, cy + d), (cx - d, cy)], fill=tone(40 if not light else 24))
    overlay = overlay.resize((width, height), Image.LANCZOS)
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


def _stack(blocks, gap, top, bottom):
    """Draw the blocks [(height, draw(y))] one under the other, centered between top and bottom."""
    if not blocks:
        return
    total = sum(height for height, _draw in blocks) + gap * (len(blocks) - 1)
    y = top + max(0, (bottom - top - total) // 2)
    for height, draw_block in blocks:
        draw_block(y)
        y += height + gap


def render(width, height, headline, support='', cta='', *, color_a=None, color_b=None,
           text_color=None, font='montserrat', align='left', logo=None, logo_position='top_left',
           brand_name='', tagline='', handle='', show_footer=True, layout='bold',
           text_scale='medium', pattern='bubbles', quality=92):
    """Return the JPEG bytes of the image.

    :param headline: main sentence (required)
    :param support: optional supporting sentence under the headline
    :param cta: optional call to action, drawn as a pill
    :param logo: bytes of the logo image, or None
    :param logo_position: top_left, top_right, bottom_left, bottom_right or none
    :param layout: bold, minimal, quote or split (see LAYOUTS)
    :param text_scale: small, medium or large (see TEXT_SCALES)
    :param pattern: pattern over the gradient (see PATTERNS)
    """
    headline = clean_text(headline)[:MAX_TEXT_LENGTH]
    support = clean_text(support)[:MAX_TEXT_LENGTH]
    cta = clean_text(cta)[:80]
    if not headline:
        raise ValueError('The image needs a headline.')
    if font not in FONTS:
        font = 'montserrat'
    if layout not in LAYOUTS:
        layout = 'bold'
    scale = TEXT_SCALES.get(text_scale, 1.0)
    split, quote, minimal = layout == 'split', layout == 'quote', layout == 'minimal'
    align = 'center' if (align == 'center' or quote) else 'left'

    rgb_a = hex_to_rgb(color_a, PRESETS[DEFAULT_PRESET][1])
    rgb_b = hex_to_rgb(color_b, PRESETS[DEFAULT_PRESET][2])
    middle = tuple((a + b) // 2 for a, b in zip(rgb_a, rgb_b))
    light_bg = luminance(middle) > 0.55
    if text_color and HEX_RE.match(text_color):
        ink = hex_to_rgb(text_color)
    else:
        ink = (24, 24, 27) if light_bg else (255, 255, 255)
    soft_ink = ink + (215,)

    img = _decorate(_gradient(width, height, rgb_a, rgb_b), light_bg, pattern)
    draw = ImageDraw.Draw(img, 'RGBA')

    unit = min(width, height)
    margin = int(unit * 0.085)
    # tall formats (story/reel): the apps cover the top and the bottom with their own interface
    safe = int(height * 0.1) if height / width > 1.6 else 0
    top, bottom = margin + safe, height - margin - safe
    text_w = width - 2 * margin

    # "split": the supporting text, the call to action and the footer sit on a light panel
    panel_top = int(height * (0.6 if height / width > 1.3 else 0.5)) if split else None
    if split:
        draw.rectangle((0, panel_top, width, height), fill=(255, 255, 255, 244))
        head_ink, body_ink, footer_ink, footer_soft = ink, (63, 63, 70, 255), (24, 24, 27, 255), (113, 113, 122, 255)
        pill_fill = rgb_a if luminance(rgb_a) <= luminance(rgb_b) else rgb_b
        pill_ink = (255, 255, 255) if luminance(pill_fill) < 0.5 else (24, 24, 27)
    else:
        head_ink, body_ink = ink + (255,), soft_ink
        footer_ink, footer_soft = ink + (255,), soft_ink
        pill_fill = ink
        pill_ink = (255, 255, 255) if luminance(ink) < 0.4 else (24, 24, 27)

    # logo and footer sizes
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
    logo_band = logo_h + pad * 2 + margin // 3
    free_top = top + (logo_band if logo_at_top else 0)
    free_bottom = bottom - ((footer_h + margin // 2) if footer_lines else 0) - (logo_band if logo_at_bottom else 0)
    free_bottom = max(free_bottom, free_top + int(unit * 0.3))

    gap = int(unit * 0.035)
    cta_h = int(unit * 0.075) if cta else 0
    cta_font = _font(font, True, max(20, int(unit * 0.032)))
    heavy = not (minimal or quote)
    head_start = unit * (0.095 if len(headline) < 60 else 0.075) * scale * (0.72 if minimal else 0.8 if quote else 0.85 if split else 1)
    head_min = int(unit * 0.035)

    def headline_block(max_h):
        head_font, lines, line_h = _fit(draw, headline, font, heavy, text_w, max_h, int(head_start), head_min)
        return line_h * len(lines), lambda y: _draw_lines(
            draw, lines, head_font, line_h, margin, y, text_w, align, head_ink)

    def support_block(max_h):
        start = int(unit * (0.036 if minimal else 0.04) * scale)
        sup_font, lines, line_h = _fit(draw, support, font, False, text_w, max_h, start, int(unit * 0.022), 1.35)
        return line_h * len(lines), lambda y: _draw_lines(
            draw, lines, sup_font, line_h, margin, y, text_w, align, body_ink)

    def cta_block():
        pill_w = int(draw.textlength(cta, font=cta_font) + cta_h * 0.9)
        px = margin if align == 'left' else margin + (text_w - pill_w) // 2

        def draw_cta(y):
            if minimal:
                draw.rounded_rectangle((px, y, px + pill_w, y + cta_h), radius=cta_h // 2, outline=ink + (255,), width=3)
                color = ink
            else:
                draw.rounded_rectangle((px, y, px + pill_w, y + cta_h), radius=cta_h // 2, fill=pill_fill + (255,))
                color = pill_ink
            tw = draw.textlength(cta, font=cta_font)
            draw.text((px + (pill_w - tw) / 2, y + (cta_h - cta_font.size) / 2 - cta_font.size * 0.08),
                      cta, font=cta_font, fill=color)
        return cta_h, draw_cta

    def mark_block():  # big opening quotation mark
        mark_font = _font(font, True, int(unit * 0.3))

        def draw_mark(y):
            w = draw.textlength('\u201c', font=mark_font)
            x = margin + (text_w - w) / 2
            draw.text((x, y - int(unit * 0.085)), '\u201c', font=mark_font, fill=ink + (120,))
        return int(unit * 0.11), draw_mark

    def accent_block():  # short bar above the headline
        bar_h = max(6, int(unit * 0.012))
        return bar_h, lambda y: draw.rounded_rectangle(
            (margin, y, margin + int(unit * 0.12), y + bar_h), radius=bar_h // 2, fill=ink + (255,))

    def line_block():  # short rule between the quote and its supporting line
        return max(4, int(unit * 0.008)), lambda y: draw.rounded_rectangle(
            (margin + (text_w - int(unit * 0.1)) // 2, y, margin + (text_w + int(unit * 0.1)) // 2,
             y + max(4, int(unit * 0.008))), radius=2, fill=ink + (180,))

    if split:
        head_top, head_bottom = free_top, panel_top - margin // 3
        body_top, body_bottom = panel_top + margin // 2, free_bottom
        blocks = [headline_block(max(head_bottom - head_top, int(unit * 0.2)))]
        _stack(blocks, gap, head_top, head_bottom)
        body = []
        reserved = (cta_h + gap) if cta else 0
        if support:
            body.append(support_block(max(body_bottom - body_top - reserved, int(unit * 0.1))))
        if cta:
            body.append(cta_block())
        _stack(body, gap, body_top, body_bottom)
    else:
        blocks, reserved = [], 0
        if quote:
            blocks.append(mark_block())
            reserved += blocks[-1][0] + gap
        if minimal:
            blocks.append(accent_block())
            reserved += blocks[-1][0] + gap
        if support and quote:
            reserved += max(4, int(unit * 0.008)) + gap
        if cta:
            reserved += cta_h + gap
        avail = max(free_bottom - free_top - reserved, int(unit * 0.25))
        share = 0.28 if support else 0
        blocks.append(headline_block(int(avail * (1 - share)) - (gap if support else 0)))
        if support:
            if quote:
                blocks.append(line_block())
            blocks.append(support_block(int(avail * share)))
        if cta:
            blocks.append(cta_block())
        _stack(blocks, gap, free_top, free_bottom)

    # logo, on a white rounded backdrop when it would blend into the background
    if logo_img:
        lx = margin if logo_position.endswith('left') else width - margin - logo_img.width
        ly = top if logo_at_top else bottom - logo_h
        if logo_at_bottom and footer_lines:
            ly -= footer_h + margin // 2
        if _logo_needs_backdrop(logo_img, middle if not (split and logo_at_bottom) else (255, 255, 255)):
            draw.rounded_rectangle(
                (lx - pad, ly - pad, lx + logo_img.width + pad, ly + logo_h + pad),
                radius=int((logo_h + 2 * pad) * 0.28), fill=(255, 255, 255, 235))
        img.paste(logo_img, (lx, ly), logo_img)

    # footer
    fy = bottom - footer_h
    for text, f in footer_lines:
        tw = draw.textlength(text, font=f)
        fx = margin if align == 'left' else (width - tw) / 2
        draw.text((fx, fy), text, font=f, fill=footer_ink if f is small_bold else footer_soft)
        fy += int(f.size * 1.4)

    out = io.BytesIO()
    img.save(out, 'JPEG', quality=quality, subsampling=0, optimize=True)
    return out.getvalue()
