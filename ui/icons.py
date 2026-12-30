"""Small scalable vector controls for the Tk canvas."""
import math
from functools import lru_cache

from PIL import Image, ImageDraw

from .orb import INK


@lru_cache(maxsize=80)
def glyph(name, color, size):
    d = size * 4 / 24
    im = Image.new("RGBA", (size * 4, size * 4))
    g = ImageDraw.Draw(im)
    w = round(1.85 * d)

    def xy(*args):
        return tuple(round(x * d) for x in args)

    def line(*args):
        g.line(xy(*args), fill=color, width=w, joint="curve")
        for x, y in (args[:2], args[-2:]):
            g.ellipse(xy(x-.82, y-.82, x+.82, y+.82), fill=color)

    def arc(box, a=0, b=360):
        g.arc(xy(*box), a, b, color, w)

    if name == "logo":
        for i, h in enumerate([9, 17, 12, 18, 8]):
            x = 2.5 + 4.75*i
            g.rounded_rectangle(xy(x-1.52, 12-h/2, x+1.52, 12+h/2), 1.5*d,
                                ["#79efff", "#63c8ff", "#6493ff", "#997aff", "#c998ff"][i])
    elif name in ("mic", "mic_off"):
        if name == "mic":
            g.rounded_rectangle(xy(8.6, 2, 15.4, 14), 3.4*d, outline=color, width=w)
            arc((4.5, 3, 19.5, 18), 0, 180)
        else:
            line(3, 3, 21, 21)
            arc((8.5, 2, 15.5, 9), 200, 360)
            line(15, 5, 15, 10)
            arc((4, 3, 20, 18), 58, 180)
            arc((4, 3, 20, 18), 0, 26)
        line(12, 18, 12, 22)
    elif name in ("sound", "mute"):
        line(3, 9, 7, 9, 12, 5, 12, 19, 7, 15, 3, 15, 3, 9)
        if name == "sound":
            arc((7, 6, 18, 18), -48, 48)
            arc((5, 2, 22, 22), -44, 44)
        else:
            line(16, 10, 21, 15)
            line(16, 15, 21, 10)
    elif name in ("pin", "pinned"):
        points = (13, 3, 21, 11, 18.5, 11, 14, 15.5, 14, 20, 4, 10, 8.5, 10, 13, 5.5, 13, 3)
        if name == "pinned":
            g.polygon(xy(*points), fill=color)
        line(*points)
        line(9, 15, 3, 21)
    elif name in ("compact", "expand"):
        line(3, 10, 3, 5, 21, 5, 21, 19, 3, 19, 3, 10)
        g.rounded_rectangle(xy(10, 10, 18.5, 16.5), d, fill=color)
        if name == "expand":
            line(6, 14, 6, 8, 12, 8)
    elif name == "sun":
        arc((7, 7, 17, 17))
        for i in range(8):
            x, y = math.cos(i*math.pi/4), math.sin(i*math.pi/4)
            line(12+8*x, 12+8*y, 12+10*x, 12+10*y)
    elif name == "note":
        line(4, 5, 4, 20, 14, 20, 20, 14, 20, 4, 4, 4, 4, 5)
        line(14, 20, 14, 14, 20, 14)
        line(8, 9, 15, 9)
    elif name == "timer":
        arc((3, 5, 21, 23))
        line(10, 2, 14, 2)
        line(18.5, 7.5, 20.5, 5.5)
        line(12, 14, 15, 11)
    elif name == "history":
        arc((2, 2, 22, 22), 180, 502)
        line(3, 5, 3, 11, 8, 11)
        line(12, 7, 12, 12, 15.5, 14)
    elif name == "arrow":
        line(12, 20, 12, 4)
        line(5, 11, 12, 4, 19, 11)
    elif name == "back":
        line(19, 12, 4, 12, 11, 5)
        line(4, 12, 11, 19)
    elif name == "plus":
        line(5, 12, 19, 12)
        line(12, 5, 12, 19)
    elif name == "cancel":
        line(6, 6, 18, 18)
        line(6, 18, 18, 6)
    elif name == "check":
        line(4, 13, 10, 18, 20, 6)
    elif name == "chat":
        line(3, 6, 3, 20, 8, 17, 20, 17, 20, 4, 3, 4, 3, 6)
    elif name == "copy":
        g.rounded_rectangle(xy(8, 8, 21, 21), 2*d, outline=color, width=w)
        line(15, 5, 15, 3, 3, 3, 3, 15, 5, 15)
    else:
        raise ValueError(name)
    return im.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=48)
def panel(width, height, radius, bg, edge, outside=INK):
    img = Image.new("RGB", (width*3, height*3), outside)
    g = ImageDraw.Draw(img)
    g.rounded_rectangle((1, 1, width*3-2, height*3-2), radius*3, bg, edge, 3)
    return img.resize((width, height), Image.Resampling.LANCZOS)
