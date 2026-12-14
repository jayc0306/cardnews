"""영상이 있는 작업 폴더마다 Claude 가 볼 장면 목록(video_frames/sheet_XX.jpg)을 만든다."""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cardnews.video import make_sheets, probe  # noqa: E402

WORK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")


_model = None


def transcribe(video: str, dest: str):
    """음성 받아쓰기(faster-whisper, 무료·로컬). 설치 안 돼 있으면 건너뜀."""
    global _model
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print("faster-whisper 미설치 → 받아쓰기 생략")
        return
    try:
        if _model is None:
            _model = WhisperModel(os.environ.get("WHISPER_MODEL", "small"), device="cpu", compute_type="int8")
        import shutil
        import subprocess

        import numpy as np
        raw = subprocess.run([shutil.which("ffmpeg"), "-loglevel", "error", "-i", video, "-vn", "-ac", "1",
                              "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
        audio = np.frombuffer(raw, dtype=np.float32)
        segs, _ = _model.transcribe(audio, language="ko", vad_filter=True, beam_size=1)
        with open(dest, "w", encoding="utf-8") as f:
            n = 0
            for s in segs:
                f.write(f"[{s.start:.1f}-{s.end:.1f}] {s.text.strip()}\n")
                n += 1
        print(f"받아쓰기 {n}줄")
    except Exception as e:
        print(f"받아쓰기 실패: {e}")


def main():
    if not os.path.isdir(WORK):
        return
    for name in sorted(os.listdir(WORK)):
        v = os.path.join(WORK, name, "source.mp4")
        if not os.path.isfile(v) or os.path.isfile(os.path.join(WORK, name, "video_frames", "info.json")):
            continue  # 수정 요청이면 이미 만들어 둔 장면 목록·받아쓰기를 그대로 씀
        try:
            out = os.path.join(WORK, name, "video_frames")
            os.makedirs(out, exist_ok=True)
            sheets = make_sheets(v, out)
            info = probe(v)
            with open(os.path.join(out, "info.json"), "w", encoding="utf-8") as f:
                json.dump({"duration": info["dur"], "width": info["w"], "height": info["h"],
                           "sheets": [os.path.basename(s) for s in sheets]}, f, indent=2)
            print(f"{name}: {info['dur']:.1f}초, 장면 목록 {len(sheets)}장")
            tp = os.path.join(out, "transcript.txt")
            if os.path.isfile(tp) and os.path.getsize(tp) > 0:
                print("유튜브 자막을 받아쓰기로 사용")
            else:
                transcribe(v, tp)
        except Exception as e:
            print(f"{name}: 장면 목록 실패: {e}")


if __name__ == "__main__":
    main()
