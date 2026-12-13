"""텔레그램 Bot API 최소 헬퍼 (requests만 사용)."""
from __future__ import annotations

import json
import os

import requests

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
FILE_API = f"https://api.telegram.org/file/bot{TOKEN}"


def _call(method: str, timeout=60, **kw):
    r = requests.post(f"{API}/{method}", timeout=timeout, **kw)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"telegram {method} 실패: {data.get('description')}")
    return data["result"]


def get_updates(offset: int | None = None) -> list[dict]:
    params = {"timeout": 0, "allowed_updates": json.dumps(["message"])}
    if offset is not None:
        params["offset"] = offset
    return _call("getUpdates", data=params)


def ack(last_update_id: int):
    """처리한 업데이트를 텔레그램 서버에서 지운다(다음 조회부터 안 나옴)."""
    get_updates(offset=last_update_id + 1)


def send_message(chat_id: int, text: str):
    for i in range(0, max(1, len(text)), 4000):
        _call("sendMessage", data={"chat_id": chat_id, "text": text[i:i + 4000],
                                   "disable_web_page_preview": "true"})


def download_file(file_id: str, dest: str):
    info = _call("getFile", data={"file_id": file_id})
    r = requests.get(f"{FILE_API}/{info['file_path']}", timeout=60)
    r.raise_for_status()
    with open(dest, "wb") as f:
        f.write(r.content)


def send_documents(chat_id: int, paths: list[str]):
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
            _call("sendMediaGroup", timeout=300, data={"chat_id": chat_id, "media": json.dumps(media)}, files=files)
        finally:
            for _, fh in files.values():
                fh.close()


def send_document(chat_id: int, path: str, caption: str = ""):
    with open(path, "rb") as fh:
        _call("sendDocument", timeout=300, data={"chat_id": chat_id, "caption": caption},
              files={"document": (os.path.basename(path), fh)})
