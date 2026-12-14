"""기사 URL → 제목, 본문, 기사 이미지."""
from __future__ import annotations

import io
import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from PIL import Image

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
MIN_LONG, MIN_SHORT = 600, 250  # 아이콘·로고는 거르고 가로로 긴 기사 사진은 통과


TG_RE = re.compile(r"^https?://(?:www\.)?(?:t\.me|telegram\.me)/(?:s/)?([A-Za-z0-9_]{4,})/(\d+)")
URL_IN_TEXT = re.compile(r"https?://[^\s<>\"']+")


def fetch_telegram_post(url: str, follow_links: bool = True, max_images: int = 12) -> dict:
    """공개 채널 글(t.me/채널/번호) → 본문 + 사진. 글 안의 첫 기사 링크도 따라가 합친다."""
    if re.match(r"^https?://t\.me/c/", url):
        raise ValueError("비공개 채널 링크는 읽을 수 없어요. 그 글을 봇에게 '전달'해 주세요.")
    m = TG_RE.match(url)
    channel, post = m.group(1), m.group(2)
    r = requests.get(f"https://t.me/{channel}/{post}", params={"embed": "1", "mode": "tme"}, headers=UA, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    if soup.select_one(".tgme_widget_message_error"):
        raise ValueError("텔레그램 글을 찾을 수 없어요(삭제됐거나 비공개). 글을 봇에게 '전달'해 주세요.")
    owner = soup.select_one(".tgme_widget_message_owner_name")
    title_src = owner.get_text(strip=True) if owner else channel
    text_el = soup.select_one(".tgme_widget_message_text")
    links = []
    if text_el:
        for br in text_el.find_all("br"):
            br.replace_with("\n")
        links = [a.get("href") for a in text_el.find_all("a") if (a.get("href") or "").startswith("http")]
        text = text_el.get_text()
    else:
        text = ""
    img_urls = []
    for el in soup.select(".tgme_widget_message_photo_wrap, .tgme_widget_message_video_thumb, .link_preview_image"):
        mm = re.search(r"background-image:url\('([^']+)'\)", el.get("style", ""))
        if mm:
            img_urls.append(mm.group(1))
    images = [im for im in (download_image(u) for u in img_urls[:max_images]) if im is not None]
    art = {"url": url, "title": text.strip().split("\n")[0][:80] or title_src,
           "body": f"[텔레그램 채널: {title_src}]\n{text.strip()}", "images": images}
    if follow_links:
        art = merge_linked_article(art, links + URL_IN_TEXT.findall(text))
    return art


def merge_linked_article(art: dict, urls: list[str]) -> dict:
    """본문 안의 첫 기사 링크를 따라가 본문·사진을 덧붙인다(실패해도 원래 글은 유지)."""
    for u in urls:
        if TG_RE.match(u) or "t.me/" in u:
            continue
        try:
            linked = fetch_article(u)
        except Exception:
            continue
        if len(linked["body"]) > 200:
            art["body"] += f"\n\n[링크된 기사: {linked['title']}]\n{u}\n{linked['body']}"
            art["images"] += linked["images"]
            break
    return art


X_RE = re.compile(r"^https?://(?:www\.|mobile\.)?(?:x|twitter|fxtwitter|vxtwitter|fixupx)\.com/([A-Za-z0-9_]+)/status/(\d+)")


def _fx_tweet(user: str, sid: str, get_json) -> dict:
    """fxtwitter: 직접 → 경로 바꿔서 → 리더 서비스(r.jina.ai, 다른 IP) 경유 순으로 시도."""
    import json
    import time
    last = None
    for u in (f"https://api.fxtwitter.com/{user}/status/{sid}", f"https://api.fxtwitter.com/status/{sid}"):
        try:
            return get_json(u).json()["tweet"]
        except Exception as e:
            last = e
            time.sleep(2)
    for _ in range(2):
        try:
            r = requests.get(f"https://r.jina.ai/https://api.fxtwitter.com/status/{sid}",
                             headers={**UA, "X-Return-Format": "text"}, timeout=60)
            r.raise_for_status()
            return json.loads(r.text[r.text.find("{"):r.text.rfind("}") + 1])["tweet"]
        except Exception as e:
            last = e
            time.sleep(3)
    raise last


def fetch_x(url: str, max_images: int = 8) -> dict:
    """X(트위터) 글 → 본문 + 사진 + 영상 주소. 공개 미러 API(fxtwitter, 실패 시 vxtwitter) 사용."""
    user, sid = X_RE.match(url).groups()
    text, author, photos, videos = "", user, [], []

    def get_json(u):
        import time
        for attempt in range(3):
            try:
                r = requests.get(u, headers=UA, timeout=30)
                r.raise_for_status()
                return r
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(3)

    try:
        t = _fx_tweet(user, sid, get_json)
        text, author = t.get("text", ""), (t.get("author") or {}).get("name") or user
        for m in (t.get("media") or {}).get("all", []):
            if m.get("type") in ("video", "gif"):
                mp4 = [v for v in (m.get("variants") or m.get("formats") or [])
                       if ".mp4" in (v.get("url") or "") and v.get("bitrate")]
                mp4.sort(key=lambda v: v["bitrate"], reverse=True)
                # 720p 우선(용량 절반, 카드·릴스엔 충분) → 원본 → 저화질 순으로 시도
                mid = [v["url"] for v in mp4 if v["bitrate"] <= 2_500_000]
                urls = mid[:1] + [m["url"]] + mid[1:2]
                videos.append({"url": urls[0], "urls": urls, "duration": m.get("duration") or 0,
                               "width": m.get("width"), "height": m.get("height")})
            elif m.get("type") == "photo":
                photos.append(m["url"])
        q = t.get("quote") or {}
        if q.get("text"):
            text += f"\n\n[인용된 글 @{(q.get('author') or {}).get('screen_name', '')}]\n{q['text']}"
    except Exception:
        try:
            t = get_json(f"https://api.vxtwitter.com/{user}/status/{sid}").json()
        except Exception as e:
            raise RuntimeError(f"X 글을 불러오지 못했어요({type(e).__name__})") from e
        text, author = t.get("text", ""), t.get("user_name") or user
        for m in t.get("media_extended") or []:
            if m.get("type") in ("video", "gif"):
                videos.append({"url": m["url"], "duration": (m.get("duration_millis") or 0) / 1000})
            elif m.get("type") == "image":
                photos.append(m["url"])
    images = [im for im in (download_image(u) for u in photos[:max_images]) if im is not None]
    art = {"url": url, "title": text.strip().split("\n")[0][:80] or author,
           "body": f"[X(트위터) @{user} / {author}]\n{text.strip()}", "images": images, "videos": videos}
    return merge_linked_article(art, [u for u in URL_IN_TEXT.findall(text) if "t.co/" not in u])


YT_RE = re.compile(r"^https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?|shorts/|live/)|youtu\.be/)")
YT_MAX_SEC = 1800  # 30분 넘는 영상은 앞 30분만 받는다


class YoutubeBlocked(RuntimeError):
    pass


def _yt_opts(client: list | None = None) -> dict:
    """서버(해외 데이터센터) IP 는 유튜브가 자주 막는다. 비밀값이 있으면 쿠키·프록시를 쓴다.
    YT_COOKIES: 브라우저에서 내보낸 cookies.txt 내용, YT_PROXY: http://user:pass@host:port"""
    import os
    import tempfile
    o = {"quiet": True, "no_warnings": True, "noplaylist": True}
    if client:
        o["extractor_args"] = {"youtube": {"player_client": client}}
    if os.environ.get("YT_PROXY"):
        o["proxy"] = os.environ["YT_PROXY"]
    ck = os.environ.get("YT_COOKIES", "").strip()
    if ck:
        p = os.path.join(tempfile.gettempdir(), "yt_cookies.txt")
        if not os.path.isfile(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write(ck + "\n")
        o["cookiefile"] = p
    return o


_YT_CLIENTS = [None, ["android_vr"], ["tv_simply"], ["mweb"]]


def _yt_try(fn):
    """접속 방식을 바꿔 가며 시도. 전부 막히면 YoutubeBlocked."""
    last = None
    for c in _YT_CLIENTS:
        try:
            return fn(c)
        except Exception as e:
            last = e
            print(f"유튜브 {c or 'default'} 실패: {str(e)[:120]}")
    msg = str(last)
    if any(k in msg for k in ("isn't available", "not a bot", "Sign in", "unavailable", "reloaded")):
        raise YoutubeBlocked("유튜브가 이 서버(GitHub)의 접속을 막았어요.")
    raise last


def fetch_youtube(url: str) -> dict:
    """유튜브: 제목·설명·채널을 글로, 영상은 나중에 download_youtube 로 받는다."""
    import yt_dlp

    def info(c):
        with yt_dlp.YoutubeDL(_yt_opts(c)) as y:
            return y.extract_info(url, download=False)
    d = _yt_try(info)
    date = d.get("upload_date") or ""
    date = f"{date[:4]}.{date[4:6]}.{date[6:]}" if len(date) == 8 else ""
    body = (f"[유튜브 영상] 채널: {d.get('channel') or d.get('uploader') or ''}  올린 날: {date}  "
            f"길이: {int(d.get('duration') or 0)}초  조회수: {d.get('view_count') or ''}\n\n"
            f"{d.get('title') or ''}\n\n{(d.get('description') or '')[:3000]}")
    return {"url": url, "title": d.get("title") or "", "body": body, "images": [],
            "videos": [{"url": url, "urls": [url], "youtube": True, "duration": d.get("duration") or 0,
                        "width": d.get("width"), "height": d.get("height")}]}


def _json3_lines(path: str) -> list[str]:
    import json
    with open(path, encoding="utf-8") as f:
        ev = json.load(f).get("events") or []
    out = []
    for e in ev:
        t = "".join(s.get("utf8", "") for s in e.get("segs") or []).replace("\n", " ").strip()
        if not t:
            continue
        a = e.get("tStartMs", 0) / 1000
        out.append(f"[{a:.1f}-{a + e.get('dDurationMs', 0) / 1000:.1f}] {t}")
    return out


def download_youtube(url: str, dest: str, transcript: str | None = None, duration: float = 0) -> str:
    """720p 이하 mp4 로 받는다(30분 초과면 앞 30분). 한국어 자막이 있으면 받아쓰기 파일로 저장."""
    import glob
    import os
    import yt_dlp
    from yt_dlp.utils import download_range_func
    base = dest[:-4]
    opts = {"outtmpl": base + ".%(ext)s",
            "format": "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/bv*[height<=720]+ba/b",
            "merge_output_format": "mp4", "retries": 5, "fragment_retries": 5, "concurrent_fragment_downloads": 4,
            "noprogress": True}
    if duration > YT_MAX_SEC:  # 긴 영상만 앞부분만 받기(이 방식은 느림)
        opts["download_ranges"] = download_range_func(None, [(0, YT_MAX_SEC)])
    if transcript:
        opts.update({"writesubtitles": True, "writeautomaticsub": True, "subtitleslangs": ["ko", "ko-orig"],
                     "subtitlesformat": "json3"})
    def dl(c):
        with yt_dlp.YoutubeDL({**_yt_opts(c), **opts}) as y:
            y.download([url])
    _yt_try(dl)
    if not os.path.isfile(dest):
        raise RuntimeError("유튜브 영상을 받지 못했어요.")
    subs = sorted(glob.glob(base + ".*.json3"))
    if transcript and subs:
        try:
            lines = _json3_lines(subs[0])
            if lines:
                os.makedirs(os.path.dirname(transcript), exist_ok=True)
                with open(transcript, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
        except Exception as e:
            print(f"자막 변환 실패: {e}")
    for s in subs:
        os.remove(s)
    return dest


def download_video(u: str, dest: str, max_mb: int = 400, tries: int = 6) -> str:
    """연결이 끊겨도 받은 데까지 이어받기(Range)로 다시 시도한다."""
    import time
    done, err = 0, None
    open(dest, "wb").close()
    for attempt in range(tries):
        try:
            h = dict(UA, **({"Range": f"bytes={done}-"} if done else {}))
            with requests.get(u, headers=h, timeout=60, stream=True) as r:
                r.raise_for_status()
                if done and r.status_code != 206:  # 이어받기 미지원 → 처음부터
                    done = 0
                    open(dest, "wb").close()
                with open(dest, "ab") as f:
                    for chunk in r.iter_content(1 << 20):
                        done += len(chunk)
                        if done > max_mb << 20:
                            raise ValueError("영상이 너무 커요(400MB 초과)")
                        f.write(chunk)
            return dest
        except ValueError:
            raise
        except Exception as e:
            err = e
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"영상 내려받기 실패({type(err).__name__})")


def fetch_any(url: str) -> dict:
    if TG_RE.match(url) or re.match(r"^https?://t\.me/c/", url):
        return fetch_telegram_post(url)
    if X_RE.match(url):
        return fetch_x(url)
    if YT_RE.match(url):
        return fetch_youtube(url)
    return fetch_article(url)


def _get_html(url: str) -> str:
    """직접 접속 → 실패(해외 서버 IP 차단 등)하면 리더 서비스(r.jina.ai)를 거쳐 같은 HTML을 받는다."""
    err = None
    for _ in range(2):
        try:
            r = requests.get(url, headers=UA, timeout=20)
            r.raise_for_status()
            r.encoding = r.apparent_encoding or r.encoding
            if len(r.text) > 2000:
                return r.text
        except Exception as e:
            err = e
    try:
        r = requests.get("https://r.jina.ai/" + url, headers={"X-Return-Format": "html"}, timeout=60)
        r.raise_for_status()
        r.encoding = "utf-8"
        return r.text
    except Exception as e:
        raise RuntimeError(f"기사 페이지를 열 수 없어요 ({type(err or e).__name__}). 본문을 붙여 보내 주세요.") from e


def fetch_article(url: str, max_images: int = 12) -> dict:
    soup = BeautifulSoup(_get_html(url), "html.parser")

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
        key = u.split("?")[0]
        if key in seen or len(images) >= max_images:
            continue
        seen.add(key)
        im = download_image(u, referer=url)
        if im is not None:
            images.append(im)
    return {"url": url, "title": title, "body": body[:20000], "images": images}


def download_image(u: str, referer: str = "") -> Image.Image | None:
    try:
        h = dict(UA, Referer=referer) if referer else UA
        r = requests.get(u, headers=h, timeout=15)
        r.raise_for_status()
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        if max(im.size) < MIN_LONG or min(im.size) < MIN_SHORT:
            return None
        return im
    except Exception:
        return None
