"""영상 소스(X 등) → 표지 카드 + 영상 카드(4:5) + 릴스(9:16).

레이아웃
  표지(1080×1350)  : one_card 와 같음 — 영상 속 한 장면을 꽉 채우고 오른쪽 아래 2줄 흰 제목, 왼쪽 위 로고.
  영상 카드(1080×1350): 흐린 확대 배경 + 영상 원본 비율 그대로 가운데 + 왼쪽 위 로고.
  릴스(1080×1920)  : 가로 영상 → 검정 바탕, 위에 제목 2줄(66px/800, 핵심어 핫핑크), 가운데 영상, 아래 로고.
                     세로 영상 → 영상 꽉 채움 + 위쪽 어둡게 + 제목.
"""
from __future__ import annotations

import os
import shutil
import subprocess

from PIL import Image, ImageDraw

from .render import PHOTO_H, WHITE, block, brand_mark, draw_block, font, one_card

CLIP_MAX = 59.0  # 인스타 캐러셀 영상 한도(60초) 안쪽


def _bin(name: str) -> str:
    exe = shutil.which(name)
    if not exe:
        raise RuntimeError(f"{name} 를 찾을 수 없습니다.")
    return exe


def probe(video: str) -> dict:
    out = subprocess.run([_bin("ffprobe"), "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height:format=duration", "-of", "default=nw=1", video],
                         capture_output=True, text=True, check=True).stdout
    kv = dict(line.split("=", 1) for line in out.strip().splitlines() if "=" in line)
    return {"w": int(kv.get("width", 1920)), "h": int(kv.get("height", 1080)), "dur": float(kv.get("duration", 0) or 0)}


def frame_at(video: str, t: float) -> Image.Image:
    tmp = video + f".f{int(t * 10)}.jpg"
    subprocess.run([_bin("ffmpeg"), "-y", "-loglevel", "error", "-ss", f"{max(0, t):.2f}", "-i", video,
                    "-frames:v", "1", "-q:v", "2", tmp], check=True)
    im = Image.open(tmp).convert("RGB")
    os.remove(tmp)
    return im


