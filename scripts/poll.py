"""1단계: 텔레그램에서 새 요청을 받아 work/<job>/ 에 기사 본문·사진을 준비한다.

메시지 규칙
  링크                       → 기본 스타일(DEFAULT_STYLE)
  /story 링크, /photo 링크    → 스타일 지정
  링크 뒤 텍스트              → 이 글의 방향(내가 원하는 내용·관점). 원고가 반드시 이걸 따른다
  "제목: …" 줄                → 표지·릴스 제목을 이 문구 그대로
  결과물 받은 뒤 링크 없는 말   → 방금 결과물 수정 요청 (예: "제목 바꿔줘", "자막 더 짧게")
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
from cardnews.scrape import download_video, download_youtube, fetch_any, merge_linked_article  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
DONE = os.path.join(ROOT, "done")  # finish.py 가 채팅별 마지막 결과물을 남겨 둠
URL_RE = re.compile(r"https?://\S+")
ALLOWED = {int(x) for x in re.findall(r"-?\d{5,}", os.environ.get("ALLOWED_CHAT_IDS", ""))}
# 앞에 붙이는 말 → 형식.  카드뉴스(여러 장) / 표지(한 장+게시글) / 릴스(영상) / photo(숨김: 풀사진 브리핑)
ALIAS = {"card": "story", "story": "story", "카드": "story", "카드뉴스": "story",
         "cover": "one", "one": "one", "표지": "one",
         "reel": "reel", "릴스": "reel", "photo": "photo"}
TITLE_RE = re.compile(r"^\s*(?:제목|타이틀|title)\s*[:：]\s*(.+?)\s*$", re.I | re.M)
ALIAS_KO = {"one": "표지 한 장", "reel": "릴스", "story": "카드뉴스", "photo": "photo"}
CMD_RE = re.compile(r"^/?(카드뉴스|카드|표지|릴스|card|story|cover|one|reel|photo)(?=\s|$)\s*", re.I)
DEFAULT_STYLE = os.environ.get("DEFAULT_STYLE") or "story"
# 짧은 말 속 형식 지시 ("한장짜리로 ㄱㄱ", "릴스로", "카드뉴스로 해줘")
_HEAD = r"(?:이거|이걸|이건|요거|그냥|이것도|얘)?\s*"
_TAIL = r"\s*(?:으로|로)?\s*(?:만|만들어\s*줘|만들어|해\s*줘|해|가자|ㄱ+|ㅇㅇ|부탁(?:해)?|요|줘|주세요|ㄱㄱ)*\s*[.!~ㅋ]*\s*"
HINTS = [("one", re.compile(_HEAD + r"(?:한\s*장(?:\s*짜리)?|표지(?:\s*한\s*장)?(?:\s*만)?|one|cover)" + _TAIL, re.I)),
         ("reel", re.compile(_HEAD + r"(?:릴스|reel)" + _TAIL, re.I)),
         ("story", re.compile(_HEAD + r"(?:카드\s*뉴스|카드|card|story)" + _TAIL, re.I))]
PENDING = os.path.join(ROOT, "pending_style.json")  # 전달 글보다 먼저 온 형식 지시(2분 유효)


def style_hint(text: str) -> str | None:
    t = text.strip()
    if not t or len(t) > 40 or URL_RE.search(t):
        return None
    for style, rx in HINTS:
        if rx.fullmatch(t):
            return style
    return None


def _pending(chat, style=None):
    """style 을 주면 저장, 안 주면 꺼내고 지움."""
    import time
    try:
        with open(PENDING, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    if style:
        data[str(chat)] = [style, time.time()]
        with open(PENDING, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return None
    v = data.pop(str(chat), None)
    with open(PENDING, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return v[0] if v and time.time() - v[1] < 120 else None
HELP = ("링크(기사·X·유튜브·텔레그램)나 본문을 보내 주세요. 앞에 한 단어를 붙이면 형식이 바뀌어요.\n\n"
        "링크만 → 자동 (영상 있으면 릴스 세트, 없으면 카드뉴스)\n"
        "카드 링크 → 카드뉴스 여러 장 (영상 링크면 장면 캡처 + 자막 카드)\n"
        "표지 링크 → 표지 한 장 + 게시글\n"
        "릴스 링크 → 표지 + 영상 카드 + 릴스 + 릴스 커버 (영상 있는 링크)\n\n"
        "링크 아래에 원하는 내용을 쓰면 그 방향대로 만들어요.\n"
        "\"제목: …\" 줄을 넣으면 표지·릴스 제목을 그 문구 그대로 써요.\n\n"
        "결과물을 받은 뒤 링크 없이 말로 보내면 그걸 고쳐서 다시 보내요. (예: 제목 바꿔줘 / 자막 더 짧게 / 영상 30초부터)")


def set_output(key, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")
    print(f"{key}={value}")


def parse(text: str) -> tuple[str, str | None, str, str]:
    style = DEFAULT_STYLE
    t = text.strip()
    m = CMD_RE.match(t)
    if m:
        style, t = ALIAS[m.group(1).lower()], t[m.end():]
    u = URL_RE.search(t)
    url = u.group(0) if u else None
    rest = URL_RE.sub("", t).strip() if url else t
    return style, url, rest, t


TITLE_CMD_RE = re.compile(r"제목")
STYLE_WORD = [("reel", re.compile(r"릴스|reel", re.I)), ("one", re.compile(r"한\s*장|표지")),
              ("story", re.compile(r"카드"))]


def parse_note(note: str) -> tuple[str, str, str | None]:
    """링크 아래 글에서 "이걸로 제목 ㄱㄱ 릴스" 같은 지시 줄을 찾아
    (제목, 남은 글, 형식)을 돌려준다. 제목 = 지시 줄 바로 윗줄(없으면 아랫줄)."""
    # 빈 줄로 나뉜 문단 단위. 지시 줄이 따로 문단이 아니어도(같은 문단 마지막 줄) 처리
    paras = [[ln.strip() for ln in p.splitlines() if ln.strip()] for p in re.split(r"\n\s*\n", note)]
    paras = [p for p in paras if p]
    title, style, out = "", None, []
    for pi, p in enumerate(paras):
        keep = []
        for ln in p:
            is_cmd = len(ln) <= 30 and (TITLE_CMD_RE.search(ln) or style_hint(ln))
            if not is_cmd:
                keep.append(ln)
                continue
            for st, rx in STYLE_WORD:
                if rx.search(ln):
                    style = st
                    break
            if TITLE_CMD_RE.search(ln) and not title:
                # 같은 문단 윗줄들 → 없으면 앞 문단 → 없으면 다음 문단
                cand = keep or (out[-1] if out else []) or (paras[pi + 1] if pi + 1 < len(paras) else [])
                if cand and len(" ".join(cand)) <= 45:
                    title = " ".join(cand)
                    if cand is keep:
                        keep = []
                    elif out and cand is out[-1]:
                        out.pop()
        if keep:
            out.append(keep)
    rest = "\n\n".join("\n".join(p) for p in out)
    if title and rest.replace("\n", " ").strip() == title:
        rest = ""
    return title, rest, style


def _photo_id(msg: dict) -> str | None:
    if msg.get("photo"):
        return msg["photo"][-1]["file_id"]
    doc = msg.get("document") or {}
    if doc.get("mime_type", "").startswith("image/"):
        return doc["file_id"]
    if msg.get("video") and msg["video"].get("thumbnail"):
        return msg["video"]["thumbnail"]["file_id"]
    return None


def _video_id(msg: dict) -> dict | None:
    """텔레그램에 직접 올린 영상(전달 글 포함). 봇이 받을 수 있는 건 20MB까지."""
    v = msg.get("video") or msg.get("animation")
    doc = msg.get("document") or {}
    if not v and doc.get("mime_type", "").startswith("video/"):
        v = doc
    if not v:
        return None
    return {"file_id": v["file_id"], "size": v.get("file_size") or 0}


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
            if not it.get("tg_video"):
                it["tg_video"] = _video_id(msg)
            if text:
                it["text"] = (it["text"] + "\n" + text).strip()
            it["links"] += _links(msg)
            continue
        rep = msg.get("reply_to_message") or {}
        rdoc = rep.get("document") or rep.get("video") or {}
        origin_user = (msg.get("forward_origin") or {}).get("sender_user") or msg.get("forward_from") or {}
        mdoc = msg.get("document") or msg.get("video") or {}
        it = {"update_id": up["update_id"], "chat": chat, "text": text, "photos": [pid] if pid else [],
              "reply_mid": rep.get("message_id"), "reply_file": rdoc.get("file_unique_id", ""),
              "bot_forward": mdoc.get("file_unique_id", "") if origin_user.get("is_bot") else None,
              "links": _links(msg), "forwarded": bool(msg.get("forward_origin") or msg.get("forward_date")),
              "self_forward": bool(origin_user.get("id")) and origin_user.get("id") == (msg.get("from") or {}).get("id"),
              "source": _source(msg), "tg_video": _video_id(msg)}
        items.append(it)
        if gid:
            groups[(chat, gid)] = it
    return items


def _index(chat) -> dict:
    try:
        with open(os.path.join(DONE, str(chat), "index.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"order": [], "msg": {}, "file": {}}


def find_target(chat, mid=None, fid="") -> str | None:
    """답장한 메시지·전달한 파일이 어떤 결과물인지. 못 찾으면 None."""
    idx = _index(chat)
    jid = idx["msg"].get(str(mid)) if mid else None
    jid = jid or (idx["file"].get(fid) if fid else None)
    return jid if jid and os.path.isdir(os.path.join(DONE, str(chat), "jobs", jid)) else None


def latest_job(chat) -> str | None:
    idx = _index(chat)
    for jid in reversed(idx["order"]):
        if os.path.isdir(os.path.join(DONE, str(chat), "jobs", jid)):
            return jid
    return None


TARGET = os.path.join(ROOT, "pending_target.json")  # 결과물을 전달해 "이거 고쳐" 할 때 (2분 유효)


def _pending_target(chat, jid=None):
    import time
    try:
        with open(TARGET, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    if jid:
        data[str(chat)] = [jid, time.time()]
        v = None
    else:
        v = data.pop(str(chat), None)
    with open(TARGET, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return v[0] if v and time.time() - v[1] < 120 else None


def prepare_revise(req: dict) -> int:
    """done/<chat> 의 마지막 결과물을 work/<id> 로 복사하고 수정 요청을 붙인다."""
    import shutil
    chat = req["chat_id"]
    target = req.get("target") or latest_job(chat)
    if not target:
        tg.send_message(chat, "고칠 결과물을 기억하고 있지 않아요. 링크나 글을 다시 보내 주세요.")
        return 0
    src, d = os.path.join(DONE, str(chat), "jobs", target), os.path.join(WORK, req["id"])
    try:
        shutil.copytree(src, d)
        with open(os.path.join(d, "job.json"), encoding="utf-8") as f:
            job = json.load(f)
        os.replace(os.path.join(d, "story.json"), os.path.join(d, "story_prev.json"))
        text = req["request"]
        title = ""
        tm = TITLE_RE.search(text)
        if tm:
            title = tm.group(1).strip()
        img_dir = os.path.join(d, "source_images")
        os.makedirs(img_dir, exist_ok=True)
        n = len(os.listdir(img_dir))
        new_images = []
        for fid in req["photos"]:  # 수정하면서 새로 보낸 사진
            tg.download_file(fid, os.path.join(img_dir, f"{n:02d}.jpg"))
            new_images.append(n); n += 1
        history = job.get("history", []) + ([job["revise"]] if job.get("revise") else [])
        last = job.get("title") or job.get("last_title", "")  # 지금 결과물에 쓰인 사용자 제목
        job.update({"id": req["id"], "revise": text, "history": history, "title": title, "revise_of": target,
                    "last_title": title or last, "prev_title": last if title else "",
                    "new_images": new_images})
        with open(os.path.join(d, "job.json"), "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False, indent=2)
        tg.send_message(chat, "수정 요청 받았어요. 고치는 중… (2~4분)")
        return 1
    except Exception as e:
        import traceback
        traceback.print_exc()
        shutil.rmtree(d, ignore_errors=True)
        tg.send_message(chat, f"수정 준비 실패: {e}")
        return 0


def merge_forwards(jobs):
    """같이 전달한 글 여러 개(같은 채팅, 한 번에 도착)는 게시물 하나로 합친다."""
    out = []
    for j in jobs:
        prev = next((p for p in reversed(out) if p["chat_id"] == j["chat_id"]), None)
        if j["kind"] == "forward" and prev and prev["kind"] == "forward":
            if not prev.get("merged"):
                prev["text"] = f"[글 1 · 출처: {prev['source'] or '알 수 없음'}]\n{prev['text']}"
                prev["merged"] = 1
            prev["merged"] += 1
            prev["text"] += f"\n\n[글 {prev['merged']} · 출처: {j['source'] or '알 수 없음'}]\n{j['text']}"
            prev["photos"] += j["photos"]
            prev["tg_video"] = prev.get("tg_video") or j.get("tg_video")
            prev["links"] += j["links"]
            if j["source"] and j["source"] not in prev["source"]:
                prev["source"] = ", ".join(x for x in (prev["source"], j["source"]) if x)
            if j.get("explicit_style") and not prev.get("explicit_style"):
                prev["style"], prev["explicit_style"] = j["style"], True
            continue
        out.append(j)
    for j in out:
        if j.get("merged"):
            j["text"] = (f"(사용자가 글 {j['merged']}개를 한꺼번에 전달함 → 모두 합쳐 게시물 하나로 만들 것)\n\n" + j["text"])
    return out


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
        if text in ("/start", "/help", "도움말"):
            tg.send_message(chat, f"채팅 ID: {chat}\n\n{HELP}")
            continue
        photos = pending_photos.pop(chat, []) + it["photos"]

        if it["bot_forward"] is not None:  # 봇이 보낸 결과물을 다시 전달함 → "이걸 고쳐" 대상 지정
            jid = find_target(chat, fid=it["bot_forward"])
            if not jid:
                tg.send_message(chat, "전달한 결과물을 기억하고 있지 않아요(오래됐거나 봇이 다시 켜졌어요). 링크를 다시 보내 주세요.")
                continue
            waiting = [j for j in jobs if j["chat_id"] == chat and j["kind"] == "revise" and not j.get("target")]
            if waiting:
                for j in waiting:
                    j["target"] = jid
            elif text:  # 전달하면서 덧붙인 말이 있으면 그게 수정 요청
                jobs.append({"id": str(it["update_id"]), "chat_id": chat, "kind": "revise", "request": text,
                             "photos": [], "target": jid})
            else:
                _pending_target(chat, jid)
                tg.send_message(chat, "이 결과물을 고칠게요. 어떻게 고칠지 말해 주세요.")
            continue
        # 내가 쓴 메시지를 전달했거나, 링크 + 짧은 말뿐이면 직접 보낸 것과 똑같이 처리
        as_typed = it["self_forward"] or (URL_RE.search(text) and len(URL_RE.sub("", text).strip()) < 200)
        if it["forwarded"] and not as_typed:  # 다른 채널·사람 글을 봇에게 전달한 경우: 글 자체가 원재료
            if len(text) < 40 and not photos and not it.get("tg_video"):
                tg.send_message(chat, "전달한 글이 너무 짧아요. 원문 링크를 보내 주세요.")
                continue
            st = _pending(chat)
            jobs.append({"id": str(it["update_id"]), "chat_id": chat, "style": st or DEFAULT_STYLE, "kind": "forward",
                         "explicit_style": bool(st),
                         "url": None, "note": "", "text": text, "source": it["source"],
                         "links": it["links"], "photos": photos, "tg_video": it.get("tg_video")})
            continue

        if not text:
            pending_photos[chat] = photos  # 사진만 온 경우 다음 메시지를 기다림
            continue
        style, url, note, full = parse(text)
        if not url and full == "" and CMD_RE.match(text.strip()):
            last = next((j for j in reversed(jobs) if j["chat_id"] == chat), None)
            if last:  # 전달 직후 "/photo" 만 보내면 직전 전달 글의 스타일 변경
                last["style"], last["explicit_style"] = style, True
            else:  # "릴스" 를 먼저 보내고 글을 전달하는 경우: 다음 글에 적용
                _pending(chat, style)
                tg.send_message(chat, f"형식 확인: {ALIAS_KO.get(style, style)}. 이제 글을 전달하거나 링크를 보내 주세요.")
            continue
        revise_words = re.search(r"바꿔|바꾸|교체|수정|고쳐", full)
        if not url and photos and not it["reply_mid"] and not (revise_words and latest_job(chat)):
            # 사진 + 짧은 글(링크 없음) → 새 작업. 사진이 재료, 글은 제목·내용 메모
            t2, rest, st = parse_note(full)
            jobs.append({"id": str(it["update_id"]), "chat_id": chat, "style": st or style, "kind": "text",
                         "url": None, "note": "", "title": t2, "text": rest or full or t2, "source": "",
                         "links": it["links"], "photos": photos, "tg_video": it.get("tg_video"),
                         "explicit_style": bool(st) or bool(CMD_RE.match(text.strip()))})
            continue
        hint = style_hint(text) if not url else None
        if hint:  # 형식 지시만 온 경우: 같은 배치의 직전 글에 적용, 없으면 다음에 올 글에 적용
            last = next((j for j in reversed(jobs) if j["chat_id"] == chat and j["kind"] in ("forward", "url", "text")), None)
            if last:
                last["style"], last["explicit_style"] = hint, True
            else:
                _pending(chat, hint)
                tg.send_message(chat, f"형식 확인: {ALIAS_KO[hint]}. 이제 글을 전달하거나 링크를 보내 주세요.")
            continue
        if not url and len(full) < 300:
            target = find_target(chat, it["reply_mid"], it["reply_file"]) or _pending_target(chat)
            if it["reply_mid"] and not target:
                tg.send_message(chat, "답장한 결과물을 기억하고 있지 않아요(오래됐거나 봇이 다시 켜졌어요). 링크를 다시 보내 주세요.")
                continue
            if target or latest_job(chat):  # 결과물 고치기 (답장·전달한 것, 없으면 가장 최근 것)
                jobs.append({"id": str(it["update_id"]), "chat_id": chat, "kind": "revise",
                             "request": text, "photos": photos, "target": target})
            else:
                tg.send_message(chat, "고칠 결과물을 기억하고 있지 않아요(예전 결과물이거나 봇이 다시 켜졌어요).\n"
                                      "링크나 글을 다시 보내 주세요. 원하는 제목은 \"제목: …\" 줄로 같이 보내면 돼요.\n\n" + HELP)
            continue
        title = ""
        explicit = bool(CMD_RE.match(text.strip()))
        tm = TITLE_RE.search(note) if url else None
        if tm:  # "제목: …" 줄은 그대로 제목으로 쓴다
            title, note = tm.group(1).strip(), (note[:tm.start()] + note[tm.end():]).strip()
        elif url:
            title, note, st = parse_note(note)
            if st and not explicit:
                style, explicit = st, True
        if not CMD_RE.match(text.strip()):
            st = _pending(chat)
            if st:
                style = st
        jobs.append({"id": str(it["update_id"]), "chat_id": chat, "style": style, "title": title,
                     "kind": "url" if url else "text", "url": url, "note": note if url else "",
                     "text": None if url else full, "source": "", "links": it["links"], "photos": photos, "tg_video": it.get("tg_video"),
                     "explicit_style": explicit or style != DEFAULT_STYLE})

    jobs = merge_forwards(jobs)
    tg.ack(updates[-1]["update_id"])
    for chat, ph in pending_photos.items():
        if ph:
            tg.send_message(chat, f"사진 {len(ph)}장만 받았어요. 사진과 링크를 같이(캡션에 링크) 보내 주세요.")

    ready = 0
    for job in jobs:
        if job["kind"] == "revise":
            ready += prepare_revise(job)
            continue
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
                min_len = 40 if ("t.me/" in job["url"] or "/status/" in job["url"] or art.get("videos")) else 150
            else:
                body = job["text"]
                if job["kind"] == "forward":
                    body = f"[전달된 글 출처: {job['source'] or '알 수 없음'}]\n{body}"
                first = next((l for l in (job["text"] or "").splitlines() if l.strip() and l[0] not in "(["), "")
                art = {"url": "", "title": first[:80] or job["source"],
                       "body": body, "images": []}
                art = merge_linked_article(art, job["links"] + URL_RE.findall(job["text"] or ""))
                min_len = 40
            for im in art["images"]:
                im.save(os.path.join(img_dir, f"{n:02d}.jpg"), quality=90); n += 1
            vids = art.get("videos") or []
            stage = "영상 내려받기"
            tv = job.get("tg_video")
            if not vids and tv:  # 텔레그램에 직접 올라온 영상(전달 글 영상 포함)
                try:
                    if tv["size"] and tv["size"] > 20 * 1024 * 1024:
                        raise ValueError("20MB 초과")
                    tg.download_file(tv["file_id"], os.path.join(d, "source.mp4"))
                    vids = [{"tg": True}]
                except Exception as e:
                    print("텔레그램 영상 받기 실패:", e)
                    big = "20MB가 넘어서 " if "20MB" in str(e) else ""
                    tg.send_message(job["chat_id"], f"영상을 {big}받지 못했어요. 원본 링크(X 등)를 보내 주면 영상으로 만들 수 있어요. 일단 사진으로 만들게요.")
            if vids:  # 영상이 있으면 내려받고, 스타일을 따로 안 정했으면 "표지 + 영상" 형식
                if vids[0].get("tg"):
                    pass
                elif vids[0].get("youtube"):
                    tg.send_message(job["chat_id"], "유튜브 영상 받는 중… (긴 영상은 몇 분 걸려요)")
                    download_youtube(vids[0]["url"], os.path.join(d, "source.mp4"),
                                     transcript=os.path.join(d, "video_frames", "transcript.txt"),
                                     duration=vids[0].get("duration") or 0)
                for i, vu in enumerate([] if vids[0].get("youtube") or vids[0].get("tg") else (vids[0].get("urls") or [vids[0]["url"]])):
                    try:
                        download_video(vu, os.path.join(d, "source.mp4"))
                        break
                    except Exception:
                        if i == len(vids[0].get("urls") or [1]) - 1:
                            raise
                if not job.get("explicit_style") or job["style"] == "reel":
                    job["style"] = "video"  # 표지 + 영상 카드 + 릴스
                elif job["style"] == "story":
                    job["style"] = "vcards"  # 영상 캡처 카드뉴스 (장면 + 그때 한 말 자막)
                elif n == 0:  # 카드뉴스·표지로 달라고 했는데 사진이 없으면 영상에서 장면을 뽑아 씀
                    from cardnews.video import frame_at, probe
                    dur = probe(os.path.join(d, "source.mp4"))["dur"] or 10
                    for frac in (0.15, 0.35, 0.55, 0.75):
                        fr = frame_at(os.path.join(d, "source.mp4"), dur * frac)
                        if fr.width > fr.height:
                            fr = fr.crop((0, 0, fr.width, int(fr.height * 0.8)))
                        fr.save(os.path.join(img_dir, f"{n:02d}.jpg"), quality=90); n += 1
            if job["style"] == "reel":  # 영상 없는 릴스 요청 → 표지 한 장 + 7초 릴스
                job["style"] = "one"
            if vids or job.get("note") or job.get("title") or n > 0:
                min_len = 1  # 영상이 있거나 내가 방향을 써 줬으면 글이 짧아도 충분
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
            if type(e).__name__ == "YoutubeBlocked":
                tg.send_message(job["chat_id"], "유튜브가 봇 서버(GitHub) 접속을 막아서 영상을 못 받았어요.\n"
                                "같은 영상이 X·인스타에 올라와 있으면 그 링크를 보내 주세요.")
            else:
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
