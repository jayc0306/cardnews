"""기사 URL → 제목, 본문, 기사 이미지."""
from __future__ import annotations

import io
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from PIL import Image

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
MIN_SIDE = 500


def fetch_article(url: str, max_images: int = 12) -> dict:
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    r.encoding = r.apparent_encoding or r.encoding
    soup = BeautifulSoup(r.text, "html.parser")

    def meta(prop):
        tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        return tag.get("content", "").strip() if tag else ""

    title = meta("og:title") or (soup.title.string.strip() if soup.title and soup.title.string else "")

    for bad in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript"]):
        bad.decompose()

    # 문단이 가장 많이 모인 컨테이너를 본문으로 본다
    best, best_len = None, 0
    for el in soup.find_all(["article", "div", "section"]):
        text_len = sum(len(p.get_text(strip=True)) for p in el.find_all("p", recursive=False))
        if text_len > best_len:
            best, best_len = el, text_len
    root = soup.find("article") or best or soup.body
    paras = [p.get_text(" ", strip=True) for p in (root.find_all("p") if root else [])]
    body = "\n".join(p for p in paras if len(p) > 20)
    if len(body) < 200 and root:
        body = root.get_text("\n", strip=True)

    urls = []
    og = meta("og:image")
    if og:
        urls.append(urljoin(url, og))
    for img in (root.find_all("img") if root else []):
        src = img.get("data-src") or img.get("data-original") or img.get("src")
        if src and not src.startswith("data:"):
            urls.append(urljoin(url, src))
    seen, images = set(), []
    for u in urls:
        if u in seen or len(images) >= max_images:
            continue
        seen.add(u)
        im = download_image(u)
        if im is not None:
            images.append(im)
    return {"url": url, "title": title, "body": body[:20000], "images": images}


def download_image(u: str) -> Image.Image | None:
    try:
        r = requests.get(u, headers=UA, timeout=15)
        r.raise_for_status()
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        if min(im.size) < MIN_SIDE:
            return None
        return im
    except Exception:
        return None
