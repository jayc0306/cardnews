"""3단계: work/<job>/story.json → 카드 PNG + 릴스 MP4 렌더 → 텔레그램 전송."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tg  # noqa: E402
from cardnews import pipeline  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
DONE = os.path.join(ROOT, "done")  # 채팅별 마지막 결과물(텔레그램으로 이어서 고치기용)
CARD_KEYS = {"cover_headline", "cover_kicker", "cover_image_index", "cover_frame", "slides", "video_clip",
             "panels", "source_label"}
REEL_KEYS = {"reel_title", "reel_tag", "captions", "video_clip", "segments", "broll", "reel_hook", "thumb_title", "thumb_quote"}
REEL_COVER_KEYS = {"cover_headline", "cover_frame", "thumb_title", "thumb_quote"}


KEEP = 8  # 채팅별로 기억할 최근 결과물 수


def load_index(chat) -> dict:
    p = os.path.join(DONE, str(chat), "index.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"order": [], "msg": {}, "file": {}}


def remember(d: str, chat, job: dict) -> None:
    """결과물을 done/<chat>/jobs/<id> 에 남기고, 보낸 메시지·파일 번호 → 결과물 id 를 기록한다.
    수정본이면 원래 결과물을 대신한다(원래 메시지에 답장해도 최신 수정본을 고침)."""
    root = os.path.join(DONE, str(chat))
    if os.path.isfile(os.path.join(root, "story.json")):  # 예전 방식(한 개만 기억)으로 남은 것 정리
        shutil.rmtree(root, ignore_errors=True)
    jid, old = job["id"], job.get("revise_of")
    dest = os.path.join(root, "jobs", jid)
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(d, dest, ignore=shutil.ignore_patterns("story_prev.json", "candidates", "candidates.json",
                                                            "picks.json", "web_images.json"))
    idx = load_index(chat)
    if old and old != jid:
        shutil.rmtree(os.path.join(root, "jobs", old), ignore_errors=True)
        for k in ("msg", "file"):
            idx[k] = {m: (jid if v == old else v) for m, v in idx[k].items()}
    idx["order"] = [x for x in idx["order"] if x not in (jid, old)] + [jid]
    for s in tg.SENT:
        idx["msg"][str(s["message_id"])] = jid
        if s.get("file_unique_id"):
            idx["file"][s["file_unique_id"]] = jid
    while len(idx["order"]) > KEEP:
        gone = idx["order"].pop(0)
        shutil.rmtree(os.path.join(root, "jobs", gone), ignore_errors=True)
        for k in ("msg", "file"):
            idx[k] = {m: v for m, v in idx[k].items() if v != gone}
    with open(os.path.join(root, "index.json"), "w", encoding="utf-8") as f:
        json.dump(idx, f)
REQUIRED = {"cover_headline", "slides", "caption", "hashtags"}


def apply_picks(d: str, story: dict) -> list[str]:
    """picks.json(Claude가 고른 검색 사진)을 source_images 뒤에 붙이고 해당 장의 image_index 로 넣는다.
    사진 출처 표기 목록을 돌려준다."""
    pp, cp = os.path.join(d, "picks.json"), os.path.join(d, "candidates.json")
    if not (os.path.isfile(pp) and os.path.isfile(cp)):
        return []
    with open(pp, encoding="utf-8") as f:
        picks = json.load(f)
    with open(cp, encoding="utf-8") as f:
        meta = json.load(f)
    img_dir = os.path.join(d, "source_images")
    os.makedirs(img_dir, exist_ok=True)
    n = len(os.listdir(img_dir))
    credits = []
    for slot, name in picks.items():
        src = os.path.join(d, "candidates", os.path.basename(name or ""))
        if not name or name not in meta or not os.path.isfile(src):
            continue
        if slot == "cover":
            story["cover_image_index"] = n
        elif slot.startswith("s") and slot[1:].isdigit() and 1 <= int(slot[1:]) <= len(story["slides"]):
            story["slides"][int(slot[1:]) - 1]["image_index"] = n
        elif slot.startswith("b") and slot[1:].isdigit() and 1 <= int(slot[1:]) <= len(story.get("broll") or []):
            story["broll"][int(slot[1:]) - 1]["image_index"] = n  # 릴스 보조 화면 사진
        else:
            continue
        shutil.copy(src, os.path.join(img_dir, f"{n:02d}.jpg"))
        n += 1
        m = meta[name]
        c = f"{m['source']}" + (f" / {m['credit']}" if m.get("credit") else "") + (f" ({m['license']})" if m.get("license") else "")
        if c not in credits:
            credits.append(c)
    return credits


def fit_to_photos(d: str, story: dict) -> int:
    """사진 없는 장이 나가지 않게: 안 쓴 사진을 먼저 채워 넣고, 그래도 없는 장은 뺀다. 뺀 장 수를 돌려준다."""
    img_dir = os.path.join(d, "source_images")
    n = len(os.listdir(img_dir)) if os.path.isdir(img_dir) else 0
    ok = lambda i: isinstance(i, int) and 0 <= i < n  # noqa: E731
    slides = story.get("slides") or []
    used = {story.get("cover_image_index")} | {s.get("image_index") for s in slides}
    spare = [i for i in range(n) if i not in used]
    for s in slides:
        if not ok(s.get("image_index")) and spare:
            s["image_index"] = spare.pop(0)
    last_gray = bool(slides) and slides[-1].get("bg") == "gray"
    keep = [s for s in slides if ok(s.get("image_index"))]
    if keep and last_gray:
        keep[-1]["bg"] = "gray"
    story["slides"] = keep
    if not ok(story.get("cover_image_index")) and n:
        story["cover_image_index"] = 0
    return len(slides) - len(keep)


def _norm(s: str) -> str:
    return re.sub(r"\[\[|\]\]|\*\*|__|\s", "", s or "")


def _split(title: str, n: int) -> list[str]:
    """제목을 n줄 안팎으로 나눈다. 콜론·쉼표 뒤를 먼저, 그다음 띄어쓰기 기준으로 고르게."""
    m = re.match(r"^(.+?[:：,])\s*(.+)$", title)
    if m:
        return [m.group(1)] + (_split(m.group(2), n - 1) if n > 2 else [m.group(2)])
    words = title.split()
    if len(words) < n:
        return [title]
    total = len(title)
    lines, cur = [], ""
    for w in words:
        if cur and len(lines) < n - 1 and len(cur) >= total / n:
            lines.append(cur); cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + [cur]


def apply_title(story: dict, title: str, old: str = "") -> None:
    """사용자가 준 제목을 그대로 쓰도록 강제한다(원고가 바꿔 썼으면 덮어씀)."""
    if not title:
        return
    if _norm(story.get("cover_headline")) != _norm(title):
        story["cover_headline"] = "\n".join(_split(title, 2))
    for k, n in (("reel_title", 3), ("thumb_title", 3)):
        if k in story and _norm(story[k]) != _norm(title):
            ls = _split(title, n)
            ls[-1] = f"[[{ls[-1]}]]"
            story[k] = "\n".join(ls)
    cap = story.get("caption", "").strip()
    if cap and _norm(cap.splitlines()[0]) != _norm(title):
        first, _, rest = cap.partition("\n")
        if old and _norm(first) == _norm(old):  # 예전 제목 줄은 새 제목으로 교체
            story["caption"] = f"{title}\n{rest}"
        else:
            story["caption"] = f"{title}\n\n{cap}"


def main():
    if not os.path.isdir(WORK):
        return
    for name in sorted(os.listdir(WORK)):
        d = os.path.join(WORK, name)
        job_path = os.path.join(d, "job.json")
        if not os.path.isfile(job_path):
            continue
        with open(job_path, encoding="utf-8") as f:
            job = json.load(f)
        chat = job["chat_id"]
        tg.SENT.clear()
        try:
            sp = os.path.join(d, "story.json")
            if not os.path.isfile(sp):
                why = ""
                try:  # Claude 쪽 오류(사용량 한도 등)를 그대로 알려 줌
                    lines = [x.strip() for x in open(os.path.join(WORK, "_write.log"), encoding="utf-8", errors="ignore") if x.strip()]
                    why = "\n(원인: " + " / ".join(lines[-2:])[:300] + ")" if lines else ""
                except Exception:
                    pass
                raise RuntimeError("원고가 만들어지지 않았어요. 잠시 뒤 다시 보내 주세요." + why)
            with open(sp, encoding="utf-8") as f:
                story = json.load(f)
            missing = REQUIRED - story.keys()
            if missing or (not story["slides"] and job["style"] not in ("one", "video", "vcards")):
                raise RuntimeError(f"원고 형식 오류: {missing or 'slides 비어 있음'}")
            for s in story["slides"]:  # 빠진 키 기본값
                s.setdefault("kicker", ""); s.setdefault("labels", []); s.setdefault("bg", "white")
                s.setdefault("stat", {}); s.setdefault("image_index", -1)
                for k in ("fact", "body", "punch"):
                    s.setdefault(k, "")
            apply_title(story, job.get("title", ""), job.get("prev_title", ""))
            credits = []
            try:
                credits = apply_picks(d, story)
            except Exception:
                traceback.print_exc()
                credits = []
            if job["style"] in ("story", "photo"):
                dropped = fit_to_photos(d, story)
                if dropped:
                    print(f"사진 없는 장 {dropped}개 뺌")
                if not story["slides"]:  # 쓸 사진이 하나도 없으면 표지 한 장 + 게시글로
                    job["style"] = "one"
            with open(sp, "w", encoding="utf-8") as f:
                json.dump(story, f, ensure_ascii=False, indent=2)

            # 수정 요청이면 바뀐 부분만 다시 보낸다
            send_cards = send_reel = send_rcover = send_caption = True
            pp = os.path.join(d, "story_prev.json")
            if job.get("revise") and os.path.isfile(pp):
                with open(pp, encoding="utf-8") as f:
                    prev = json.load(f)
                changed = {k for k in set(prev) | set(story) if prev.get(k) != story.get(k)}
                if os.path.isfile(os.path.join(d, "picks.json")):
                    changed.add("cover_image_index")
                reel_keys = REEL_KEYS if job["style"] == "video" else REEL_KEYS | {"cover_headline", "cover_image_index", "slides"}
                send_cards, send_reel = bool(changed & CARD_KEYS), bool(changed & reel_keys)
                send_rcover = bool(changed & REEL_COVER_KEYS)
                send_caption = bool(changed & {"caption", "hashtags"}) or bool(credits)
                print(f"바뀐 항목: {sorted(changed)}")
                if not (send_cards or send_reel or send_rcover or send_caption):
                    tg.send_message(chat, "바꿀 부분을 못 찾았어요. 어디를 어떻게 바꿀지 조금 더 구체적으로 말해 주세요.")
                    remember(d, chat, job)
                    continue

            if send_cards or send_reel or send_rcover:
                r = pipeline.rerender(d, style=job["style"], make_video=False)  # 카드뉴스·표지는 릴스 안 만듦 (영상 릴스는 video 스타일에서만)
                if send_cards:
                    tg.send_documents(chat, r["cards"])
                if send_reel and r.get("reel"):
                    tg.send_document(chat, r["reel"], caption="릴스" if job["style"] == "video" else "릴스 (음악은 인스타 업로드 때 추가)")
                if (send_rcover or send_reel) and r.get("reel_cover"):
                    tg.send_document(chat, r["reel_cover"], caption="릴스 커버 (업로드 때 '커버 편집 → 카메라 롤에서 추가')")
            remember(d, chat, job)
            if not send_caption:
                tg.send_message(chat, "수정본이에요. 더 고칠 게 있으면 그냥 말로 보내 주세요.")
                continue
            caption = story["caption"].strip()
            if credits:
                caption += "\n\n사진: " + ", ".join(credits)
            tags = []
            for h in story["hashtags"]:  # 인스타 해시태그는 5개까지
                h = "#" + h.lstrip("#").replace(" ", "")
                if len(h) > 1 and h not in tags:
                    tags.append(h)
            caption += "\n\n" + " ".join(tags[:5])
            tg.send_message(chat, caption)
            if not job.get("revise"):
                tg.send_message(chat, "고칠 게 있으면 이 결과물에 답장으로 말해 주세요. (예: 제목 바꿔줘 / 자막 더 짧게)\n"
                                      "답장 없이 보내면 가장 최근 결과물을 고쳐요.")
            remember(d, chat, job)
        except Exception as e:
            traceback.print_exc()
            try:
                tg.send_message(chat, f"제작 실패: {e}")
            except Exception:
                pass
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main()
