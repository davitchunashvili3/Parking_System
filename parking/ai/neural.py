"""Neural network: read a licence plate from a photo.

1. Local threshold turns the photo into dark blobs.
2. Blobs of equal height standing in a row are candidate characters.
3. A multilayer perceptron classifies each 24x16 blob. Its weights come from scripts/train_plate_net.py;
   forward() below is the whole network.
4. The plate format (AA-123-BB, older ABC-123) separates look-alikes such as O and 0.
"""

import base64
import io
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError
from scipy import ndimage

CLASSES = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
HEIGHT, WIDTH = 24, 16
FORMATS = ("LLDDDLL", "LLLDDD")
_ALLOWED = {"D": np.array([c.isdigit() for c in CLASSES]), "L": np.array([c.isalpha() for c in CLASSES])}
SURE = 0.5  # typical probability per character below which the row of blobs is not a plate
WEIGHTS = Path(__file__).with_name("plate_net.npz")


@cache
def network():
    with np.load(WEIGHTS) as saved:
        return dict(saved)


def forward(net, x):
    """The whole network: 384 pixels -> two ReLU layers -> softmax over 36 characters.

    Returns the values of every layer; training needs them all, reading a plate only the last.
    """
    layers = [x]
    last = len(net) // 2 - 1
    for i in range(last + 1):
        x = x @ net[f"w{i}"] + net[f"b{i}"]
        if i < last:
            x = np.maximum(x, 0)
        else:
            x = np.exp(x - x.max(axis=1, keepdims=True))
            x /= x.sum(axis=1, keepdims=True)
        layers.append(x)
    return layers


def normalise(blob):
    """Scale a boolean blob to 24 px high, keeping its proportions so that 1 and I stay narrow."""
    h, w = blob.shape
    width = min(WIDTH, max(1, round(w * HEIGHT / h)))
    image = Image.fromarray(blob.astype(np.uint8) * 255).resize((width, HEIGHT), Image.Resampling.BILINEAR)
    glyph = np.zeros((HEIGHT, WIDTH), np.float32)
    left = (WIDTH - width) // 2
    glyph[:, left:left + width] = np.asarray(image, np.float32) / 255
    return glyph


# shortcut: one-line plates only, so square two-line plates are typed in by hand; pair two rows of blobs if they matter
def _rows_of_blobs(dark):
    """Yield (glyphs, boxes) for blobs that could be one line of text: similar height, small gaps, level neighbours."""
    labels, _ = ndimage.label(dark)
    boxes = []
    for number, (ys, xs) in enumerate(ndimage.find_objects(labels), start=1):
        h, w = ys.stop - ys.start, xs.stop - xs.start
        if h >= 10 and h < 0.9 * dark.shape[0] and 0.08 <= w / h <= 1.2:
            boxes.append((xs.start, ys.start, w, h, number, ys, xs))
    boxes.sort(key=lambda b: b[0])
    used = set()
    for i, first in enumerate(boxes):
        if i in used:
            continue
        row, members = [first], [i]
        for j in range(i + 1, len(boxes)):
            x, y, w, h = boxes[j][:4]
            px, py, pw, ph = row[-1][:4]
            if x - (px + pw) > 2.2 * ph:
                break
            level = abs((y + h / 2) - (py + ph / 2)) < 0.3 * ph
            if level and abs(h - ph) < 0.2 * ph and x >= px + 0.6 * pw:
                row.append(boxes[j])
                members.append(j)
        if len(row) >= 6:
            used.update(members)
            glyphs = np.stack([normalise(labels[ys, xs] == number) for *_, number, ys, xs in row])
            yield glyphs, np.array([box[:4] for box in row], float)


def _printed(boxes):
    """Plate characters are printed: equally tall and on one straight line. Chance blobs are not.

    Measured on photos, plates stay within 0.012 and 0.025; random noise starts at about 0.07 off the line.
    """
    x, y, w, h = boxes.T
    centre_x, centre_y = x + w / 2, y + h / 2
    off_line = np.abs(centre_y - np.polyval(np.polyfit(centre_x, centre_y, 1), centre_x)).max()
    return h.std() / h.mean() < 0.06 and off_line / h.mean() < 0.06


def read_plate(data: bytes):
    """Return {plate, confidence, characters}, or None when the photo has no readable plate."""
    try:
        photo = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("L")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("not an image") from None
    photo.thumbnail((1600, 1600))
    if photo.height > 4 * photo.width:  # not a photo of a car, and enlarging a thin strip would exhaust memory
        return None
    if photo.width < 800:  # small crops: enlarge so that characters have enough pixels
        photo = photo.resize((800, round(photo.height * 800 / photo.width)), Image.Resampling.BICUBIC)
    gray = np.asarray(photo, np.float32)

    best = None
    for window in (25, 61, 141):
        dark = gray < ndimage.uniform_filter(gray, window) - 12
        for glyphs, boxes in _rows_of_blobs(dark):
            probabilities = forward(network(), glyphs.reshape(len(glyphs), -1))[-1]
            for pattern in FORMATS:
                allowed = np.stack([_ALLOWED[kind] for kind in pattern])
                for i in range(len(glyphs) - len(pattern) + 1):
                    if not _printed(boxes[i:i + len(pattern)]):
                        continue
                    p = np.where(allowed, probabilities[i:i + len(pattern)], 0)
                    score = float(np.log(p.max(axis=1) + 1e-6).mean())
                    if best is None or score > best[0]:
                        best = score, p, glyphs[i:i + len(pattern)]
    if best is None or best[0] < np.log(SURE):
        return None
    score, p, glyphs = best
    return {
        "plate": "".join(CLASSES[k] for k in p.argmax(axis=1)),
        "confidence": round(float(np.exp(score)), 3),
        "characters": [
            {"char": CLASSES[row.argmax()], "p": round(float(row.max()), 3), "image": _data_uri(glyph)}
            for row, glyph in zip(p, glyphs)
        ],
    }


def _data_uri(glyph):
    out = io.BytesIO()
    Image.fromarray((255 - glyph * 255).astype(np.uint8)).save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()
