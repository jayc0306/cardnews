"""3단계: work/<job>/story.json → 카드 PNG + 릴스 MP4 렌더 → 텔레그램 전송."""
from __future__ import annotations

import json
import os
import shutil
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tg  # noqa: E402
from cardnews import pipeline  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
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
        else:
            continue
        shutil.copy(src, os.path.join(img_dir, f"{n:02d}.jpg"))
        n += 1
        m = meta[name]
        c = f"{m['source']}" + (f" / {m['credit']}" if m.get("credit") else "") + (f" ({m['license']})" if m.get("license") else "")
        if c not in credits:
            credits.append(c)
    return credits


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
        try:
            sp = os.path.join(d, "story.json")
            if not os.path.isfile(sp):
                raise RuntimeError("원고가 만들어지지 않았어요. 잠시 뒤 다시 보내 주세요.")
            with open(sp, encoding="utf-8") as f:
                story = json.load(f)
            missing = REQUIRED - story.keys()
            if missing or (not story["slides"] and job["style"] not in ("one", "video")):
                raise RuntimeError(f"원고 형식 오류: {missing or 'slides 비어 있음'}")
            for s in story["slides"]:  # 빠진 키 기본값
                s.setdefault("kicker", ""); s.setdefault("labels", []); s.setdefault("bg", "white")
                s.setdefault("stat", {}); s.setdefault("image_index", -1)
                for k in ("fact", "body", "punch"):
                    s.setdefault(k, "")
            try:
                credits = apply_picks(d, story)
            except Exception:
                traceback.print_exc()
                credits = []
            with open(sp, "w", encoding="utf-8") as f:
                json.dump(story, f, ensure_ascii=False, indent=2)

            r = pipeline.rerender(d, style=job["style"], make_video=True)
            tg.send_documents(chat, r["cards"])
            if r["reel"]:
                tg.send_document(chat, r["reel"], caption="릴스" if job["style"] == "video" else "릴스 (음악은 인스타 업로드 때 추가)")
            if r.get("reel_cover"):
                tg.send_document(chat, r["reel_cover"], caption="릴스 커버 (업로드 때 '커버 편집 → 카메라 롤에서 추가')")
            caption = story["caption"].strip()
            if credits:
                caption += "\n\n사진: " + ", ".join(credits)
            caption += "\n\n" + " ".join(
                "#" + h.lstrip("#").replace(" ", "") for h in story["hashtags"])
            tg.send_message(chat, caption)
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
