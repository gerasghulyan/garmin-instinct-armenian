"""Draw Armenian into Garmin's bitmap fonts, sized like the font's own Latin letters.

Garmin's monochrome watches (Instinct 3 Solar) list only APAC and emoji fonts in
`GARMIN/ExtData`, none with Armenian, so notifications show question marks. Adding Armenian to
a font the watch already loads lets it draw Armenian, as Georgian does in this project.

Noto Sans Armenian is drawn at the pixel size whose Armenian x-height (ARMENIAN_X) is closest
to the host's Latin x-height (LATIN_X), measured on the bitmaps. Hosts without Latin letters
(Thai, emoji) are sized from their nominal pixel size instead. 1-bit fonts get aliased glyphs.
"""

import io
import re
from dataclasses import dataclass
from math import ceil
from statistics import median

from .codec import bits_per_pixel, decode, encode, tile_size, trailing_padding

# Armenian capitals, modifiers and punctuation, small letters, hyphen, and the dram sign.
ARMENIAN = (*range(0x0531, 0x0557), *range(0x0559, 0x058B), *range(0x058D, 0x0590))
ARMENIAN_X = "աոսռւ"
LATIN_X = "acemnorsuvwxz"
# Armenian x-height as a fraction of the nominal size, for hosts without Latin letters.
NOMINAL_X_HEIGHT = 0.55
# At most this many pixels of a glyph may fall outside the template's row; they are dropped.
MAX_CLIPPED_PIXELS = 2
# Antialiased coverage (0-255) from which a pixel counts as ink. Below half thickens the
# strokes, which keeps thin Noto strokes whole on 1-bit screens.
INK_THRESHOLD = 96
# Blank columns kept on each side of an Armenian glyph: Garmin's Latin tiles average under two
# in all, while Noto's own side bearings left Armenian spread out on the watch.
SIDE_GAP = 1
# The glyph that test builds draw as their family's marker digit and part size.
MARKER = "Ֆ"


@dataclass(frozen=True)
class Family:
    """One of a watch's font families: the part prefix, its name and the marker digit it draws
    for MARKER in test builds."""

    name: str
    prefix: str
    marker: str


FAMILIES = (
    Family("chinese", "006-D8448", "1"),
    Family("japanese", "006-D8944", "2"),
    Family("korean", "006-D8945", "3"),
    Family("vietnamese", "006-D8946", "4"),
    Family("thai", "006-D8947", "5"),
    Family("emoji", "006-D8952", "6"),
)

# The ExtData fonts an Instinct 3 Solar 45mm (006-B4585-00, software 15.19) lists in
# GarminDevice.xml.
INSTINCT_3_SOLAR_PARTS = (
    "006-D8448-47", "006-D8448-49", "006-D8448-50", "006-D8448-51",
    "006-D8944-40", "006-D8944-42", "006-D8944-43", "006-D8944-44",
    "006-D8945-40", "006-D8945-42", "006-D8945-43", "006-D8945-44",
    "006-D8946-29", "006-D8946-31", "006-D8946-32", "006-D8946-33",
    "006-D8947-40", "006-D8947-42", "006-D8947-43", "006-D8947-44",
    "006-D8952-00",
)


def family_of(part):
    """The Family whose prefix `part` has. Raises ValueError for an unknown family."""
    for family in FAMILIES:
        if part.startswith(family.prefix + "-"):
            return family
    raise ValueError(f"{part} is not in a known font family")


def nominal_size(product_name):
    """The pixel size and wght Garmin's catalog name gives: "Kosugi Bold 18px" -> (18, 700)."""
    match = re.search(r"(\d+)\s*px", product_name)
    if not match:
        raise ValueError(f"no pixel size in {product_name!r}")
    return int(match.group(1)), 700 if "Bold" in product_name else 500


class Outlines:
    """Noto Sans Armenian at one weight, drawable at any pixel size."""

    def __init__(self, font_path, weight):
        from fontTools.ttLib import TTFont
        from fontTools.varLib import instancer

        with TTFont(font_path) as ttf:
            missing = set(ARMENIAN) - ttf.getBestCmap().keys()
            if missing:
                raise ValueError(f"font lacks Armenian code points: {sorted(missing)}")
            axes = {a.axisTag: (a.minValue, a.maxValue) for a in ttf["fvar"].axes}
            low, high = axes.get("wght", (None, None))
            if low is None or not low <= weight <= high:
                raise ValueError(f"font has no weight {weight} on its wght axis")
            location = {tag: None for tag in axes} | {"wght": weight}
            buffer = io.BytesIO()
            instancer.instantiateVariableFont(ttf, location).save(buffer)
        self._data = buffer.getvalue()
        self._fonts = {}

    def font(self, size):
        from PIL import ImageFont

        if size not in self._fonts:
            self._fonts[size] = ImageFont.truetype(io.BytesIO(self._data), size)
        return self._fonts[size]


