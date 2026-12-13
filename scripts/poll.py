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
from cardnews.scrape import download_video, fetch_any, merge_linked_article  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
URL_RE = re.compile(r"https?://\S+")
ALLOWED = {int(x) for x in re.findall(r"-?\d{5,}", os.environ.get("ALLOWED_CHAT_IDS", ""))}
ALIAS = {"card": "story", "reel": "one"}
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
    m = re.match(r"^/(story|photo|one|card|reel)\b\s*", t)
    if m:
        style, t = ALIAS.get(m.group(1), m.group(1)), t[m.end():]
    u = URL_RE.search(t)
    url = u.group(0) if u else None
    rest = URL_RE.sub("", t).strip() if url else t
    return style, url, rest, t


def _photo_id(msg: dict) -> str | None:
    if msg.get("photo"):
        return msg["photo"][-1]["file_id"]
    doc = msg.get("document") or {}
    if doc.get("mime_type", "").startswith("image/"):
        return doc["file_id"]
    if msg.get("video") and msg["video"].get("thumbnail"):
        return msg["video"]["thumbnail"]["file_id"]
    return None


def _links(msg: dict) -> list[str]:
    """숨은 링크(글자에 걸린 링크)까지 꺼낸다."""
    out = []
    for e in (msg.get("entities") or []) + (msg.get("caption_entities") or []):
        if e.get("type") == "text_link" and e.get("url"):
            out.append(e["url"])
    return out


def _source(msg: dict) -> str:
    o = msg.get("forward_origin") or {}
    chat = o.get("chat") or o.get("sender_chat") or msg.get("forward_from_chat") or {}
    user = o.get("sender_user") or msg.get("forward_from") or {}
    name = chat.get("title") or user.get("first_name") or o.get("sender_user_name") or ""
    if chat.get("username") and o.get("message_id"):
        name += f" (https://t.me/{chat['username']}/{o['message_id']})"
    return name


