"""2단계(사진 찾기): story.json 의 image_query 로 무료 사진 후보를 모은다.

work/<id>/candidates/<slot>_<n>.jpg 와 candidates.json 을 만든다.
slot 은 "cover" 또는 "s01"(슬라이드 번호, 1부터).
출처: Wikimedia Commons(키 불필요) + Pexels(PEXELS_API_KEY 가 있으면).
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import time
from urllib.parse import urlparse

import requests
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
UA = {"User-Agent": "cardnews-bot/1.0 (https://github.com/jayc0306/cardnews)"}
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
PEXELS =os.environ.get("PEXELS_API_KEY", "").strip()
PER_SLOT = 4       # 사진 사이트에서 가져올 수
MAX_PER_SLOT = 7   # 웹 검색 후보 포함 자리당 최대


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "").strip()


def commons(query: str, n: int) -> list[dict]:
    params = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
              "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": n * 3, "prop": "imageinfo",
              "iiprop": "url|size|extmetadata", "iiurlwidth": 1400}
    for attempt in range(3):
        r = requests.get("https://commons.wikimedia.org/w/api.php", params=params, headers=UA, timeout=20)
        if r.status_code != 429:
            break
        time.sleep(5 * (attempt + 1))
    r.raise_for_status()
    pages = sorted((r.json().get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        if ii.get("width", 0) < 800 or ii.get("height", 0) < 500:
            continue
        md = ii.get("extmetadata") or {}
        out.append({"url": ii.get("thumburl") or ii.get("url"), "source": "Wikimedia Commons",
                    "title": p.get("title", "").replace("File:", ""),
                    "credit": _strip_html((md.get("Artist") or {}).get("value", ""))[:60],
                    "license": (md.get("LicenseShortName") or {}).get("value", "")})
        if len(out) >= n:
            break
    return out


def pexels(query: str, n: int) -> list[dict]:
    if not PEXELS:
        return []
    r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": PEXELS},
                     params={"query": query, "per_page": n, "orientation": "portrait"}, timeout=20)
    r.raise_for_status()
    return [{"url": p["src"]["large2x"], "source": "Pexels", "title": p.get("alt", ""),
             "credit": p.get("photographer", ""), "license": "Pexels License"} for p in r.json().get("photos", [])]


def fetch(url: str) -> Image.Image | None:
    try:
        h = UA if "wikimedia.org" in url else BROWSER
        r = requests.get(url, headers=h, timeout=30)
        r.raise_for_status()
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        return im if max(im.size) >= 600 and min(im.size) >= 300 else None
    except Exception:
        return None


def collect(d: str):
    sp = os.path.join(d, "story.json")
    if not os.path.isfile(sp):
        return
    with open(sp, encoding="utf-8") as f:
        story = json.load(f)
    web = {}
    wp = os.path.join(d, "web_images.json")
    if os.path.isfile(wp):
        try:
            with open(wp, encoding="utf-8") as f:
                web = {k: [u for u in v if isinstance(u, str) and u.startswith("https://")][:6]
                       for k, v in json.load(f).items() if isinstance(v, list)}
        except Exception as e:
            print(f"web_images.json 읽기 실패: {e}")
    slots = {}
    if story.get("cover_image_query") or web.get("cover"):
        slots["cover"] = story.get("cover_image_query", "")
    for i, s in enumerate(story.get("slides", []), 1):
        if s.get("image_query") or web.get(f"s{i:02d}"):
            slots[f"s{i:02d}"] = s.get("image_query", "")
    for i, b in enumerate(story.get("broll") or [], 1):  # 릴스 보조 화면용 사진
        if isinstance(b, dict) and (b.get("query") or web.get(f"b{i:02d}")) and b.get("frame") in (None, ""):
            slots[f"b{i:02d}"] = b.get("query", "")
    if not slots:
        return
    cdir = os.path.join(d, "candidates")
    os.makedirs(cdir, exist_ok=True)
    meta = {}
    cache: dict[str, list[dict]] = {}
    for slot, q in slots.items():
        q = (q or "").strip()
        found = [{"url": u, "source": urlparse(u).netloc.replace("www.", ""), "title": "", "credit": "",
                  "license": ""} for u in web.get(slot, [])]
        try:
            if q and q not in cache:
                cache[q] = pexels(q, PER_SLOT) + commons(q, PER_SLOT)
                time.sleep(0.5)
        except Exception as e:
            print(f"[{slot}] 검색 실패 {q!r}: {e}")
            cache[q] = []
        n = 0
        for c in found + cache.get(q, []):
            if n >= MAX_PER_SLOT:
                break
            im = fetch(c["url"])
            if im is None:
                continue
            name = f"{slot}_{n}.jpg"
            im.thumbnail((1600, 1600))
            im.save(os.path.join(cdir, name), quality=88)
            meta[name] = {**c, "query": q}
            n += 1
        print(f"[{slot}] {q!r} → 후보 {n}장")
    with open(os.path.join(d, "candidates.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def main():
    if not os.path.isdir(WORK):
        return
    for name in sorted(os.listdir(WORK)):
        d = os.path.join(WORK, name)
        if os.path.isdir(d):
            try:
                collect(d)
            except Exception as e:  # 사진 찾기가 실패해도 기사 사진으로 계속 진행
                print(f"{name}: 사진 후보 수집 실패: {e}")


if __name__ == "__main__":
    sys.exit(main())
