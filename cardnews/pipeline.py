"""URL/본문 + (선택) 직접 보낸 사진 → 카드 PNG + 릴스 MP4 + 캡션."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime

from .reels import make_reel, pick_bgm
from .render import render_all
from .scrape import fetch_article

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cfg(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def run(url: str | None = None, text: str | None = None, user_images: list | None = None,
        style: str | None = None, make_video: bool = True, note: str = "") -> dict:
    style = style or cfg("DEFAULT_STYLE", "story")
    brand = cfg("BRAND_NAME", "BRAND")

    if url:
        article = fetch_article(url)
    else:
        lines = (text or "").strip().splitlines()
        article = {"url": "", "title": lines[0] if lines else "", "body": text or "", "images": []}
    if user_images:  # 직접 보낸 사진을 앞 번호로
        article["images"] = list(user_images) + article["images"]
    if len(article["body"]) < 150:
        raise ValueError("기사 본문을 가져오지 못했습니다. 본문 텍스트를 직접 붙여 보내 주세요.")

    from .writer import write_story  # API 모드에서만 필요 (anthropic 패키지)
    story = write_story(article, style=style, extra_note=note, source_name=cfg("SOURCE_NAME"))

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^\w가-힣]+", "_", article["title"])[:30].strip("_") or "post"
    out_dir = os.path.join(ROOT, "output", f"{stamp}_{slug}")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "story.json"), "w", encoding="utf-8") as f:
        json.dump(story, f, ensure_ascii=False, indent=2)
    img_dir = os.path.join(out_dir, "source_images")
    os.makedirs(img_dir, exist_ok=True)
    for i, im in enumerate(article["images"]):
        im.save(os.path.join(img_dir, f"{i:02d}.jpg"), quality=90)

    tagline, tagline_sub = cfg("BRAND_TAGLINE"), cfg("BRAND_TAGLINE_SUB")
    cards = render_all(story, article["images"], out_dir, brand, style=style,
                       tagline=tagline, tagline_sub=tagline_sub)[:20]  # 인스타 캐러셀 최대 20장

    reel = None
    if make_video:
        bgm = pick_bgm(os.path.join(ROOT, "assets", "bgm"))
        reel = make_reel(story, article["images"], out_dir, brand, style=style, bgm=bgm,
                         tagline=tagline, tagline_sub=tagline_sub)

    caption = story["caption"].strip() + "\n\n" + " ".join("#" + h.lstrip("#").replace(" ", "") for h in story["hashtags"])
    with open(os.path.join(out_dir, "caption.txt"), "w", encoding="utf-8") as f:
        f.write(caption)
    return {"dir": out_dir, "cards": cards, "reel": reel, "caption": caption, "story": story}


def rerender(out_dir: str, style: str | None = None, make_video: bool = True) -> dict:
    """story.json 을 손으로 고친 뒤 다시 그리기."""
    from PIL import Image
    style = style or cfg("DEFAULT_STYLE", "story")
    brand = cfg("BRAND_NAME", "BRAND")
    with open(os.path.join(out_dir, "story.json"), encoding="utf-8") as f:
        story = json.load(f)
    video = os.path.join(out_dir, "source.mp4")
    if style == "video" and os.path.isfile(video):
        from .video import render_video_post
        return {"dir": out_dir, **render_video_post(story, video, out_dir, brand,
                                                       img_dir=os.path.join(out_dir, "source_images"))}
    if style == "vcards" and os.path.isfile(video):
        from .vcards import render_vcards
        return {"dir": out_dir, "cards": render_vcards(story, video, out_dir, brand), "reel": None}
    if style in ("video", "vcards"):
        style = "one"
    img_dir = os.path.join(out_dir, "source_images")
    images = [Image.open(os.path.join(img_dir, n)).convert("RGB") for n in sorted(os.listdir(img_dir))] if os.path.isdir(img_dir) else []
    tagline, tagline_sub = cfg("BRAND_TAGLINE"), cfg("BRAND_TAGLINE_SUB")
    cards = render_all(story, images, out_dir, brand, style=style, tagline=tagline, tagline_sub=tagline_sub)
    reel = make_reel(story, images, out_dir, brand, style=style,
                     bgm=pick_bgm(os.path.join(ROOT, "assets", "bgm")),
                     tagline=tagline, tagline_sub=tagline_sub) if make_video else None
    return {"dir": out_dir, "cards": cards, "reel": reel}
