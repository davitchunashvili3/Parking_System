"""Train the licence-plate character network and write parking/ai/plate_net.npz plus the sample plates.

    uv run python -m scripts.train_plate_net

Training characters are drawn with Windows fonts, then rotated, blurred and thresholded like a photo.
The test fonts are never used for training, so the reported accuracy is for unseen lettering.
"""

import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy import ndimage

from parking.ai.neural import CLASSES, WEIGHTS, forward, normalise

FONTS = Path("C:/Windows/Fonts")
TRAIN = """arialbd.ttf ARIALNB.TTF arial.ttf bahnschrift.ttf calibrib.ttf consolab.ttf FRADM.TTF FRADMCN.TTF framd.ttf
    FRAMDCN.TTF GOTHICB.TTF LSANSD.TTF segoeuib.ttf seguisb.ttf tahomabd.ttf TCB_____.TTF TCCB____.TTF trebucbd.ttf
    corbelb.ttf Candarab.ttf CascadiaMono.ttf ebrimabd.ttf OCRAEXT.TTF GILB____.TTF malgunbd.ttf""".split()
TEST = "verdanab.ttf ERASDEMI.TTF micross.ttf DUBAI-BOLD.TTF".split()
SAMPLES = Path(__file__).parent.parent / "parking/static/samples"


def draw_character(char, font, rng):
    """One character as the photo pipeline would see it, or None if nothing is left after thresholding."""
    image = Image.new("L", (120, 120), 235)
    ImageDraw.Draw(image).text((60, 60), char, fill=int(rng.integers(10, 60)), font=font, anchor="mm")
    squeeze, shear, angle = rng.uniform(0.7, 1.1), rng.uniform(-0.18, 0.18), rng.uniform(-9, 9)
    image = image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=235)
    image = image.transform(
        image.size, Image.Transform.AFFINE,
        (1 / squeeze, shear, 60 - 60 / squeeze - 60 * shear, 0, 1, 0), Image.Resampling.BICUBIC, fillcolor=235,
    )
    size = int(rng.integers(26, 120))  # the character may be small in the photo
    image = image.resize((size, size), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(rng.uniform(0, size / 55)))
    pixels = np.asarray(image, np.float32) + rng.normal(0, rng.uniform(0, 12), (size, size))
    dark = pixels < rng.uniform(110, 190)
    labels, count = ndimage.label(dark)
    if count == 0:
        return None
    biggest = 1 + int(np.argmax(ndimage.sum_labels(dark, labels, range(1, count + 1))))
    blob = labels[ndimage.find_objects(labels)[biggest - 1]] == biggest
    return normalise(blob) if blob.shape[0] >= 6 else None


def _draw_class(job):
    label, names, amount = job
    rng = np.random.default_rng([label, len(names)])
    fonts = [ImageFont.truetype(str(FONTS / name), size) for name in names for size in (64, 78)]
    glyphs = [draw_character(CLASSES[label], fonts[i % len(fonts)], rng) for i in range(amount)]
    return [g.ravel() for g in glyphs if g is not None]


def dataset(pool, names, per_character):
    classes = list(pool.map(_draw_class, [(label, names, per_character) for label in range(len(CLASSES))]))
    return np.concatenate(classes), np.repeat(np.arange(len(CLASSES)), [len(c) for c in classes])


