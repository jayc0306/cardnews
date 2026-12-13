"""PC에서 바로 만들기 (텔레그램 없이).

  python make.py https://기사주소 --style story
  python make.py --text 본문.txt --style photo
  python make.py --rerender output\\20261213_..._제목      (story.json 고친 뒤 다시 그리기)
"""
import argparse

from dotenv import load_dotenv

load_dotenv()
from cardnews import pipeline  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("url", nargs="?")
ap.add_argument("--text", help="본문 텍스트 파일")
ap.add_argument("--style", choices=["story", "photo"])
ap.add_argument("--no-video", action="store_true")
ap.add_argument("--note", default="", help="추가 요청 (예: '8장으로, 투자자 관점 강조')")
ap.add_argument("--rerender")
a = ap.parse_args()

if a.rerender:
    r = pipeline.rerender(a.rerender, style=a.style, make_video=not a.no_video)
else:
    text = open(a.text, encoding="utf-8").read() if a.text else None
    r = pipeline.run(url=a.url, text=text, style=a.style, make_video=not a.no_video, note=a.note)
print("완료:", r["dir"])
