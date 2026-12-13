"""1단계: 텔레그램에서 새 요청을 받아 work/<job>/ 에 기사 본문·사진을 준비한다.

메시지 규칙
  링크                       → 기본 스타일(DEFAULT_STYLE)
  /story 링크, /photo 링크    → 스타일 지정
  링크 뒤 텍스트              → 추가 요청 (예: "8장으로, 투자자 관점")
  사진(+캡션에 링크)          → 보낸 사진을 우선 사용. 사진 여러 장 보낸 뒤 링크를 보내도 됨(같은 실행 안에서)
  링크 없이 300자 이상 본문    → 본문으로 제작
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tg  # noqa: E402
from cardnews.scrape import fetch_article  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
URL_RE = re.compile(r"https?://\S+")
ALLOWED = {int(x) for x in os.environ.get("ALLOWED_CHAT_IDS", "").replace(" ", "").split(",") if x}
DEFAULT_STYLE = os.environ.get("DEFAULT_STYLE") or "story"


def set_output(key, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")
    print(f"{key}={value}")


def parse(text: str) -> tuple[str, str | None, str, str]:
    style = DEFAULT_STYLE
    t = text.strip()
    m = re.match(r"^/(story|photo)\b\s*", t)
    if m:
        style, t = m.group(1), t[m.end():]
    u = URL_RE.search(t)
    url = u.group(0) if u else None
    rest = URL_RE.sub("", t).strip() if url else t
    return style, url, rest, t


def main():
    me = tg._call("getMe")
    print(f"봇: @{me.get('username')}")
    hook = tg._call("getWebhookInfo")
    if hook.get("url"):
        print("웹훅이 설정돼 있어 getUpdates 가 비어 있습니다 → 웹훅 해제")
        tg._call("deleteWebhook")
    updates = tg.get_updates()
    print(f"받은 메시지 {len(updates)}개, 허용 채팅 ID {len(ALLOWED)}개 설정됨")
    if not updates:
        set_output("has_jobs", "false")
        return
    os.makedirs(WORK, exist_ok=True)

    pending_photos: dict[int, list[str]] = {}
    jobs = []
    for up in updates:
        msg = up.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        if chat is None:
            continue
        if ALLOWED and chat not in ALLOWED:
            print("허용 목록에 없는 채팅의 메시지 1개 무시 (ALLOWED_CHAT_IDS 확인)")
            continue
        text = msg.get("text") or msg.get("caption") or ""
        if text.strip() == "/start":
            tg.send_message(chat, f"채팅 ID: {chat}\n기사 링크를 보내면 카드뉴스·릴스를 만들어 드려요.\n"
                                  "/story 링크 — 흰 배경 스토리형\n/photo 링크 — 풀사진 브리핑형")
            continue
        if msg.get("photo"):
            pending_photos.setdefault(chat, []).append(msg["photo"][-1]["file_id"])
        elif (msg.get("document") or {}).get("mime_type", "").startswith("image/"):
            pending_photos.setdefault(chat, []).append(msg["document"]["file_id"])
        if not text.strip():
            continue
        style, url, note, full = parse(text)
        if not url and len(full) < 300:
            tg.send_message(chat, "기사 링크나 300자 이상의 본문을 보내 주세요.")
            continue
        jobs.append({"id": f"{up['update_id']}", "chat_id": chat, "style": style, "url": url,
                     "note": note if url else "", "text": None if url else full,
                     "photos": pending_photos.pop(chat, [])})

    tg.ack(updates[-1]["update_id"])
    for chat, ph in pending_photos.items():
        tg.send_message(chat, f"사진 {len(ph)}장만 받았어요. 사진과 링크를 같이(캡션에 링크) 보내 주세요.")

    ready = 0
    for job in jobs:
        d = os.path.join(WORK, job["id"])
        img_dir = os.path.join(d, "source_images")
        os.makedirs(img_dir, exist_ok=True)
        try:
            n = 0
            for fid in job["photos"]:
                tg.download_file(fid, os.path.join(img_dir, f"{n:02d}.jpg")); n += 1
            if job["url"]:
                art = fetch_article(job["url"])
            else:
                lines = job["text"].splitlines()
                art = {"url": "", "title": lines[0][:80], "body": job["text"], "images": []}
            for im in art["images"]:
                im.save(os.path.join(img_dir, f"{n:02d}.jpg"), quality=90); n += 1
            if len(art["body"]) < 150:
                raise ValueError("기사 본문을 가져오지 못했어요. 본문을 통째로 붙여 보내 주세요.")
            with open(os.path.join(d, "article.md"), "w", encoding="utf-8") as f:
                f.write(f"# {art['title']}\n\nURL: {art['url']}\n\n{art['body']}\n")
            with open(os.path.join(d, "job.json"), "w", encoding="utf-8") as f:
                json.dump(job, f, ensure_ascii=False, indent=2)
            tg.send_message(job["chat_id"], f"접수했어요 ({job['style']}, 이미지 {n}장). 원고 쓰는 중…")
            ready += 1
        except Exception as e:
            tg.send_message(job["chat_id"], f"준비 실패: {e}")
    set_output("has_jobs", "true" if ready else "false")


if __name__ == "__main__":
    main()
