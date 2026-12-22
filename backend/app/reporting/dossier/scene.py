"""A drawing kept as boxes and lines, written either as a PNG picture or as an editable draw.io page."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.resources import files
from xml.sax.saxutils import quoteattr

from PIL import Image, ImageDraw, ImageFont

INK, SOFT = "#1F2933", "#4A5561"
MAX_PIXELS = 24_000_000


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float
    title: str = ""
    lines: list[str] = field(default_factory=list)
    fill: str = "#FFFFFF"
    stroke: str = "#4A5561"
    title_color: str = INK
    corner_title: bool = False  # zone frames carry their title in the top left corner
    dashed: bool = False
    weight: float = 1.6
    size: int = 15

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass
class Line:
    points: list[tuple[float, float]]
    color: str = SOFT
    dashed: bool = False
    arrow: bool = True
    weight: float = 1.8
    label: str = ""
    label_at: tuple[float, float] | None = None


@dataclass
class Text:
    x: float
    y: float
    text: str
    size: int = 15
    bold: bool = False
    color: str = INK


@dataclass
class Scene:
    name: str
    boxes: list[Box] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    texts: list[Text] = field(default_factory=list)

    def box(self, *args, **kwargs) -> Box:
        self.boxes.append(Box(*args, **kwargs))
        return self.boxes[-1]

    def line(self, *points: tuple[float, float], **kwargs) -> Line:
        self.lines.append(Line(list(points), **kwargs))
        return self.lines[-1]

    def text(self, *args, **kwargs) -> None:
        self.texts.append(Text(*args, **kwargs))

    @property
    def size(self) -> tuple[float, float]:
        rights = [b.right for b in self.boxes] + [x for li in self.lines for x, _ in li.points] + [t.x + width(t.text, t.size, t.bold) for t in self.texts]
        bottoms = [b.bottom for b in self.boxes] + [y for li in self.lines for _, y in li.points] + [t.y + t.size * 1.4 for t in self.texts]
        return max(rights, default=0) + 50, max(bottoms, default=0) + 40


@lru_cache(maxsize=64)
def _font(size: int, bold: bool) -> ImageFont.FreeTypeFont:
    name = "BeVietnamPro-SemiBold.ttf" if bold else "BeVietnamPro-Regular.ttf"
    return ImageFont.truetype(io.BytesIO(files("app").joinpath("assets", name).read_bytes()), size)


def width(text: str, size: int, bold: bool = False) -> float:
    return _font(size, bold).getlength(text)


def wrap(text: str, size: int, limit: float, bold: bool = False, rows: int = 2) -> list[str]:
    """Break text into at most `rows` lines and end a cut text with an ellipsis."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if width(trial, size, bold) <= limit or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    cut = len(lines) > rows
    lines = lines[:rows]
    if cut:
        lines[-1] += "…"
    for i, line in enumerate(lines):
        while width(line, size, bold) > limit and len(line) > 2:
            line = line[:-2].rstrip("… ") + "…"
        lines[i] = line
    return lines


def _content(box: Box) -> list[tuple[str, int, bool]]:
    small = box.size - 2
    room = max(1, int((box.h - 14) / (small * 1.45)) - sum(1 for _ in box.lines))
    rows = [(t, box.size, True) for t in wrap(box.title, box.size, box.w - 20, True, max(1, min(3, room)))] if box.title else []
    return rows + [(wrap(line, small, box.w - 18, rows=1)[0], small, False) for line in box.lines if line]


