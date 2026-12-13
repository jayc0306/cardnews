"""영상이 있는 작업 폴더마다 Claude 가 볼 장면 목록(video_frames/sheet_XX.jpg)을 만든다."""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cardnews.video import make_sheets, probe  # noqa: E402

WORK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")


def main():
    if not os.path.isdir(WORK):
        return
    for name in sorted(os.listdir(WORK)):
        v = os.path.join(WORK, name, "source.mp4")
        if not os.path.isfile(v):
            continue
        try:
            out = os.path.join(WORK, name, "video_frames")
            os.makedirs(out, exist_ok=True)
            sheets = make_sheets(v, out)
            info = probe(v)
            with open(os.path.join(out, "info.json"), "w", encoding="utf-8") as f:
                json.dump({"duration": info["dur"], "width": info["w"], "height": info["h"],
                           "sheets": [os.path.basename(s) for s in sheets]}, f, indent=2)
            print(f"{name}: {info['dur']:.1f}초, 장면 목록 {len(sheets)}장")
        except Exception as e:
            print(f"{name}: 장면 목록 실패: {e}")


if __name__ == "__main__":
    main()
