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


def compose_frame(orb, background, phase, energy, hue, zoom):
    from PIL import ImageChops
    image = ImageChops.add(background, orb.render(phase, energy, hue))
    if zoom:
        image = image.resize((zoom, zoom), Image.Resampling.BILINEAR)
    return image


class Orb:
    """A rotating bundle of fine curves. Separate light layers keep crossings bright."""

    def __init__(self, size):
        self.size = size
        self.factor = 3 if size < 145 else 2
        self.n = size * self.factor
        self.steps = min(96, max(32, size // 2))
        self.u = np.linspace(0, 2*np.pi, min(300, size + 100), dtype="f")[None, :]
        self.v = np.linspace(0, 1, self.steps, dtype="f")[:, None]
        self.shade = self._shade()

    def _shade(self):
        y, x = np.indices((self.size, self.size), dtype="f") / (self.size/2) - 1
        r = np.hypot(x, y)
        # The glass rim and reflections are stationary. Cache the RGB surface once.
        rim = np.exp(-((r-.92)*self.size*.23)**2)
        inside = np.clip((.93-r)*self.size*.5, 0, 1)
        sky = np.exp(-((x+.49)**2 + (y+.65)**2)*7)
        floor = np.exp(-((x-.28)**2 + (y-.73)**2)*5)
        base = (.16 + sky*.68 + floor*.85 + .18*r)*inside
        return (base[...,None]*[40,77,169] + rim[...,None]*[66,110,175]).astype("f")

    def render(self, t, energy=0, hue=0):
        u, v = self.u, self.v
        side = self.n
        layers = []
        for i in range(3):
            # A twisted sheet, viewed from different angles, narrows to a bright rim.
            a = u + i*2.08 + t*.19
            p = (v-.5) * 2
            bend = np.sin(2*u + t*.83 + i*1.3 + p*.9)
            tilt = .62 + .15*np.sin(t*.71 + i*2.2) + p*.31
            r = (.875 + (.08 + energy*.06)*bend + .034*np.sin(3*u - t*.69 + p*2.4))
            x = np.cos(a) * r
            y = (np.sin(a) * tilt + .20 * np.cos(a*2 + p*1.6 + t*.6)) * r + .13*p
            scale = np.maximum(1., np.hypot(x, y) * 1.12) ** .87
            x, y = x / scale, y / scale
            rot = (i*2.03 - .42 + .21*np.sin(t*.72+i*2.2))
            c, s = np.cos(rot), np.sin(rot)
            points = np.stack((x*c - y*s, x*s + y*c), axis=-1)
            points = np.int32((points * (.435 + energy*.032) + .5) * side)
            sheet = Image.new("L", (side, side))
            draw = ImageDraw.Draw(sheet)
            for k, line in enumerate(points):
                f = k / (self.steps-1)
                lum = 12 + 131 * f**4 + 49 * (1-f)**8
                draw.line(line.ravel().tolist(), int(lum), 1)
            layers.append(np.asarray(sheet.resize((self.size, self.size), Image.Resampling.LANCZOS)))
        values = np.stack(layers, axis=-1).astype("f")
        colors = np.array([[.03, 1.15, 1.52], [.77, .34, 1.8], [.08, .57, 1.8]], dtype="f")
        if hue:
            colors = colors*(1-hue) + np.array([[1, .3, 1.65], [.33, .35, 1.7], [.7, .75, 1.68]], dtype="f")*hue
        light = values @ colors
        base = Image.fromarray(np.uint8(np.clip(light, 0, 255)))
        bloom = np.asarray(base.filter(ImageFilter.GaussianBlur(self.size*.029)))
        light = light * (.48 + .42 * energy) + bloom * .44 + self.shade
        light[..., 0] += np.maximum(0, light[..., 1] - 120)*.86
        return Image.fromarray(np.uint8(np.clip(light, 0, 255)))
