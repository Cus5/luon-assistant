"""Microphone visualizer. All geometry is generated locally at runtime."""
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

INK = "#0b0e18"


@lru_cache(maxsize=6)
def backdrop(width, height, radius):
    """Static light falloff and dust are shared by all frames of a given size."""
    y, x = np.indices((height, width), dtype="f")
    x = (x - width / 2) / radius
    y = (y - height / 2) / radius
    r = x*x + y*y
    glow = np.exp(-r * .76) * np.clip(2.9 - r * .92, 0, 1)
    sky = np.zeros((*r.shape, 3), dtype="f") + [11, 14, 24]
    sky += glow[..., None] * [9, 25, 65]
    sky += (glow * np.maximum(0, x-y))[:, :, None] * [18, -5, 15]
    sky += (glow * np.maximum(0, -x+y))[:, :, None] * [0, 21, 9]
    dust = np.random.default_rng(15)
    ys, xs = np.where((dust.random(r.shape) < .0016) & (r > .93))
    sky[ys, xs] += (dust.random(len(xs)) * glow[ys, xs] * 315)[:, None]
    return Image.fromarray(np.uint8(np.clip(sky, 0, 255)))


COLORS = np.array([[.03, 1.15, 1.52], [.77, .34, 1.8], [.08, .57, 1.8]], dtype="f")
WARM = np.array([[1, .3, 1.65], [.33, .35, 1.7], [.7, .75, 1.68]], dtype="f")


class Orb:
    """A rotating bundle of fine curves. Separate light layers keep crossings bright."""

    def __init__(self, size):
        self.size = size
        self.factor = 3 if size < 145 else 2
        self.n = size * self.factor
        self.steps = min(96, max(32, size // 2))
        self.u = np.linspace(0, 2*np.pi, min(300, size + 100), dtype="f")[None, :]
        self.v = np.linspace(0, 1, self.steps, dtype="f")[:, None]
        self.p = (self.v - .5) * 2
        self.shade = self._shade()
        # Everything that does not change between frames is worked out once: this runs many times a second.
        self.glow = (self.shade[..., None] * np.array([5, 14, 88], dtype="f")).astype("f")
        f = np.arange(self.steps) / (self.steps - 1)
        self.lum = (12 + 131 * f**4 + 49 * (1 - f)**8).astype(int).tolist()
        self.soft = size >= 200   # a large orb's bloom is blurred at half size; the eye cannot tell, the clock can

    def _shade(self):
        y, x = np.indices((self.size, self.size), dtype="f") / (self.size/2) - 1
        r = np.hypot(x, y)
        light = np.exp(-((r-.66)**2)*12)
        return ((light * .27 + .12) * np.clip(4.4 - 5 * r, 0, 1)).astype("f")

    def render(self, t, energy=0, hue=0):
        u, p, side, size = self.u, self.p, self.n, self.size
        sheets = []
        for i in range(3):
            # A twisted sheet, viewed from different angles, narrows to a bright rim.
            a = u + (i*2.08 + t*.19)
            bend = np.sin(2*u + (t*.83 + i*1.3) + p*.9)
            tilt = (.62 + .15*np.sin(t*.71 + i*2.2)) + p*.31
            r = (.875 + (.08 + energy*.06)*bend + .034*np.sin(3*u - t*.69 + p*2.4))
            x = np.cos(a) * r
            y = (np.sin(a) * tilt + .20 * np.cos(a*2 + p*1.6 + t*.6)) * r + .13*p
            scale = np.maximum(1., np.hypot(x, y) * 1.12) ** .87
            x, y = x / scale, y / scale
            rot = (i*2.03 - .42 + .21*np.sin(t*.72+i*2.2))
            c, s = np.cos(rot), np.sin(rot)
            points = np.stack((x*c - y*s, x*s + y*c), axis=-1)
            rows = np.int32((points * (.435 + energy*.032) + .5) * side).reshape(self.steps, -1).tolist()
            sheet = Image.new("L", (side, side))
            line = ImageDraw.Draw(sheet).line
            for row, lum in zip(rows, self.lum):
                line(row, lum, 1)
            sheets.append(sheet)
        values = np.asarray(Image.merge("RGB", sheets).resize((size, size), Image.Resampling.LANCZOS), dtype="f")
        light = values @ (COLORS*(1-hue) + WARM*hue if hue else COLORS)
        base = Image.fromarray(np.clip(light, 0, 255).astype(np.uint8))
        if self.soft:
            bloom = base.reduce(2).filter(ImageFilter.GaussianBlur(size*.0145)).resize((size, size), Image.Resampling.BILINEAR)
        else:
            bloom = base.filter(ImageFilter.GaussianBlur(size*.029))
        light *= np.float32(1.08)
        light += np.asarray(bloom, dtype="f") * np.float32(.78)
        light += self.glow
        light[..., 0] += np.maximum(0, light[..., 1] - 120) * np.float32(.86)
        return Image.fromarray(np.clip(light, 0, 255, out=light).astype(np.uint8))
