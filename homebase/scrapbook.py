"""The picture of Wilson's scrapbook: a postcard for each place he has dreamt of. Plain data in, PNG BytesIO out."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

PAGE, BLANK, EDGE, DOT, EMPTY = "#f4ead8", "#e9dcc4", "#fffdf8", "#e0803f", "#dccbad"
COLUMNS, FINDS = 3, 4
CARD_W, CARD_H, GAP, DOTS = 720, 450, 60, 90  # drawn at twice the final size, which smooths the curves
FRAME, CORNER, RADIUS = 14, 44, 24


def page(cards: list[tuple[Path, int]]) -> BytesIO:
    """`cards` is (postcard, finds so far) for every place in order. A place with none is a blank card."""
    rows = -(-len(cards) // COLUMNS)
    width = COLUMNS * (CARD_W + GAP) + GAP
    sheet = Image.new("RGB", (width, rows * (CARD_H + DOTS + GAP) + GAP), PAGE)
    draw = ImageDraw.Draw(sheet)
    inner = (CARD_W - 2 * FRAME, CARD_H - 2 * FRAME)
    mask = Image.new("L", inner)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, inner[0] - 1, inner[1] - 1), CORNER - FRAME, fill=255)
    for index, (picture, count) in enumerate(cards):
        row, column = divmod(index, COLUMNS)
        in_row = min(COLUMNS, len(cards) - row * COLUMNS)
        left = (width - in_row * (CARD_W + GAP) + GAP) // 2 + column * (CARD_W + GAP)  # a short last row sits in the middle
        top = GAP + row * (CARD_H + DOTS + GAP)
        draw.rounded_rectangle((left, top, left + CARD_W, top + CARD_H), CORNER, fill=EDGE if count else BLANK)
        if not count:
            continue
        with Image.open(picture) as art:
            sheet.paste(ImageOps.fit(art.convert("RGB"), inner), (left + FRAME, top + FRAME), mask)
        for dot in range(FINDS):
            x = left + CARD_W // 2 + round((dot - (FINDS - 1) / 2) * 3 * RADIUS)
            y = top + CARD_H + DOTS // 2 + 6
            draw.ellipse((x - RADIUS, y - RADIUS, x + RADIUS, y + RADIUS), fill=DOT if dot < count else EMPTY)
    buffer = BytesIO()
    sheet.resize((width // 2, sheet.height // 2), Image.LANCZOS).save(buffer, "PNG")
    buffer.seek(0)
    return buffer
