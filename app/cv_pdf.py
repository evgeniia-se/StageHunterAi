"""Standalone Ubuntu PDF renderer. Run with system Python, receiving UTF-8 on stdin."""
import io
import re
import sys

import cairo


def render(text, photo=b""):
    stream = io.BytesIO()
    surface = cairo.PDFSurface(stream, 595, 842)
    ctx = cairo.Context(surface)
    navy, teal, ink = (0.08, .17, .27), (.02, .38, .39), (.14, .19, .25)
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        links = re.findall(r'\[([^\]]+)\]\((https://[\w./_-]+)\)', line)
        for label, url in links:
            line = line.replace(f"[{label}]({url})", label)
        line = line.replace("**", "")
        level = 0 if not rows else 1 if line.startswith("## ") or (line.isupper() and len(line)<55) else 2 if line.startswith("### ") else 3
        line = re.sub(r'^#{1,3} ', '', line)
        if line.startswith("- "):
            line = "• " + line[2:]
        rows.append((line, level, links))

    def measure(size):
        blocks = []
        cursor = 36
        for line, level, links in rows:
            width = 410 if photo and cursor < 142 else 510
            points = [21, 11, 10.5, size][level]
            if links and level == 3:
                points = 9.5
            ctx.select_font_face("DejaVu Sans", 0, int(level < 3))
            ctx.set_font_size(points)
            lines = []
            current = ""
            for word in line.split():
                trial = (current + " " + word).strip()
                if current and ctx.text_extents(trial).x_advance > width:
                    lines.append(current)
                    current = ""
                while ctx.text_extents(word).x_advance > width:
                    cut = min(len(word), 95)
                    while cut > 1 and ctx.text_extents(word[:cut]).x_advance > width:
                        cut -= 1
                    lines.append(word[:cut])
                    word = word[cut:]
                current = (current + " " + word).strip()
            lines.append(current)
            blocks.append((lines, [0, 12, 7, 4][level], level, points, links))
            cursor += len(lines)*points*1.29 + blocks[-1][1]
        return blocks

    for size in (11, 10.5, 10, 9.5, 9):
        blocks = measure(size)
        if sum(len(lines)*points*1.29+gap for lines,gap,_,points,_ in blocks) <= 766:
            break

    def page():
        ctx.set_source_rgb(*teal)
        ctx.rectangle(42, 24, 511, 3)
        ctx.fill()
        return 36

    y = page()
    if photo:
        image = cairo.ImageSurface.create_from_png(io.BytesIO(photo))
        scale = min(85/image.get_width(), 102/image.get_height())
        ctx.save()
        ctx.translate(553-image.get_width()*scale, 36)
        ctx.scale(scale, scale)
        ctx.set_source_surface(image)
        ctx.paint()
        ctx.restore()
    for lines, gap, level, points, links in blocks:
        height = len(lines)*points*1.29
        if y + gap + height > 804 and height < 765:
            ctx.show_page()
            y = page()
        y += gap
        ctx.set_source_rgb(*[navy, teal, navy, ink][level])
        ctx.select_font_face("DejaVu Sans", 0, int(level < 3))
        ctx.set_font_size(points)
        for line in lines:
            if y + points*1.29 > 810:
                ctx.show_page()
                y = page()
                ctx.set_source_rgb(*[navy, teal, navy, ink][level])
            ctx.move_to(42, y + points)
            start = 0
            for label, url in links:
                index = line.find(label, start)
                if index == -1:
                    continue
                ctx.show_text(line[start:index])
                ctx.tag_begin(cairo.TAG_LINK, f"uri='{url}'")
                ctx.set_source_rgb(*teal)
                ctx.show_text(label)
                ctx.tag_end(cairo.TAG_LINK)
                ctx.set_source_rgb(*[navy, teal, navy, ink][level])
                start = index + len(label)
            ctx.show_text(line[start:])
            y += points*1.29
    surface.finish()
    return stream.getvalue()


if __name__ == "__main__":
    data = sys.stdin.buffer.read()
    end = 4 + int.from_bytes(data[:4], "big")
    sys.stdout.buffer.write(render(data[end:].decode(), data[4:end]))
