"""릴스(9:16 MP4) 생성: 카드를 1080x1920으로 다시 렌더 → 슬로우 줌 + 크로스페이드 + (선택) BGM."""
from __future__ import annotations

import glob
import os
import random
import shutil
import subprocess

from .render import render_all

FPS = 30
FADE = 0.4


def _duration(slide: dict | None) -> float:
    if slide is None:
        return 3.0
    text = "".join(str(slide.get(k) or "") for k in ("kicker", "headline", "fact", "body", "punch"))
    return max(3.0, min(6.5, 2.0 + len(text) / 22))


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg를 찾을 수 없습니다. winget install Gyan.FFmpeg 로 설치하세요.")
    return exe


def pick_bgm(bgm_dir: str) -> str | None:
    files = [f for ext in ("mp3", "m4a", "wav") for f in glob.glob(os.path.join(bgm_dir, f"*.{ext}"))]
    return random.choice(files) if files else None


def make_reel(story: dict, images: list, out_dir: str, brand: str, style: str = "story",
              bgm: str | None = None, tagline: str = "", tagline_sub: str = "") -> str:
    frame_dir = os.path.join(out_dir, "reel_frames")
    frames = render_all(story, images, frame_dir, brand, style=style, size=(1080, 1920),
                        prefix="reel", tagline=tagline, tagline_sub=tagline_sub)
    slides = [None] + list(story["slides"]) + ([None] if len(frames) > len(story["slides"]) + 1 else [])
    durs = [_duration(s) for s in slides[:len(frames)]]
    durs[0] = 2.5 if len(durs) > 1 else 7.0  # 표지는 짧게 — 첫 1~2초 훅 (한 장짜리는 7초)

    cmd = [_ffmpeg(), "-y", "-loglevel", "error"]
    for p, d in zip(frames, durs):
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{d:.2f}", "-i", p]
    if bgm:
        cmd += ["-stream_loop", "-1", "-i", bgm]

    parts = []
    for i, d in enumerate(durs):
        n = int(d * FPS)
        # 살짝 줌인(1.0 → 1.05), 업스케일 후 zoompan 으로 떨림 방지
        parts.append(
            f"[{i}:v]scale=2160:3840,zoompan=z='1+0.05*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={n}:s=1080x1920:fps={FPS},setsar=1,format=yuv420p[v{i}]"
        )
    prev, offset = "v0", 0.0
    for i in range(1, len(durs)):
        offset += durs[i - 1] - FADE
        out = f"x{i}"
        parts.append(f"[{prev}][v{i}]xfade=transition=fade:duration={FADE}:offset={offset:.2f}[{out}]")
        prev = out
    total = sum(durs) - FADE * (len(durs) - 1)

    if not bgm:  # 소리 트랙이 아예 없는 영상은 인스타 업로드 오류가 나는 경우가 있어 무음 트랙을 넣음
        cmd += ["-f", "lavfi", "-t", f"{total:.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
        parts.append(f"[{len(durs)}:a]anull[a]")
    if bgm:
        a = len(durs)
        parts.append(f"[{a}:a]atrim=0:{total:.2f},afade=t=in:d=0.5,afade=t=out:st={total - 1.5:.2f}:d=1.5,volume=0.8[a]")

    out_path = os.path.join(out_dir, "reel.mp4")
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{prev}]"]
    cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-t", f"{total:.2f}", "-movflags", "+faststart", out_path]
    subprocess.run(cmd, check=True)
    return out_path