def draw(font, char, height, baseline, threshold=INK_THRESHOLD):
    """Draw `char` on a row `height` pixels tall, baseline `baseline` pixels down: antialiased,
    then each pixel with coverage of at least `threshold` (0-255) is ink.

    Returns (width, ink as one 0/1 byte per pixel inside the row, ink pixels outside it).
    """
    from PIL import Image, ImageDraw

    left, top, right, bottom = font.getbbox(char, anchor="ls")
    x = max(0, -left)
    width = max(1, ceil(font.getlength(char)) + x, right + x)
    above, below = max(0, -(baseline + top)), max(0, baseline + bottom - height)
    image = Image.new("L", (width, above + height + below))
    ImageDraw.Draw(image).text((x, above + baseline), char, font=font, anchor="ls", fill=255)
    if below:
        # Garmin's CJK rows leave 2-3 pixels under the baseline, less than Armenian
        # descenders need: squash the part under the baseline into the rows there are.
        room = height - baseline
        tail = image.crop((0, above + baseline, width, above + height + below))
        image.paste(tail.resize((width, room), Image.Resampling.BOX), (0, above + baseline))
        image = image.crop((0, 0, width, above + height))
    ink = bytes(1 if pixel >= threshold else 0 for pixel in image.tobytes())
    inside = ink[above * width:(above + height) * width]
    outside = sum(ink[:above * width])
    return width, inside, outside


def tighten(width, inside, height, gap=SIDE_GAP):
    """A drawn glyph (`draw`'s width and inside) cut to its inked columns plus `gap` blank
    columns on each side. Garmin's tiles carry no side bearings: a tile's width is its advance."""
    inked = [x for x in range(width) if any(inside[y * width + x] for y in range(height))]
    if not inked:
        return width, inside
    left, right = inked[0], inked[-1] + 1
    blank = bytes(gap)
    rows = (blank + inside[y * width + left:y * width + right] + blank for y in range(height))
    return right - left + 2 * gap, b"".join(rows)


def ink_rows(levels, width, height):
    """How many rows of a glyph (one level byte per pixel) have ink."""
    return sum(1 for y in range(height) if any(levels[y * width:(y + 1) * width]))


def tile_ink_rows(tile, height, bits):
    """`ink_rows` of a stored (width, bitmap) tile at `bits` per pixel."""
    width, bitmap = tile
    stride = tile_size(width, 1, bits)
    return sum(1 for y in range(height) if any(bitmap[y * stride:(y + 1) * stride]))


def pack(levels, width, height, bits):
    """A (width, bitmap) tile from one 0/1 byte per pixel, at `bits` per pixel, least
    significant pixel first, rows padded to whole bytes."""
    stride = tile_size(width, 1, bits)
    packed = bytearray(stride * height)
    full = (1 << bits) - 1
    for i, level in enumerate(levels):
        if level:
            y, x = divmod(i, width)
            packed[y * stride + (x * bits) // 8] |= full << ((x * bits) % 8)
    return width, bytes(packed)


def host_x_height(cmap, height, bits, nominal):
    """The x-height Armenian is sized to: the median inked rows of the host's LATIN_X letters,
    or NOMINAL_X_HEIGHT of `nominal` when the host has none of them."""
    letters = [cmap[ord(c)] for c in LATIN_X if ord(c) in cmap]
    if not letters:
        return round(nominal * NOMINAL_X_HEIGHT)
    return median(tile_ink_rows(tile, height, bits) for tile in letters)


def fits(font, height, baseline):
    """Whether every Armenian glyph drawn with `font` loses at most MAX_CLIPPED_PIXELS."""
    return all(draw(font, chr(cp), height, baseline)[2] <= MAX_CLIPPED_PIXELS for cp in ARMENIAN)


def choose_size(data, outlines, nominal, target=None):
    """The pixel size for Armenian in the stock font `data` whose catalog size is `nominal`:
    Armenian x-height closest to `target`, by default the host's (`host_x_height`), ties to the
    smaller size, then smaller until every glyph fits the row. Raises ValueError when nothing
    fits."""
    header, _, cmap = decode(data)
    height, baseline = header.height, header.baseline
    if target is None:
        target = host_x_height(cmap, height, bits_per_pixel(header), nominal)

    def x_height(size):
        font = outlines.font(size)
        drawn = (draw(font, c, height, baseline) for c in ARMENIAN_X)
        return median(ink_rows(inside, width, height) for width, inside, _ in drawn)

    size = min(range(4, 2 * nominal + 1), key=lambda s: (abs(x_height(s) - target), s))
    while size >= 4:
        if fits(outlines.font(size), height, baseline):
            return size
        size -= 1
    raise ValueError("Armenian does not fit the template")


def with_armenian(data, outlines, size, marker=None):
    """`data` with every ARMENIAN glyph drawn from `outlines` at `size` pixels. Existing glyphs
    are kept; a font that already maps Armenian is rejected. With `marker` (short text such as
    "4-18"), MARKER is drawn as that text instead, so a test build shows which font the watch
    used."""
    header, footer, cmap = decode(data)
    present = [cp for cp in ARMENIAN if cp in cmap]
    if present:
        raise ValueError(f"font already maps Armenian: {', '.join(f'U+{cp:04X}' for cp in present)}")
    height, baseline = header.height, header.baseline
    bits = bits_per_pixel(header)
    font = outlines.font(size)
    for cp in ARMENIAN:
        char = marker if marker is not None and chr(cp) == MARKER else chr(cp)
        width, inside, lost = draw(font, char, height, baseline)
        width, inside = tighten(width, inside, height)
        if width > 255 or lost > MAX_CLIPPED_PIXELS:
            raise ValueError(f"Armenian glyph U+{cp:04X} does not fit the template")
        if not any(inside):
            raise ValueError(f"Armenian glyph U+{cp:04X} is empty")
        cmap[cp] = pack(inside, width, height, bits)
    return encode(header, footer, cmap, align=4 if trailing_padding(data) else 1)
