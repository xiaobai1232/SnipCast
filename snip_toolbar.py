"""Floating annotation controls, rendered at high resolution for smooth edges."""

from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BLUE = "#2869ed"
TOOLS = {
    "move": "移动或调整选区", "rect": "矩形", "oval": "椭圆", "arrow": "箭头",
    "pen": "画笔", "highlight": "荧光笔", "mosaic": "马赛克 · 拖动涂抹", "text": "文字 · 点击输入",
}
ACTIONS = {"scroll": "滚动截图 · 向下滚动拼长图", "undo": "撤销  Ctrl+Z", "pin": "贴图  F3", "save": "保存  Ctrl+S",
           "close": "取消  Esc", "copy": "复制  Ctrl+C"}
COLORS = {"#ef4054": "红色", "#ffb31a": "黄色", "#16bb83": "绿色",
          "#3386ff": "蓝色", "#252c39": "黑色", "#ffffff": "白色"}
LABELS = TOOLS | ACTIONS | COLORS
SCALE = 4


def layout():
    x = 12
    items = {}
    for group, width in ((TOOLS, 32), (COLORS, 21), (ACTIONS, 32)):
        if items:
            x += 14
        for key in group:
            w = 66 if key == "copy" else width
            items[key] = (x, x + w)
            x += w
    return items, x + 12


ITEMS, WIDTH = layout()
HEIGHT = 56


@lru_cache(maxsize=1)
def _panel():
    s = SCALE
    image = Image.new("RGBA", (WIDTH*s, HEIGHT*s))
    panel = (6*s, 6*s, (WIDTH-6)*s, 48*s)
    ImageDraw.Draw(image).rounded_rectangle((6*s, 8*s, (WIDTH-6)*s, 50*s), 12*s, "#101b304a")
    image = image.filter(ImageFilter.GaussianBlur(3*s))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle(panel, 12*s, "white", "#dbe1eb", s)
    return image


def render(tool, color, hover):
    s = SCALE
    image = _panel().copy()
    d = ImageDraw.Draw(image)
    for key, (left, right) in ITEMS.items():
        x, y = (left + right)*s//2, 27*s
        if key in ("scroll", next(iter(COLORS))):
            d.line(((left-7)*s, 17*s, (left-7)*s, 37*s), "#dbe1eb", s)
        if key in COLORS:
            if key == color or key == hover:
                d.ellipse((x-9*s, y-9*s, x+9*s, y+9*s), outline=BLUE if key == color else "#b9c6dc", width=6)
            d.ellipse((x-6*s, y-6*s, x+6*s, y+6*s), key, "#c6cfdd" if key == "#ffffff" else None, s)
            continue
        ink = BLUE if key == tool else "#344056"
        bg = "#e7efff" if key == tool else "#eff2f7" if key == hover else None
        if key == "copy":
            bg, ink = ("#1855cc" if key == hover else BLUE), "white"
        if bg:
            d.rounded_rectangle(((left+1)*s, 12*s, (right-1)*s, 42*s), 8*s, bg)

        def line(*points):
            d.line([(x+a*s, y+b*s) for a, b in points], ink, 7, joint="curve")

        box = (x-7*s, y-7*s, x+7*s, y+7*s)
        if key == "move":
            line((-6,-8), (7,1), (1,2), (-2,8), (-6,-8))
        elif key == "rect":
            d.rounded_rectangle(box, 2*s, outline=ink, width=7)
        elif key == "oval":
            d.ellipse(box, outline=ink, width=7)
        elif key == "arrow":
            line((-7,7), (6,-6))
            line((-3,-6), (6,-6), (6,3))
        elif key == "pen":
            line((-7,7), (-6,2), (4,-8), (8,-4), (-2,6), (-7,7))
            line((1,-5), (5,-1))
        elif key == "highlight":
            line((-6,2), (3,-7), (8,-2), (-1,7), (-6,2))
            line((-4,4), (-7,7), (-2,7))
        elif key == "mosaic":
            for i in range(3):
                for j in range(3):
                    a, b = x+(i*5-7)*s, y+(j*5-7)*s
                    d.rectangle((a,b,a+4*s,b+4*s), ink if (i+j)%2 == 0 else "#a0b1ca")
        elif key == "text":
            line((-7,-4), (-7,-7), (7,-7), (7,-4))
            line((0,-7), (0,7))
            line((-4,7), (4,7))
        elif key == "scroll":
            line((-7,-4),(-7,-8),(7,-8),(7,-4))
            line((-7,4),(-7,8),(7,8),(7,4))
            line((0,-5),(0,4))
            line((-4,0),(0,4),(4,0))
        elif key == "undo":
            line((-2,-8), (-7,-3), (-2,2))
            line((-7,-3), (2,-3))
            d.arc((x-3*s,y-4*s,x+8*s,y+7*s), -90, 90, ink, 7)
            line((2,6), (-3,6))
        elif key == "pin":
            line((1,-8), (8,-1), (5,-1), (1,3), (1,7), (-7,-1), (-3,-1), (1,-5), (1,-8))
            line((-3,3), (-8,8))
        elif key == "save":
            line((0,-8), (0,3))
            line((-5,-2), (0,3), (5,-2))
            line((-7,3), (-7,7), (7,7), (7,3))
        elif key == "close":
            line((-6,-6), (6,6))
            line((6,-6), (-6,6))
        elif key == "copy":
            line((-23,0), (-19,4), (-11,-4))
            d.text((x+8*s, y), "复制", ink, ImageFont.truetype("msyhbd.ttc", 13*s), anchor="mm")
    return image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
