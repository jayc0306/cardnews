"""텔레그램 Bot API 최소 헬퍼 (requests만 사용)."""
from __future__ import annotations

import json
import os
import sys

import requests

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
if not TOKEN:
    raise SystemExit("TELEGRAM_BOT_TOKEN 비밀값이 비어 있습니다. Settings > Secrets > Actions 에서 이름 철자를 확인하세요.")
if ":" not in TOKEN:
    raise SystemExit("TELEGRAM_BOT_TOKEN 형식이 이상합니다. BotFather가 준 '숫자:영문' 전체를 넣었는지 확인하세요.")
API = f"https://api.telegram.org/bot{TOKEN}"
FILE_API = f"https://api.telegram.org/file/bot{TOKEN}"


def _call(method: str, timeout=60, **kw):
    for attempt in range(3):  # 일시적인 연결 끊김은 다시 시도
        try:
            for f in (kw.get("files") or {}).values():
                f[1].seek(0)
            r = requests.post(f"{API}/{method}", timeout=timeout, **kw)
            break
        except requests.exceptions.ConnectionError:
            if attempt == 2:
                raise
            import time
            time.sleep(3)
    data = r.json()
    if not data.get("ok"):
        desc = data.get("description")
        if r.status_code in (401, 404):
            desc = f"{desc} → 봇 토큰이 틀렸습니다. BotFather 토큰을 다시 복사해 TELEGRAM_BOT_TOKEN 에 넣으세요."
        raise RuntimeError(f"telegram {method} 실패: {desc}")
    return data["result"]


def get_updates(offset: int | None = None, wait: int = 0) -> list[dict]:
    params = {"timeout": wait, "allowed_updates": json.dumps(["message"])}
    if offset is not None:
        params["offset"] = offset
    return _call("getUpdates", timeout=wait + 30, data=params)


def ack(last_update_id: int):
    """처리한 업데이트를 텔레그램 서버에서 지운다(다음 조회부터 안 나옴)."""
    get_updates(offset=last_update_id + 1)


SENT: list[dict] = []  # 보낸 메시지 기록(어떤 결과물에 대한 답장·전달인지 알아내는 데 씀)


def _log(res):
    for m in res if isinstance(res, list) else [res]:
        if isinstance(m, dict) and m.get("message_id"):
            doc = m.get("document") or m.get("video") or {}
            SENT.append({"message_id": m["message_id"], "file_unique_id": doc.get("file_unique_id", "")})
    return res


def send_message(chat_id: int, text: str):
    for i in range(0, max(1, len(text)), 4000):
        _log(_call("sendMessage", data={"chat_id": chat_id, "text": text[i:i + 4000],
                                        "disable_web_page_preview": "true"}))


def download_file(file_id: str, dest: str):
    info = _call("getFile", data={"file_id": file_id})
    for attempt in range(3):
        try:
            r = requests.get(f"{FILE_API}/{info['file_path']}", timeout=60)
            r.raise_for_status()
            break
        except requests.exceptions.ConnectionError:
            if attempt == 2:
                raise
            import time
            time.sleep(3)
    with open(dest, "wb") as f:
        f.write(r.content)


def send_video(chat_id: int, path: str, caption: str = ""):
    """영상은 "동영상"으로 보내야 폰에서 바로 갤러리(사진 앱)에 저장된다. 재압축 없이 원본 그대로 올라감."""
    data = {"chat_id": chat_id, "caption": caption, "supports_streaming": "true"}
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from cardnews.video import probe
        info = probe(path)
        data.update({"width": info["w"], "height": info["h"], "duration": int(round(info["dur"]))})
    except Exception:
        pass
    with open(path, "rb") as fh:
        return _log(_call("sendVideo", timeout=300, data=data, files={"video": (os.path.basename(path), fh)}))


def send_documents(chat_id: int, paths: list[str]):
    vids = [p for p in paths if p.lower().endswith(".mp4") and os.path.getsize(p) < 49 * 1024 * 1024]
    paths = [p for p in paths if p not in vids]
    _send_docs(chat_id, paths)
    for v in vids:
        send_video(chat_id, v)


def _send_docs(chat_id: int, paths: list[str]):
    """원본 화질 유지를 위해 '파일'로 보낸다. 10개씩 앨범."""
    for i in range(0, len(paths), 10):
        chunk = paths[i:i + 10]
        if len(chunk) == 1:
            send_document(chat_id, chunk[0])
            continue
        files, media = {}, []
        for j, p in enumerate(chunk):
            key = f"f{j}"
            files[key] = (os.path.basename(p), open(p, "rb"))
            media.append({"type": "document", "media": f"attach://{key}"})
        try:
            _log(_call("sendMediaGroup", timeout=300, data={"chat_id": chat_id, "media": json.dumps(media)}, files=files))
        finally:
            for _, fh in files.values():
                fh.close()


def send_document(chat_id: int, path: str, caption: str = ""):
    if path.lower().endswith(".mp4") and os.path.getsize(path) < 49 * 1024 * 1024:  # 봇 동영상 한도 50MB
        return send_video(chat_id, path, caption)
    with open(path, "rb") as fh:
        return _log(_call("sendDocument", timeout=300, data={"chat_id": chat_id, "caption": caption},
                          files={"document": (os.path.basename(path), fh)}))
