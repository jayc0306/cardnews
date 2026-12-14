"""영상 캡처 카드뉴스 (today.worthy 형식).

표지: 영상 장면 한 장을 꽉 채우고 아래 가운데 2줄 제목 + 로고.
본문: 한 장에 장면 2개(위·아래), 장면마다 그때 한 말 2줄 자막(핵심 단어 핫핑크).

story.json 키: cover_frame, cover_headline, source_label, panels[{t, text}], caption, hashtags
"""
from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageFilter

from .render import Block, WHITE, block, brand_mark, cover_crop, draw_block, font, line_w, shade
from .video import frame_at, probe

W, H = 1080, 1350
PANEL_H = H // 2


def _frame(video: str, t: float, dur: float) -> Image.Image:
    fr = frame_at(video, max(0.0, min(float(t), dur - 0.5)))
    if fr.width > fr.height:  # 원본에 박힌 자막 줄(아래쪽)을 잘라 우리 자막과 겹치지 않게
        fr = fr.crop((0, 0, fr.width, int(fr.height * 0.8)))
    return fr


def _fit(text, size, lh, max_w, **kw):
    for k in (1.0, 0.92, 0.85, 0.78, 0.72):
        b = block(text, int(size * k), int(lh * k), 99999, color=WHITE, **kw)
        if max(line_w(ln, b.size) for ln in b.lines) <= max_w:
            return b
    return block(text, int(size * 0.72), int(lh * 0.72), max_w, color=WHITE, **kw)


def _shadowed(c: Image.Image, b: Block, first: float, cx: float = W / 2, blur=7, alpha=200) -> Image.Image:
    sh = Image.new("RGBA", c.size, (0, 0, 0, 0))
    draw_block(ImageDraw.Draw(sh), Block(b.lines, b.size, b.lh, (0, 0, 0, alpha), (0, 0, 0, alpha)), first + 2, cx=cx)
    c = Image.alpha_composite(c.convert("RGBA"), sh.filter(ImageFilter.GaussianBlur(blur)))
    draw_block(ImageDraw.Draw(c), b, first, cx=cx)
    return c


def cover(video: str, story: dict, brand: str, dur: float) -> Image.Image:
    cf = story.get("cover_frame")
    c = cover_crop(_frame(video, cf if cf not in (None, "") else dur * 0.1, dur), W, H, 0.3)
    c = shade(c, 0.45, 1.0, 215, 1.3)
    lines = [ln for ln in story["cover_headline"].split("\n") if ln.strip()]
    last = _fit(lines[-1], 78, 100, W - 110, w=800, bold_w=800)
    y_last = 1128
    c = _shadowed(c, last, y_last)
    if len(lines) > 1:
        top = _fit("\n".join(lines[:-1]), 62, 82, W - 140, w=600, bold_w=800)
        c = _shadowed(c, top, y_last - 92 - top.span)
    c = c.convert("RGB")
    brand_mark(c, brand, 38, 1236, cx=W / 2, shadow=True)
    return c


def panel(video: str, p: dict, dur: float) -> Image.Image:
    c = cover_crop(_frame(video, p.get("t", 0), dur), W, PANEL_H, 0.3)
    c = shade(c, 0.45, 1.0, 190, 1.3)
    b = _fit(p.get("text", ""), 50, 66, W - 90, w=800, bold_w=800)
    return _shadowed(c, b, PANEL_H - 78 - b.span).convert("RGB")


def render_vcards(story: dict, video: str, out_dir: str, brand: str) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    dur = probe(video)["dur"] or 1
    paths = []
    p0 = os.path.join(out_dir, "card_01.png")
    cover(video, story, brand, dur).save(p0, optimize=True)
    paths.append(p0)
    panels = [p for p in (story.get("panels") or []) if isinstance(p, dict) and p.get("text")]
    src = (story.get("source_label") or "").strip()
    for i in range(0, len(panels), 2):
        card = Image.new("RGB", (W, H), (0, 0, 0))
        pair = panels[i:i + 2]
        for j, p in enumerate(pair):
            card.paste(panel(video, p, dur), (0, j * PANEL_H))
        if len(pair) == 1:  # 홀수면 마지막 장은 장면 하나를 크게
            p = pair[0]
            big = cover_crop(_frame(video, p.get("t", 0), dur), W, H, 0.3)
            big = shade(big, 0.5, 1.0, 200, 1.3)
            b = _fit(p["text"], 54, 72, W - 90, w=800, bold_w=800)
            card = _shadowed(big, b, H - 120 - b.span).convert("RGB")
        brand_mark(card, brand, 30, 70, x=48, shadow=True)
        if src:
            d = ImageDraw.Draw(card)
            y = (PANEL_H if len(pair) == 2 else H) - 26
            d.text((W - 36, y + 1), src, font=font(500, 22), fill=(0, 0, 0), anchor="rm")
            d.text((W - 36, y), src, font=font(500, 22), fill=(225, 225, 225), anchor="rm")
        pth = os.path.join(out_dir, f"card_{len(paths) + 1:02d}.png")
        card.save(pth, optimize=True)
        paths.append(pth)
    return paths
