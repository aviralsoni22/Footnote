"""Find the pages of a PDF that seem to show a chart. A model looks at those, and says if it is one.

It is better to ask the model for nothing than to miss a chart. But photos, and the lines and shading
around tables, are on almost every page of some reports, and would use up the limit on charts.
"""

import ctypes
from collections import Counter, defaultdict

from pypdfium2 import raw

LEAST_WIDTH, LEAST_HEIGHT = 0.2, 0.1  # parts of the page; a logo is smaller
WHOLE_PAGE = 0.9  # a picture this large is the background, or the page itself was scanned
LEAST_BARS = 3
LEAST_CORNERS = 8  # in the line of a line chart; a box has 4 or 5
PALE = 200  # of 255; the shading behind the rows of a table
FEW_COLOURS = (
    0.6  # of a picture: a chart is mostly paper and a few plain colours, and a photo is not
)


def find_chart(page) -> str | None:
    """ "picture" if the page has a picture of a real size, "drawn" if a chart is drawn on it."""
    width, height = page.get_size()
    shapes = []
    for item in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_PATH]):
        left, bottom, right, top = item.get_bounds()
        wide, high = (right - left) / width, (top - bottom) / height
        is_large = wide > LEAST_WIDTH and high > LEAST_HEIGHT
        if item.type == raw.FPDF_PAGEOBJ_IMAGE:
            is_page = wide > WHOLE_PAGE and high > WHOLE_PAGE
            if is_large and not is_page and not is_photo(page, item):
                return "picture"
        elif is_large and is_bent(item) and not is_shading(item):
            return "drawn"
        # In points: a thinner one is a line.
        elif wide * width > 3 and high * height > 3 and not is_pale(item):
            shapes.append((left, bottom, right, top))
    return "drawn" if has_bars(shapes) else None


def is_bent(path) -> bool:
    """A line of a chart has many corners, and a pie has curves. A box or a rule has neither."""
    count = raw.FPDFPath_CountSegments(path)
    kinds = {
        raw.FPDFPathSegment_GetType(raw.FPDFPath_GetPathSegment(path, number))
        for number in range(min(count, 50))
    }
    return raw.FPDF_SEGMENT_BEZIERTO in kinds or count > LEAST_CORNERS


def is_photo(page, item) -> bool:
    """Whether the five most common colours of a picture cover little of it."""
    width, height = page.get_size()
    left, bottom, right, top = item.get_bounds()
    around = (max(left, 0), max(bottom, 0), max(width - right, 0), max(height - top, 0))
    seen = page.render(scale=0.25, crop=around).to_pil().convert("RGB").tobytes()
    colours = Counter(zip(*(iter(shade // 16 for shade in seen),) * 3, strict=True))
    return sum(times for _, times in colours.most_common(5)) < FEW_COLOURS * colours.total()


def is_shading(path) -> bool:
    fill, line = ctypes.c_int(), ctypes.c_int()
    raw.FPDFPath_GetDrawMode(path, fill, line)
    return bool(fill.value) and not line.value and is_pale(path)


def is_pale(path) -> bool:
    red, green, blue, solid = (ctypes.c_uint() for _ in range(4))
    raw.FPDFPageObj_GetFillColor(path, red, green, blue, solid)
    return min(red.value, green.value, blue.value) >= PALE


def has_bars(shapes: list[tuple]) -> bool:
    """Bars start on one line and end at different heights. The cells of a table are all as high."""
    standing, lying = defaultdict(set), defaultdict(set)
    for left, bottom, right, top in shapes:
        standing[round(bottom)].add((round(left), round(top)))
        lying[round(left)].add((round(bottom), round(right)))
    return any(
        len(bars) >= LEAST_BARS and len({end for _, end in bars}) >= LEAST_BARS
        for bars in [*standing.values(), *lying.values()]
    )
