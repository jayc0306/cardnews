"""텔레그램 봇: 기사 링크(또는 본문)를 보내면 카드뉴스 + 릴스 + 캡션을 돌려준다.

사용법(텔레그램에서)
  기사 URL 보내기                → 기본 스타일로 제작
  /story URL  또는  /photo URL   → 스타일 지정 (story=흰 배경 스토리텔링, photo=풀사진 다크)
  사진 먼저 보내고 → URL 보내기   → 보낸 사진을 우선 사용
  본문 텍스트를 길게 붙여 보내기   → 본문으로 제작
  /clear                         → 대기 중인 사진 비우기
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re

from dotenv import load_dotenv
from PIL import Image
from telegram import InputMediaDocument, Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from cardnews import pipeline

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")

URL_RE = re.compile(r"https?://\S+")
ALLOWED = {int(x) for x in os.environ.get("ALLOWED_CHAT_IDS", "").replace(" ", "").split(",") if x}


def allowed(update: Update) -> bool:
    return not ALLOWED or update.effective_chat.id in ALLOWED


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"채팅 ID: {update.effective_chat.id}\n\n"
        "기사 링크를 보내면 카드뉴스·릴스·캡션을 만들어 드려요.\n"
        "/story 링크 — 흰 배경 스토리텔링형\n/photo 링크 — 풀사진 브리핑형\n"
        "사진을 먼저 보내고 링크를 보내면 그 사진을 우선 써요. /clear 로 비우기.")


async def on_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not allowed(update):
        return
    msg = update.message
    file = await (msg.photo[-1].get_file() if msg.photo else msg.document.get_file())
    data = await file.download_as_bytearray()
    ctx.user_data.setdefault("images", []).append(Image.open(io.BytesIO(data)).convert("RGB"))
    n = len(ctx.user_data["images"])
    if n == 1 or n % 5 == 0:
        await msg.reply_text(f"사진 {n}장 받았어요. 이제 기사 링크를 보내 주세요.")


async def clear(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["images"] = []
    await update.message.reply_text("대기 중인 사진을 비웠어요.")


async def make(update: Update, ctx: ContextTypes.DEFAULT_TYPE, style: str | None, text: str):
    if not allowed(update):
        return
    m = URL_RE.search(text)
    url = m.group(0) if m else None
    note = URL_RE.sub("", text).strip() if url else ""
    if not url and len(text) < 300:
        await update.message.reply_text("기사 링크나 300자 이상의 본문을 보내 주세요.")
        return

    images = ctx.user_data.pop("images", [])
    status = await update.message.reply_text("원고 쓰는 중… (1~3분)")
    try:
        result = await asyncio.to_thread(
            pipeline.run, url=url, text=None if url else text, user_images=images,
            style=style, note=note)
    except Exception as e:
        log.exception("failed")
        await status.edit_text(f"실패했어요: {e}")
        return

    await status.edit_text("완성! 보내는 중…")
    chat = update.effective_chat
    cards = result["cards"]
    # 원본 화질 유지를 위해 파일(문서)로 전송, 10장씩 묶음
    for i in range(0, len(cards), 10):
        group = [InputMediaDocument(open(p, "rb"), filename=os.path.basename(p)) for p in cards[i:i + 10]]
        if len(group) == 1:
            await chat.send_document(group[0].media, filename=os.path.basename(cards[i]))
        else:
            await chat.send_media_group(group)
    if result["reel"]:
        with open(result["reel"], "rb") as f:
            await chat.send_document(f, filename="reel.mp4", caption="릴스 (음악은 인스타 업로드 시 추가)")
    cap = result["caption"]
    for i in range(0, len(cap), 4000):
        await chat.send_message(cap[i:i + 4000])
    await status.delete()


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await make(update, ctx, None, update.message.text or "")


def style_cmd(style: str):
    async def handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        await make(update, ctx, style, " ".join(ctx.args))
    return handler


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit(".env 에 TELEGRAM_BOT_TOKEN 을 넣어 주세요.")
    app = (Application.builder().token(token)
           .read_timeout(120).write_timeout(300).media_write_timeout(300).build())
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("clear", clear))
    app.add_handler(CommandHandler("story", style_cmd("story")))
    app.add_handler(CommandHandler("photo", style_cmd("photo")))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("bot started")
    app.run_polling()


if __name__ == "__main__":
    main()