def png(scene: Scene, scale: float = 1.6) -> tuple[bytes, float, float]:
    """Return the picture with its size in drawing units."""
    w, h = scene.size
    scale = min(scale, math.sqrt(MAX_PIXELS / (w * h)))
    image = Image.new("RGB", (round(w * scale), round(h * scale)), "white")
    draw = ImageDraw.Draw(image)

    def at(*values: float) -> list[float]:
        return [v * scale for v in values]

    def write(x: float, y: float, text: str, size: int, bold: bool, color: str, anchor: str) -> None:
        draw.text(at(x, y), text, font=_font(max(6, round(size * scale)), bold), fill=color, anchor=anchor)

    def stroke(points: list[tuple[float, float]], line: Line | Box, color: str) -> None:
        pen = max(1, round(line.weight * scale))
        for (x1, y1), (x2, y2) in zip(points, points[1:], strict=False):
            length = math.hypot(x2 - x1, y2 - y1)
            if not line.dashed or not length:
                draw.line(at(x1, y1, x2, y2), fill=color, width=pen)
                continue
            ux, uy, done = (x2 - x1) / length, (y2 - y1) / length, 0.0
            while done < length:
                end = min(done + 8, length)
                draw.line(at(x1 + ux * done, y1 + uy * done, x1 + ux * end, y1 + uy * end), fill=color, width=pen)
                done += 13

    for box in scene.boxes:
        if box.dashed:
            corners = [(box.x, box.y), (box.right, box.y), (box.right, box.bottom), (box.x, box.bottom), (box.x, box.y)]
            draw.rectangle(at(box.x, box.y, box.right, box.bottom), fill=box.fill)
            stroke(corners, box, box.stroke)
        else:
            draw.rounded_rectangle(at(box.x, box.y, box.right, box.bottom), radius=7 * scale, fill=box.fill, outline=box.stroke, width=max(1, round(box.weight * scale)))
        if box.corner_title:
            write(box.x + 16, box.y + 13, box.title, box.size, True, box.title_color, "la")
            continue
        rows = _content(box)
        y = box.cy - sum(size * 1.45 for _, size, _ in rows) / 2
        for text, size, bold in rows:
            write(box.cx, y + size * 0.72, text, size, bold, box.title_color if bold else SOFT, "mm")
            y += size * 1.45
    for line in scene.lines:
        stroke(line.points, line, line.color)
        if line.arrow and len(line.points) > 1:
            (x1, y1), (x2, y2) = line.points[-2:]
            angle = math.atan2(y2 - y1, x2 - x1)
            tips = [(x2 - 11 * math.cos(angle + s * 0.42), y2 - 11 * math.sin(angle + s * 0.42)) for s in (-1, 1)]
            draw.polygon([v for p in ((x2, y2), *tips) for v in at(*p)], fill=line.color)
    for line in scene.lines:
        if line.label and line.label_at:
            x, y = line.label_at
            half = width(line.label, 13) / 2 + 5
            draw.rectangle(at(x - half, y - 10, x + half, y + 10), fill="white")
            write(x, y, line.label, 13, False, line.color, "mm")
    for text in scene.texts:
        write(text.x, text.y, text.text, text.size, text.bold, text.color, "la")
    out = io.BytesIO()
    image.quantize(128).save(out, "PNG")
    return out.getvalue(), w, h


def drawio(scenes: list[Scene]) -> str:
    """Every shape stays editable in diagrams.net and draw.io."""
    pages = []
    for number, scene in enumerate(scenes):
        w, h = scene.size
        cells, count = [], 1

        def cell(value: str, style: str, geometry: str, kind: str, cells: list[str] = cells) -> None:
            nonlocal count
            count += 1
            cells.append(f'<mxCell id="{count}" value={quoteattr(value)} style={quoteattr(style)} {kind}="1" parent="1">{geometry}</mxCell>')

        for b in scene.boxes:
            value = f"<b>{_html(b.title)}</b>" + "".join(f'<br><span style="font-size:{b.size - 2}px;color:{SOFT}">{_html(t)}</span>' for t in b.lines if t)
            place = "align=left;verticalAlign=top;spacingLeft=12;spacingTop=6;" if b.corner_title else ""
            style = f"rounded={0 if b.dashed else 1};arcSize=4;whiteSpace=wrap;html=1;fillColor={b.fill};strokeColor={b.stroke};strokeWidth={b.weight};fontColor={b.title_color};fontSize={b.size};{'dashed=1;' if b.dashed else ''}{place}"
            cell(value, style, _geometry(b.x, b.y, b.w, b.h), "vertex")
        for li in scene.lines:
            (x1, y1), *middle, (x2, y2) = li.points
            style = f"rounded=0;html=1;strokeColor={li.color};strokeWidth={li.weight};endArrow={'block' if li.arrow else 'none'};{'dashed=1;' if li.dashed else ''}"
            bends = "".join(f'<mxPoint x="{x:g}" y="{y:g}"/>' for x, y in middle)
            cell("", style, f'<mxGeometry relative="1" as="geometry"><mxPoint x="{x1:g}" y="{y1:g}" as="sourcePoint"/><mxPoint x="{x2:g}" y="{y2:g}" as="targetPoint"/><Array as="points">{bends}</Array></mxGeometry>', "edge")
            if li.label and li.label_at:
                half = width(li.label, 13) / 2 + 6
                cell(_html(li.label), f"text;html=1;align=center;verticalAlign=middle;fillColor=#FFFFFF;fontColor={li.color};fontSize=13;", _geometry(li.label_at[0] - half, li.label_at[1] - 11, half * 2, 22), "vertex")
        for t in scene.texts:
            weight = "fontStyle=1;" if t.bold else ""
            cell(_html(t.text), f"text;html=1;align=left;verticalAlign=top;fontColor={t.color};fontSize={t.size};{weight}", _geometry(t.x, t.y, width(t.text, t.size, t.bold) + 20, t.size * 1.6), "vertex")
        pages.append(
            f'<diagram id="p{number}" name={quoteattr(scene.name)}><mxGraphModel grid="1" page="1" pageWidth="{w:.0f}" pageHeight="{h:.0f}"><root><mxCell id="0"/><mxCell id="1" parent="0"/>{"".join(cells)}</root></mxGraphModel></diagram>'
        )
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<mxfile host="app.diagrams.net">{"".join(pages)}</mxfile>\n'


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _geometry(x: float, y: float, w: float, h: float) -> str:
    return f'<mxGeometry x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" as="geometry"/>'