def train(x, y, rng, hidden=(192, 96), epochs=18, batch=128, rate=1e-3, decay=1e-4):
    """Backpropagation with the Adam optimiser, written out in NumPy."""
    sizes = [x.shape[1], *hidden, len(CLASSES)]
    net = {}
    for i, (n_in, n_out) in enumerate(zip(sizes, sizes[1:])):
        net[f"w{i}"] = rng.normal(0, np.sqrt(2 / n_in), (n_in, n_out)).astype(np.float32)
        net[f"b{i}"] = np.zeros(n_out, np.float32)
    mean = {k: np.zeros_like(v) for k, v in net.items()}
    square = {k: np.zeros_like(v) for k, v in net.items()}
    step = 0
    for epoch in range(epochs):
        order, loss = rng.permutation(len(x)), 0.0
        for at in range(0, len(x), batch):
            rows = order[at:at + batch]
            layers = forward(net, x[rows])
            p, target = layers[-1], y[rows]
            loss -= np.log(p[np.arange(len(rows)), target] + 1e-9).sum()
            error = p.copy()                      # gradient of cross-entropy at the softmax input
            error[np.arange(len(rows)), target] -= 1
            error /= len(rows)
            step += 1
            speed = rate * (1 - epoch / epochs)   # smaller steps towards the end
            for i in reversed(range(len(sizes) - 1)):
                gradients = {f"w{i}": layers[i].T @ error + decay * net[f"w{i}"], f"b{i}": error.sum(axis=0)}
                error = (error @ net[f"w{i}"].T) * (layers[i] > 0)
                for k, g in gradients.items():
                    mean[k] = 0.9 * mean[k] + 0.1 * g
                    square[k] = 0.999 * square[k] + 0.001 * g * g
                    net[k] -= (speed * mean[k] / (1 - 0.9**step)
                               / (np.sqrt(square[k] / (1 - 0.999**step)) + 1e-8)).astype(np.float32)
        print(f"epoch {epoch + 1:2}  loss {loss / len(x):.4f}", flush=True)
    return net


def draw_sample(plate, path, rng):
    """A drawn car rear with a plate, clearly artificial, for demos without a camera."""
    car = Image.new("RGB", (1000, 640), (96, 104, 112))
    d = ImageDraw.Draw(car)
    d.rounded_rectangle((90, 60, 910, 600), 70, fill=tuple(int(v) for v in rng.integers(40, 170, 3)))
    d.rounded_rectangle((190, 100, 810, 290), 40, fill=(34, 42, 50))
    for x in (120, 780):
        d.rounded_rectangle((x, 330, x + 100, 390), 14, fill=(196, 44, 40))
    d.rounded_rectangle((270, 410, 730, 510), 10, fill=(245, 246, 246), outline=(30, 30, 30), width=4)
    d.rectangle((276, 416, 312, 504), fill=(22, 72, 160))
    d.text((294, 484), "GE", fill="white", font=ImageFont.truetype(str(FONTS / "arialbd.ttf"), 18), anchor="mm")
    text = f"{plate[:2]}-{plate[2:5]}-{plate[5:]}"
    d.text((522, 461), text, fill=(18, 18, 18), font=ImageFont.truetype(str(FONTS / "ARIALNB.TTF"), 84), anchor="mm")
    car = car.rotate(rng.uniform(-4, 4), Image.Resampling.BICUBIC, fillcolor=(96, 104, 112))
    noisy = np.asarray(car.filter(ImageFilter.GaussianBlur(1.2)), np.float32) + rng.normal(0, 6, (640, 1000, 3))
    Image.fromarray(noisy.clip(0, 255).astype(np.uint8)).save(path, quality=85)


def main():
    rng = np.random.default_rng(0)
    with ProcessPoolExecutor(max(1, os.process_cpu_count() // 2)) as pool:
        x, y = dataset(pool, TRAIN, 700)
        x_test, y_test = dataset(pool, TEST, 80)
    net = train(x, y, rng)
    p = forward(net, x_test)[-1]
    accuracy = (p.argmax(axis=1) == y_test).mean()
    # On a plate, position tells letters from digits, so also measure within each kind.
    digit = np.arange(len(CLASSES)) < 10
    p[digit[y_test][:, None] != digit[None, :]] = 0
    by_kind = (p.argmax(axis=1) == y_test).mean()
    print(f"{len(x)} training characters, {len(x_test)} test characters in unseen fonts")
    print(f"accuracy {accuracy:.3f}, knowing letter or digit {by_kind:.3f}")
    np.savez_compressed(WEIGHTS, **net)
    WEIGHTS.with_suffix(".json").write_text(json.dumps(
        {"accuracy": round(float(by_kind), 3), "trained_on": len(x), "layers": [x.shape[1], 192, 96, len(CLASSES)]}))

    SAMPLES.mkdir(parents=True, exist_ok=True)
    for plate in ("VI777PP", "GO101OD", "BL000CK", "KA482TV"):
        draw_sample(plate, SAMPLES / f"{plate}.jpg", rng)


if __name__ == "__main__":
    main()
