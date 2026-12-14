"""카드뉴스 렌더러 — 레퍼런스 2종을 픽셀 실측해 만든 템플릿.

측정 방법: 아이폰 스크린샷(가로 588px)의 슬라이드 영역을 1080px 기준으로 ×1.837 환산.
좌표는 '글자 줄의 세로 중심(center)' 기준. 오차 ±5px.

[story] dy1.mag형 — 1080×1440 (3:4)
  표지  : 풀블리드 사진, 약한 하단 어둡게. 헤드라인 흰색 78px/700, 좌측 x=73, 줄간격 107px,
          마지막 줄 중심 y=1148. 브랜드 소문자 33px/800 가운데, 중심 y=1323.
  본문  : 흰 배경. 헤드라인 55px/800, 가운데, 첫 줄 중심 y=202, 줄간격 73px, 핵심 빨강.
          사진 780×520 (x=150), 헤드라인 아래 95px. 라벨 22px/700 흰 박스+검정 2px 테두리, 사진 밖으로 26px 걸침.
          사진 아래 45px부터 본문 33px/400(굵게 700), 줄간격 51px, 문단 사이 +30px.
          순서: 밑줄 사실 → 일반(굵은 키워드) → 빨간 결론(700). 위쪽 정렬(아래는 여백).
          우하단 모서리에 검정 브랜드 태그(흰 글씨 24px/800).
  마지막: 회색 배경(#EBEBED).

[photo] THE MOVE형 — 1080×1350 (4:5)
  공통  : 풀블리드 사진 + 하단 40%부터 짙은 검정 그라데이션 + 필름 그레인. 모든 텍스트 가운데 정렬, 아래 기준 배치.
  표지  : 'Breaking' 36px/800 흰색 중심 y=136. 헤드라인 78px/800 흰색 2줄, 줄간격 119px,
          마지막 줄 중심 y=1192, 키워드 빨간 하이라이트 박스. 브랜드 33px/900, 헤드라인 첫 줄보다 98px 위.
  본문  : 브랜드 30px/900 중심 y=1268.
          문단(흰 31px/400, 굵게 700, 줄간격 59px, 문단 사이 +27px, 최대폭 640px) 마지막 줄 중심 y=1166.
          헤드라인 50px/800 형광 연두(#E4FF54) 1줄, 첫 문단 첫 줄보다 107px 위.
          킥커 26px/400 연회색(#D7D7D7), 헤드라인보다 97px 위.
  아웃트로: 브랜드 100px/900 중심 y=540, 태그라인(빨간 하이라이트) y=659, 서브 y=718, 34px/500.

릴스(1080×1920): 배경은 화면 전체로 채우고, 위 레이아웃을 세로 가운데 영역에 그대로 얹는다
  → 인스타 릴스 하단 UI(캡션·버튼)와 겹치지 않음.

텍스트 마크업:  **굵게**   [[빨강/하이라이트]]   __밑줄__   \n 강제 줄바꿈
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

FONT_DIR = os.environ.get("FONT_DIR", r"C:\Windows\Fonts")
# 가변 폰트(굵기 조절). 기본 = 프로젝트 fonts/ 의 Pretendard(OFL), 없으면 Noto Sans KR.
_PRETENDARD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "PretendardVariable.ttf")
FONT_VF = os.environ.get("FONT_VF") or (_PRETENDARD if os.path.exists(_PRETENDARD)
                                        else os.path.join(FONT_DIR, "NotoSansKR-VF.ttf"))

BLACK = (17, 17, 17)
RED = (251, 28, 139)      # 포인트 색 = azmag 로고 핫핑크
HILITE = (251, 28, 139)
NEON = (228, 255, 84)
KICKER_GRAY = (215, 215, 215)
GRAY_BG = (235, 235, 237)
WHITE = (255, 255, 255)

_cache: dict[tuple[int, int], ImageFont.FreeTypeFont] = {}


def font(weight: int, size: int) -> ImageFont.FreeTypeFont:
    key = (weight, size)
    if key not in _cache:
        f = ImageFont.truetype(FONT_VF, size)
        try:
            f.set_variation_by_axes([weight])
        except Exception:
            pass
        _cache[key] = f
    return _cache[key]


# ---------------------------------------------------------------- brand logo
_LOGO = os.environ.get("BRAND_LOGO") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "logo.png")
_logo_cache: dict[tuple[int, bool], Image.Image] = {}


def _logo(h: int, light: bool) -> Image.Image | None:
    """투명 PNG 로고를 높이 h로. light=True 면 검정 부분을 흰색으로(어두운 사진 위), 포인트 색은 유지."""
    if not os.path.isfile(_LOGO):
        return None
    key = (h, light)
    if key not in _logo_cache:
        im = Image.open(_LOGO).convert("RGBA")
        im = im.resize((max(1, round(im.width * h / im.height)), h), Image.LANCZOS)
        if light:
            px = im.load()
            for y in range(im.height):
                for x in range(im.width):
                    r, g, b, a = px[x, y]
                    if a and max(r, g, b) < 90:  # 검정 → 흰색
                        px[x, y] = (255, 255, 255, a)
        _logo_cache[key] = im
    return _logo_cache[key]


def brand_mark(c: Image.Image, brand: str, size: int, cy: float, light=True, cx: float | None = None,
               x: float | None = None, right: float | None = None, weight=800, shadow=False):
    """로고 파일이 있으면 로고를, 없으면 브랜드 글자를 그린다. size = 글자 크기 기준."""
    lg = _logo(int(size * 1.25), light)
    if lg is None:
        d = ImageDraw.Draw(c)
        if cx is not None:
            d.text((cx, cy), brand, font=font(weight, size), fill=WHITE if light else BLACK, anchor="mm")
        else:
            tw = font(weight, size).getlength(brand)
            d.text((right - tw if right is not None else x, cy), brand, font=font(weight, size),
                   fill=WHITE if light else BLACK, anchor="lm")
        return
    w = lg.width
    left = cx - w / 2 if cx is not None else (right - w if right is not None else x)
    top = cy - lg.height * 0.42  # 'g' 꼬리 때문에 글자 몸통 중심을 cy 에 맞춤
    if shadow:
        sh = Image.new("RGBA", lg.size, (0, 0, 0, 0))
        sh.putalpha(lg.getchannel("A").point(lambda v: v * 110 // 255))
        c.paste(sh, (int(left + 2), int(top + 3)), sh)
    c.paste(lg, (int(left), int(top)), lg)


def brand_width(brand: str, size: int, weight=800) -> float:
    lg = _logo(int(size * 1.25), True)
    return lg.width if lg is not None else font(weight, size).getlength(brand)


# ---------------------------------------------------------------- rich text
@dataclass
class Run:
    text: str
    weight: int
    red: bool = False
    underline: bool = False


def parse_markup(s: str, w: int, bold_w: int, red=False) -> list[list[Run]]:
    lines: list[list[Run]] = [[]]
    bold, is_red, ul = False, red, False
    buf, i = "", 0

    def flush():
        nonlocal buf
        if buf:
            lines[-1].append(Run(buf, bold_w if bold else w, is_red, ul))
            buf = ""

    while i < len(s):
        two = s[i:i + 2]
        if two == "**":
            flush(); bold = not bold; i += 2
        elif two == "[[":
            flush(); is_red = True; i += 2
        elif two == "]]":
            flush(); is_red = red; i += 2
        elif two == "__":
            flush(); ul = not ul; i += 2
        elif s[i] == "\n":
            flush(); lines.append([]); i += 1
        else:
            buf += s[i]; i += 1
    flush()
    return lines


def _w(r: Run, size: int) -> float:
    return font(r.weight, size).getlength(r.text)


def wrap(lines: list[list[Run]], size: int, max_w: int) -> list[list[Run]]:
    out = []
    for line in lines:
        words = []
        for r in line:
            parts = r.text.split(" ")
            for j, p in enumerate(parts):
                t = p + (" " if j < len(parts) - 1 else "")
                if t:
                    words.append(Run(t, r.weight, r.red, r.underline))
        cur, cw = [], 0.0
        for wd in words:
            ww = _w(wd, size)
            trail = font(wd.weight, size).getlength(" ") if wd.text.endswith(" ") else 0
            if cur and cw + ww - trail > max_w:
                out.append(cur); cur, cw = [], 0.0
            cur.append(wd); cw += ww
        out.append(cur)
    return out


def line_w(line: list[Run], size: int) -> float:
    if not line:
        return 0
    last = line[-1]
    return sum(_w(r, size) for r in line[:-1]) + font(last.weight, size).getlength(last.text.rstrip(" "))


@dataclass
class Block:
    lines: list
    size: int
    lh: int          # 줄 중심 간 거리(px)
    color: tuple
    red_color: tuple = RED
    hilite: bool = False

    @property
    def span(self) -> int:  # 첫 줄 중심 ~ 마지막 줄 중심
        return (len(self.lines) - 1) * self.lh


def block(text, size, lh, max_w, w=400, bold_w=700, color=BLACK, red=False, red_color=RED, hilite=False):
    return Block(wrap(parse_markup(text, w, bold_w, red), size, max_w), size, lh, color, red_color, hilite)


def draw_block(d: ImageDraw.ImageDraw, b: Block, first_center: float, cx: float | None = None, x: float = 0,
               right: float | None = None):
    y = first_center
    for line in b.lines:
        lw = line_w(line, b.size)
        px = right - lw if right is not None else (cx - lw / 2 if cx is not None else x)
        for r in line:
            f = font(r.weight, b.size)
            tw = f.getlength(r.text.rstrip(" ")) if r is line[-1] else f.getlength(r.text)
            if r.red and b.hilite:
                d.rectangle([px - 6, y - b.size * 0.56, px + f.getlength(r.text.rstrip(" ")) + 6,
                             y + b.size * 0.56], fill=HILITE)
                color = b.color
            else:
                color = b.red_color if r.red else b.color
            d.text((px, y), r.text, font=f, fill=color, anchor="lm")
            if r.underline:
                uy = y + b.size * 0.62
                d.line([(px, uy), (px + tw, uy)], fill=color, width=max(2, b.size // 15))
            px += f.getlength(r.text)
        y += b.lh
    return y - b.lh  # 마지막 줄 중심


# ---------------------------------------------------------------- images
def cover_crop(img: Image.Image, w: int, h: int, focus_y: float = 0.35) -> Image.Image:
    img = img.convert("RGB")
    s = max(w / img.width, h / img.height)
    nw, nh = int(img.width * s + 0.5), int(img.height * s + 0.5)
    img = img.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - w) // 2, int((nh - h) * focus_y)
    return img.crop((left, top, left + w, top + h))


def shade(c: Image.Image, start: float, end: float, max_a: int, power=1.2) -> Image.Image:
    w, h = c.size
    col = Image.new("L", (1, h))
    y0, y1 = int(h * start), int(h * end)
    for y in range(h):
        t = 0 if y < y0 else min(1.0, (y - y0) / max(1, y1 - y0))
        col.putpixel((0, y), int(max_a * t ** power))
    return Image.composite(Image.new("RGB", (w, h)), c, col.resize((w, h)))


def grain(c: Image.Image, amount=0.05) -> Image.Image:
    return Image.blend(c, Image.effect_noise(c.size, 48).convert("RGB"), amount)


def label(d, text, x, y_center, anchor_right=False):
    f = font(700, 22)
    tw = f.getlength(text)
    bw, bh = tw + 28, 50
    x0 = x - bw if anchor_right else x
    d.rectangle([x0, y_center - bh / 2, x0 + bw, y_center + bh / 2], fill=WHITE, outline=BLACK, width=2)
    d.text((x0 + 14, y_center), text, font=f, fill=BLACK, anchor="lm")


def stat_box(d, stat, box):
    x0, y0, x1, y1 = box
    bv, av = stat.get("before_value", ""), stat.get("after_value", "")
    bl, al = stat.get("before_label", ""), stat.get("after_label", "")
    maxw = (x1 - x0) - 40
    # 글자 실제 폭을 재서 상자 크기를 정하고, 넘치면 글자를 줄인다 (숫자끼리 겹치지 않게)
    for k in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5):
        fb, fa, fl = font(500, int(44 * k)), font(800, int(70 * k)), font(400, 17)
        wb = max(d.textlength(bv, font=fb), d.textlength(bl, font=fl)) if (bv or bl) else 0
        wa = max(d.textlength(av, font=fa), d.textlength(al, font=fl))
        gap = 56 if wb else 0
        bw = max(520, wb + gap + wa + 80, d.textlength(stat.get("title", ""), font=font(700, 20)) + 60)
        if bw <= maxw:
            break
    bw = min(bw, maxw)
    bh = 170
    bx, by = (x0 + x1 - bw) / 2, (y0 + y1 - bh) / 2
    d.rectangle([bx, by, bx + bw, by + bh], fill=WHITE)
    d.text(((x0 + x1) / 2, by + 30), stat.get("title", ""), font=font(700, 20), fill=BLACK, anchor="mm")
    inner = wb + gap + wa
    sx = bx + (bw - inner) / 2
    cl, cr = sx + wb / 2, sx + wb + gap + wa / 2
    if wb:
        d.text((cl, by + 102), bv, font=fb, fill=BLACK, anchor="mm")
        d.text((cl, by + 146), bl, font=fl, fill=(110, 110, 110), anchor="mm")
    d.text((cr, by + 98), av, font=fa, fill=RED, anchor="mm")
    d.text((cr, by + 146), al, font=fl, fill=(110, 110, 110), anchor="mm")


# ---------------------------------------------------------------- story (dy1형)
STORY_H = 1440


def story_cover(headline, image, brand, w, h):
    oy = (h - STORY_H) // 2
    c = cover_crop(image, w, h) if image is not None else Image.new("RGB", (w, h), (45, 45, 48))
    c = shade(c, 0.5, 1.0, 150)
    d = ImageDraw.Draw(c)
    b = block(headline, 78, 107, w - 146, w=700, bold_w=800, color=WHITE)
    draw_block(d, b, oy + 1148 - b.span, x=73)
    brand_mark(c, brand, 33, oy + 1323, cx=w / 2)
    return c


def story_slide(s, image, brand, w, h):
    oy = (h - STORY_H) // 2
    c = Image.new("RGB", (w, h), GRAY_BG if s.get("bg") == "gray" else WHITE)
    d = ImageDraw.Draw(c)
    for k in (1.0, 0.94, 0.88, 0.82, 0.76):
        hd = block(s.get("headline", ""), int(55 * k), int(73 * k), 920, w=800, bold_w=900)
        bodies = []
        for key in ("fact", "body", "punch"):
            t = (s.get(key) or "").strip()
            if t:
                bodies.append(block(t, int(33 * k), int(51 * k), 900, w=700 if key == "punch" else 400,
                                    bold_w=700 if key != "punch" else 800, red=(key == "punch")))
        img_h = int(520 * k) if image is not None else 0
        y_img = 202 + hd.span + int(27 * k) + int(95 * k)
        y_txt = (y_img + img_h + int(45 * k) + int(17 * k)) if img_h else (202 + hd.span + int(120 * k))
        end = y_txt + sum(b.span for b in bodies) + max(0, len(bodies) - 1) * int(81 * k)
        if end <= STORY_H - 150:
            break

    draw_block(d, hd, oy + 202, cx=w / 2)
    if img_h:
        iw = int(780 * k)
        box = ((w - iw) // 2, oy + y_img, (w + iw) // 2, oy + y_img + img_h)
        c.paste(cover_crop(image, iw, img_h), box[:2])
        if (s.get("stat") or {}).get("after_value"):
            stat_box(d, s["stat"], box)
        pos = {"tl": (box[0] - 26, box[1] + 55, False), "tr": (box[2] + 26, box[1] + 55, True),
               "ml": (box[0] - 26, (box[1] + box[3]) / 2, False), "mr": (box[2] + 26, (box[1] + box[3]) / 2, True),
               "bl": (box[0] - 26, box[3] - 55, False), "br": (box[2] + 26, box[3] - 55, True)}
        for lb in s.get("labels") or []:
            x, y, right = pos.get(lb.get("pos"), pos["tl"])
            label(d, lb["text"], x, y, right)
    y = oy + y_txt
    for b in bodies:
        y = draw_block(d, b, y, cx=w / 2) + int(81 * k)

    # 우하단 브랜드 태그
    tw = brand_width(brand, 24)
    x1, y1 = w, oy + STORY_H - 14
    d.rectangle([x1 - tw - 24, y1 - 48, x1, y1], fill=BLACK)
    brand_mark(c, brand, 24, y1 - 24, cx=x1 - tw / 2 - 12)
    return c


# ---------------------------------------------------------------- photo (THE MOVE형)
PHOTO_H = 1350


def _photo_bg(image, w, h, start=0.4, max_a=225):
    c = cover_crop(image, w, h, 0.25) if image is not None else Image.new("RGB", (w, h), (26, 26, 28))
    c = Image.blend(c, Image.new("RGB", (w, h)), 0.08)
    oy = (h - PHOTO_H) // 2
    s0 = (oy + PHOTO_H * start) / h
    s1 = (oy + PHOTO_H * 0.97) / h
    return shade(c, s0, s1, max_a)


def photo_cover(headline, image, brand, kicker, w, h):
    oy = (h - PHOTO_H) // 2
    c = _photo_bg(image, w, h, 0.45, 215)
    d = ImageDraw.Draw(c)
    if kicker:
        d.text((w / 2, oy + 136), kicker, font=font(800, 36), fill=WHITE, anchor="mm")
    b = block(headline, 78, 119, 960, w=800, bold_w=900, color=WHITE, hilite=True)
    first = oy + 1192 - b.span
    draw_block(d, b, first, cx=w / 2)
    brand_mark(c, brand, 33, first - 98, cx=w / 2, weight=900)
    return grain(c)


def photo_slide(s, image, brand, w, h):
    oy = (h - PHOTO_H) // 2
    c = _photo_bg(image, w, h)
    d = ImageDraw.Draw(c)
    paras = [block(t.strip(), 31, 59, 640, w=400, bold_w=700, color=WHITE, red_color=NEON)
             for t in (s.get(k) or "" for k in ("fact", "body", "punch")) if t.strip()]
    hd = block(s.get("headline", ""), 50, 64, 920, w=800, bold_w=900, color=NEON, red_color=NEON)
    kk = block(s["kicker"], 26, 36, 900, w=400, color=KICKER_GRAY) if s.get("kicker") else None

    # 아래에서 위로 쌓기
    y = oy + 1166
    starts = []
    for p in reversed(paras):
        first = y - p.span
        starts.append((p, first))
        y = first - 86
    y += 86  # 첫 문단 첫 줄 중심
    head_last = y - 107 if paras else oy + 1166
    head_first = head_last - hd.span
    for p, first in starts:
        draw_block(d, p, first, cx=w / 2)
    draw_block(d, hd, head_first, cx=w / 2)
    if kk:
        draw_block(d, kk, head_first - 97 - kk.span, cx=w / 2)
    brand_mark(c, brand, 30, oy + 1268, cx=w / 2, weight=900)
    return grain(c)


def photo_outro(brand, tagline, sub, image, w, h):
    oy = (h - PHOTO_H) // 2
    c = cover_crop(image, w, h) if image is not None else Image.new("RGB", (w, h), (26, 26, 28))
    c = Image.blend(c, Image.new("RGB", (w, h)), 0.4)
    d = ImageDraw.Draw(c)
    brand_mark(c, brand, 100, oy + 540, cx=w / 2, weight=900)
    if tagline:
        draw_block(d, block(f"[[{tagline}]]", 34, 59, 900, w=500, color=WHITE, hilite=True), oy + 659, cx=w / 2)
    if sub:
        draw_block(d, block(sub, 34, 59, 900, w=500, color=WHITE), oy + 718, cx=w / 2)
    return grain(c)


# ---------------------------------------------------------------- one (한 장 뉴스형)
def one_card(headline, image, brand, w, h):
    """사진 한 장 꽉 채움 + 오른쪽 아래 2줄 흰 제목 + 왼쪽 위 작은 브랜드."""
    oy = (h - PHOTO_H) // 2
    c = cover_crop(image, w, h, 0.3) if image is not None else Image.new("RGB", (w, h), (30, 30, 32))
    c = shade(c, (oy + PHOTO_H * 0.5) / h, (oy + PHOTO_H) / h, 170, 1.4)
    b = block(headline, 80, 108, w - 140, w=700, bold_w=800, color=WHITE)
    first = oy + 1105 - b.span
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))  # 은은한 글자 그림자
    sd = ImageDraw.Draw(sh)
    sb = Block(b.lines, b.size, b.lh, (0, 0, 0, 110))
    draw_block(sd, sb, first + 3, right=w - 70 + 2)
    c = Image.alpha_composite(c.convert("RGBA"), sh).convert("RGB")
    d = ImageDraw.Draw(c)
    draw_block(d, b, first, right=w - 70)
    brand_mark(c, brand, 34, oy + 96, x=56, shadow=True)
    return c


# ---------------------------------------------------------------- entry
CARD_SIZE = {"story": (1080, STORY_H), "photo": (1080, PHOTO_H), "one": (1080, PHOTO_H)}


def load_image(x) -> Image.Image | None:
    if x is None or isinstance(x, Image.Image):
        return x
    try:
        return Image.open(x).convert("RGB")
    except Exception:
        return None


def render_all(story: dict, images: list, out_dir: str, brand: str, style: str = "story",
               size=None, prefix="card", tagline: str = "", tagline_sub: str = "") -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    w, h = size or CARD_SIZE[style]

    def pick(i):
        return load_image(images[i]) if i is not None and 0 <= i < len(images) else None

    cover_img = pick(story.get("cover_image_index", 0))
    if style == "one":
        frames = [one_card(story["cover_headline"], cover_img, brand, w, h)]
    elif style == "photo":
        frames = [photo_cover(story["cover_headline"], cover_img, brand, story.get("cover_kicker") or "Breaking", w, h)]
        frames += [photo_slide(s, pick(s.get("image_index", -1)), brand, w, h) for s in story["slides"]]
        if tagline:
            frames.append(photo_outro(brand, tagline, tagline_sub, cover_img, w, h))
    else:
        frames = [story_cover(story["cover_headline"], cover_img, brand, w, h)]
        frames += [story_slide(s, pick(s.get("image_index", -1)), brand, w, h) for s in story["slides"]]

    paths = []
    for i, im in enumerate(frames, start=1):
        p = os.path.join(out_dir, f"{prefix}_{i:02d}.png")
        im.save(p)
        paths.append(p)
    return paths