def collect_items(updates: list[dict]) -> list[dict]:
    """업데이트 → 처리 단위. 같은 앨범(media_group_id)은 하나로 합친다."""
    items, groups = [], {}
    for up in updates:
        msg = up.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        if chat is None:
            continue
        if ALLOWED and chat not in ALLOWED:
            print("허용 목록에 없는 채팅의 메시지 1개 무시 (ALLOWED_CHAT_IDS 확인)")
            continue
        text = msg.get("text") or msg.get("caption") or ""
        pid = _photo_id(msg)
        gid = msg.get("media_group_id")
        if gid and (chat, gid) in groups:
            it = groups[(chat, gid)]
            if pid:
                it["photos"].append(pid)
            if text:
                it["text"] = (it["text"] + "\n" + text).strip()
            it["links"] += _links(msg)
            continue
        it = {"update_id": up["update_id"], "chat": chat, "text": text, "photos": [pid] if pid else [],
              "links": _links(msg), "forwarded": bool(msg.get("forward_origin") or msg.get("forward_date")),
              "source": _source(msg)}
        items.append(it)
        if gid:
            groups[(chat, gid)] = it
    return items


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

    items = collect_items(updates)
    pending_photos: dict[int, list[str]] = {}
    jobs: list[dict] = []
    for it in items:
        chat, text = it["chat"], it["text"].strip()
        if text == "/start":
            tg.send_message(chat, f"채팅 ID: {chat}\n기사 링크·텔레그램 글 링크를 보내거나, 글을 그대로 전달하면 "
                                  "카드뉴스·릴스를 만들어 드려요.\n"
                                  "링크만 — 카드뉴스(여러 장)\n/reel 링크 — 릴스형(사진 한 장 + 제목)")
            continue
        photos = pending_photos.pop(chat, []) + it["photos"]

        if it["forwarded"]:  # 다른 채널·사람 글을 봇에게 전달한 경우: 글 자체가 원재료
            if len(text) < 40 and not photos:
                tg.send_message(chat, "전달한 글이 너무 짧아요. 원문 링크를 보내 주세요.")
                continue
            jobs.append({"id": str(it["update_id"]), "chat_id": chat, "style": DEFAULT_STYLE, "kind": "forward",
                         "url": None, "note": "", "text": text, "source": it["source"],
                         "links": it["links"], "photos": photos})
            continue

        if not text:
            pending_photos[chat] = photos  # 사진만 온 경우 다음 메시지를 기다림
            continue
        style, url, note, full = parse(text)
        if not url and full == "" and re.match(r"^/(story|photo|one|card|reel)$", text):
            last = next((j for j in reversed(jobs) if j["chat_id"] == chat), None)
            if last:  # 전달 직후 "/photo" 만 보내면 직전 전달 글의 스타일 변경
                last["style"] = style
            continue
        if not url and len(full) < 300:
            tg.send_message(chat, "기사 링크, 텔레그램 글 링크, 300자 이상의 본문, 또는 전달 메시지를 보내 주세요.")
            continue
        jobs.append({"id": str(it["update_id"]), "chat_id": chat, "style": style,
                     "kind": "url" if url else "text", "url": url, "note": note if url else "",
                     "text": None if url else full, "source": "", "links": it["links"], "photos": photos,
                     "explicit_style": text.strip().startswith("/")})

    tg.ack(updates[-1]["update_id"])
    for chat, ph in pending_photos.items():
        if ph:
            tg.send_message(chat, f"사진 {len(ph)}장만 받았어요. 사진과 링크를 같이(캡션에 링크) 보내 주세요.")

    ready = 0
    for job in jobs:
        d = os.path.join(WORK, job["id"])
        img_dir = os.path.join(d, "source_images")
        os.makedirs(img_dir, exist_ok=True)
        stage = "보낸 사진 받기"
        try:
            n = 0
            for fid in job["photos"]:
                tg.download_file(fid, os.path.join(img_dir, f"{n:02d}.jpg")); n += 1
            stage = "링크 읽기"
            if job["kind"] == "url":
                art = fetch_any(job["url"])
                min_len = 40 if ("t.me/" in job["url"] or "/status/" in job["url"]) else 150
            else:
                body = job["text"]
                if job["kind"] == "forward":
                    body = f"[전달된 글 출처: {job['source'] or '알 수 없음'}]\n{body}"
                art = {"url": "", "title": job["text"].splitlines()[0][:80] if job["text"] else job["source"],
                       "body": body, "images": []}
                art = merge_linked_article(art, job["links"] + URL_RE.findall(job["text"] or ""))
                min_len = 40
            for im in art["images"]:
                im.save(os.path.join(img_dir, f"{n:02d}.jpg"), quality=90); n += 1
            vids = art.get("videos") or []
            stage = "영상 내려받기"
            if vids:  # 영상이 있으면 내려받고, 스타일을 따로 안 정했으면 "표지 + 영상" 형식
                for i, vu in enumerate(vids[0].get("urls") or [vids[0]["url"]]):
                    try:
                        download_video(vu, os.path.join(d, "source.mp4"))
                        break
                    except Exception:
                        if i == len(vids[0].get("urls") or [1]) - 1:
                            raise
                if not job.get("explicit_style") or job["style"] == "one":
                    job["style"] = "video"
            if len(art["body"]) < min_len:
                raise ValueError("본문을 가져오지 못했어요. 글을 봇에게 전달하거나 본문을 붙여 보내 주세요.")
            with open(os.path.join(d, "article.md"), "w", encoding="utf-8") as f:
                f.write(f"# {art['title']}\n\nURL: {art['url']}\n\n{art['body']}\n")
            with open(os.path.join(d, "job.json"), "w", encoding="utf-8") as f:
                json.dump(job, f, ensure_ascii=False, indent=2)
            tg.send_message(job["chat_id"], f"접수했어요 ({job['style']}, 이미지 {n}장{', 영상 1개' if vids else ''}). 원고 쓰는 중…")
            ready += 1
        except Exception as e:
            import traceback
            traceback.print_exc()
            tg.send_message(job["chat_id"], f"준비 실패({stage}): {e}\n잠시 뒤 같은 링크를 다시 보내 보세요.")
    set_output("has_jobs", "true" if ready else "false")
    return ready


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # 실패 이유를 텔레그램으로 바로 알려 준다
        import traceback
        traceback.print_exc()
        for chat in ALLOWED:
            try:
                tg.send_message(chat, f"봇 오류(수집 단계): {type(e).__name__}: {e}")
            except Exception:
                pass
        set_output("has_jobs", "false")
        sys.exit(1)