def make_sheets(video: str, out_dir: str, cols: int = 4, rows: int = 3, max_tiles: int = 60) -> list[str]:
    """Claude 가 볼 장면 목록: 일정 간격 프레임을 시간표시와 함께 격자로 붙인다."""
    info = probe(video)
    step = max(2.0, info["dur"] / max_tiles)
    tmp = os.path.join(out_dir, "_frames")
    os.makedirs(tmp, exist_ok=True)
    subprocess.run([_bin("ffmpeg"), "-y", "-loglevel", "error", "-i", video,
                    "-vf", f"fps=1/{step:.3f},scale=480:-2", "-q:v", "4", os.path.join(tmp, "%04d.jpg")], check=True)
    files = sorted(os.listdir(tmp))
    sheets, per = [], cols * rows
    for s in range(0, len(files), per):
        tiles = [Image.open(os.path.join(tmp, f)).convert("RGB") for f in files[s:s + per]]
        tw, th = 480, max(t.height for t in tiles)
        sheet = Image.new("RGB", (cols * tw, rows * (th + 34)), (20, 20, 20))
        d = ImageDraw.Draw(sheet)
        for i, t in enumerate(tiles):
            x, y = (i % cols) * tw, (i // cols) * (th + 34)
            sheet.paste(t, (x, y + 34))
            sec = (s + i) * step + step / 2
            d.text((x + 8, y + 17), f"{int(sec // 60)}:{sec % 60:04.1f}  ({sec:.1f}s)", font=font(700, 22),
                   fill=(255, 230, 0), anchor="lm")
        p = os.path.join(out_dir, f"sheet_{len(sheets) + 1:02d}.jpg")
        sheet.save(p, quality=85)
        sheets.append(p)
    shutil.rmtree(tmp, ignore_errors=True)
    return sheets


def _clip(story: dict, dur: float) -> tuple[float, float]:
    c = story.get("video_clip") or {}
    s = max(0.0, float(c.get("start", 0) or 0))
    e = float(c.get("end", 0) or 0)
    if e <= s:
        e = s + CLIP_MAX
    e = min(e, s + CLIP_MAX, dur or e)
    if e - s < 3:
        s, e = 0.0, min(dur or CLIP_MAX, CLIP_MAX)
    return s, e


def _encode(cmd_inputs: list[str], fc: str, out: str, t: float):
    cmd = [_bin("ffmpeg"), "-y", "-loglevel", "error"] + cmd_inputs + [
        "-filter_complex", fc, "-map", "[out]", "-map", "0:a?", "-t", f"{t:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)


def render_video_post(story: dict, video: str, out_dir: str, brand: str, cover_img: Image.Image | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    info = probe(video)
    s, e = _clip(story, info["dur"])
    t = e - s

    # 1) 표지
    if cover_img is None:
        cf = story.get("cover_frame")
        cover_img = frame_at(video, float(cf) if cf not in (None, "") else s + min(2.0, t / 2))
        if cover_img.width > cover_img.height:  # 가로 영상: 아래쪽 자막 줄을 잘라 제목과 겹치지 않게
            cover_img = cover_img.crop((0, 0, cover_img.width, int(cover_img.height * 0.8)))
    cover = one_card(story["cover_headline"], cover_img, brand, 1080, PHOTO_H)
    cover_path = os.path.join(out_dir, "card_01.png")
    cover.save(cover_path, optimize=True)

    src = ["-ss", f"{s:.2f}", "-t", f"{t:.2f}", "-i", video]

    # 2) 영상 카드 4:5
    ov = Image.new("RGBA", (1080, PHOTO_H), (0, 0, 0, 0))
    brand_mark(ov, brand, 34, 96, x=56, shadow=True)
    ov_path = os.path.join(out_dir, "_ov_card.png")
    ov.save(ov_path)
    card_mp4 = os.path.join(out_dir, "card_02.mp4")
    _encode(src + ["-loop", "1", "-i", ov_path],
            "[0:v]split[a][b];"
            f"[a]scale=1080:{PHOTO_H}:force_original_aspect_ratio=increase,crop=1080:{PHOTO_H},"
            "boxblur=24:2,eq=brightness=-0.12[bg];"
            f"[b]scale=1080:{PHOTO_H}:force_original_aspect_ratio=decrease,setsar=1[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[c];[c][1:v]overlay=0:0:shortest=1,format=yuv420p[out]",
            card_mp4, t)

    # 3) 릴스 9:16
    title = story.get("reel_title") or story["cover_headline"]
    vh = round(1080 * info["h"] / max(1, info["w"]) / 2) * 2
    ov = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    b = block(title, 66, 92, 960, w=800, bold_w=900, color=WHITE)
    if vh <= 1150:  # 가로·정사각 영상: 검정 바탕 위아래 배치
        vy = 960 - vh // 2 + 40
        d = ImageDraw.Draw(ov)
        draw_block(d, b, vy - 95 - b.span, cx=540)
        brand_mark(ov, brand, 36, vy + vh + 95, cx=540)
        fc = ("color=c=black:s=1080x1920:r=30[bg];"
              f"[0:v]scale=1080:{vh},setsar=1[v];[bg][v]overlay=0:{vy}:shortest=1[c];"
              "[c][1:v]overlay=0:0:shortest=1,format=yuv420p[out]")
    else:  # 세로 영상: 꽉 채우고 위쪽을 어둡게
        col = Image.new("L", (1, 1920))
        for y in range(1920):
            col.putpixel((0, y), int(190 * max(0.0, 1 - y / 700) ** 1.3))
        top = Image.new("RGBA", (1080, 1920), (0, 0, 0, 255))
        top.putalpha(col.resize((1080, 1920)))
        ov = Image.alpha_composite(ov, top)
        d = ImageDraw.Draw(ov)
        draw_block(d, b, 330, cx=540)
        brand_mark(ov, brand, 34, 180, cx=540, shadow=True)
        fc = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[v];"
              "[v][1:v]overlay=0:0:shortest=1,format=yuv420p[out]")
    ov_path = os.path.join(out_dir, "_ov_reel.png")
    ov.save(ov_path)
    reel = os.path.join(out_dir, "reel.mp4")
    _encode(src + ["-loop", "1", "-i", ov_path], fc, reel, t)
    return {"cards": [cover_path, card_mp4], "reel": reel}
