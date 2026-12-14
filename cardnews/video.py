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

from .render import PHOTO_H, RED, WHITE, block, brand_mark, cover_crop, draw_block, font, line_w, one_card, shade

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


def _has_audio(video: str) -> bool:
    out = subprocess.run([_bin("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                          "-of", "csv=p=0", video], capture_output=True, text=True).stdout
    return bool(out.strip())


def _encode(cmd_inputs: list[str], fc: str, out: str, t: float):
    amap = "0:a"
    if not _has_audio(cmd_inputs[cmd_inputs.index("-i") + 1]):  # 소리 없는 원본 → 무음 트랙(인스타 업로드 오류 방지)
        cmd_inputs = cmd_inputs + ["-f", "lavfi", "-t", f"{t:.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
        amap = f"{cmd_inputs.count('-i') - 1}:a"
    cmd = [_bin("ffmpeg"), "-y", "-loglevel", "error"] + cmd_inputs + [
        "-filter_complex", fc, "-map", "[out]", "-map", amap, "-t", f"{t:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)


def render_video_post(story: dict, video: str, out_dir: str, brand: str, cover_img: Image.Image | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    info = probe(video)
    portrait = (info.get("h") or 0) > (info.get("w") or 1) * 1.1  # 세로 영상(쇼츠·직캠 등)은 화면을 꽉 채움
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
            (f"[0:v]scale=1080:{PHOTO_H}:force_original_aspect_ratio=increase,crop=1080:{PHOTO_H},setsar=1[c];"
             "[c][1:v]overlay=0:0:shortest=1,format=yuv420p[out]") if portrait else
            "[0:v]split[a][b];"
            f"[a]scale=1080:{PHOTO_H}:force_original_aspect_ratio=increase,crop=1080:{PHOTO_H},"
            "boxblur=24:2,eq=brightness=-0.12[bg];"
            f"[b]scale=1080:{PHOTO_H}:force_original_aspect_ratio=decrease,setsar=1[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[c];[c][1:v]overlay=0:0:shortest=1,format=yuv420p[out]",
            card_mp4, t)

    # 3) 릴스 9:16 (today.worthy형: 위 로고·태그·제목 / 가운데 영상 / 아래 장면별 설명+인용)
    reel = os.path.join(out_dir, "reel.mp4")
    caps = [c for c in (story.get("captions") or []) if isinstance(c, dict) and c.get("quote")]
    base = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    if portrait:  # 영상 위에 글씨가 잘 보이게 위·아래만 어둡게
        gd = ImageDraw.Draw(base)
        for y in range(0, 660):
            gd.line([(0, y), (1080, y)], fill=(0, 0, 0, int(200 * (1 - y / 660) ** 1.3)))
        for y in range(1150, 1920):
            gd.line([(0, y), (1080, y)], fill=(0, 0, 0, int(215 * ((y - 1150) / 770) ** 1.2)))
    _reel_top(base, story, brand)
    base_path = os.path.join(out_dir, "_ov_reel.png")
    base.save(base_path)
    inputs = src + ["-loop", "1", "-i", base_path]
    # 영상: 원본 아래쪽 자막 띠(22%)는 잘라 내고 1080×652(약 5:3)로 맞춤
    fc = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30[v];"
          "[v][1:v]overlay=0:0:shortest=1[c1]") if portrait else ("color=c=black:s=1080x1920:r=30[bg];"
          f"[0:v]crop=w='min(iw\\,ih*0.78*{VID_AR})':h='min(ih*0.78\\,iw/{VID_AR})':"
          "x='(iw-ow)/2':y='max(0\\,(ih*0.78-oh)*0.4)',"
          f"scale=1080:{VID_H},setsar=1[v];[bg][v]overlay=0:{VID_Y}:shortest=1[c0];"
          "[c0][1:v]overlay=0:0:shortest=1[c1]")
    last = "c1"
    for i, c in enumerate(caps):
        a = max(0.0, float(c.get("start", 0)) - s)
        z = min(t, float(c.get("end", a + 4)) - s)
        if z <= a:
            continue
        ov = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
        _reel_caption(ov, c.get("label", ""), c["quote"], 1480 if portrait else 1302)
        pth = os.path.join(out_dir, f"_cap{i:02d}.png")
        ov.save(pth)
        inputs += ["-loop", "1", "-i", pth]
        k = sum(1 for x in inputs if x == "-i") - 1
        fc += f";[{last}][{k}:v]overlay=0:0:shortest=1:enable='between(t,{a:.2f},{z:.2f})'[c{i + 2}]"
        last = f"c{i + 2}"
    fc += f";[{last}]format=yuv420p[out]"
    _encode(inputs, fc, reel, t)

    # 4) 릴스 커버(프로필 격자 썸네일): 위 사진, 아래 로고 + 큰 제목. 격자에서 3:4로 잘려도 보이게 배치
    reel_cover = os.path.join(out_dir, "reel_cover.png")
    cf = story.get("cover_frame")
    fr = frame_at(video, float(cf) if cf not in (None, "") else s + min(2.0, t / 2))
    if fr.width > fr.height:
        fr = fr.crop((0, 0, fr.width, int(fr.height * 0.78)))
    # 표지 카드와 같은 모양(사진 꽉 채움, 왼쪽 위 로고, 오른쪽 아래 2줄 제목)을 9:16 가운데 영역에 배치
    # 가로 영상은 9:16 전체를 채우면 너무 확대돼 흐려지므로, 격자에 보이는 3:4 영역만 선명하게 채우고 위아래는 흐린 배경
    from PIL import ImageFilter
    if portrait:
        canvas = cover_crop(fr, 1080, 1920, 0.3)
    else:
        canvas = cover_crop(fr, 1080, 1920, 0.3).filter(ImageFilter.GaussianBlur(30))
        canvas.paste(cover_crop(fr, 1080, 1440, 0.3), (0, 240))
    rc = one_card(story["cover_headline"], canvas, brand, 1080, 1920)
    rc.save(reel_cover, optimize=True)
    return {"cards": [cover_path, card_mp4], "reel": reel, "reel_cover": reel_cover}


MARGIN = 70
VID_Y, VID_H = 600, 652
VID_AR = round(1080 / VID_H, 4)


def _fit(text: str, size: int, lh: int, max_w: int, **kw):
    """줄바꿈은 원고대로 두고, 너무 길면 글자를 줄여 한 줄에 맞춘다."""
    kw = {"w": 800, "bold_w": 900, "color": WHITE, **kw}
    for k in (1.0, 0.93, 0.86, 0.8, 0.74, 0.68):
        b = block(text, int(size * k), int(lh * k), 99999, **kw)
        if max(line_w(ln, b.size) for ln in b.lines) <= max_w:
            return b
    return block(text, int(size * 0.68), int(lh * 0.68), max_w, **kw)


def _reel_top(ov: Image.Image, story: dict, brand: str):
    d = ImageDraw.Draw(ov)
    brand_mark(ov, brand, 30, 236, x=MARGIN)
    tag = (story.get("reel_tag") or "").strip()
    if tag:
        f = font(700, 26)
        tw = f.getlength(tag)
        d.rounded_rectangle([MARGIN, 308 - 24, MARGIN + tw + 32, 308 + 24], radius=8, fill=RED)
        d.text((MARGIN + 16, 308), tag, font=f, fill=WHITE, anchor="lm")
    title = story.get("reel_title") or story["cover_headline"]
    b = _fit(title, 58, 78, 1080 - 2 * MARGIN)
    draw_block(d, b, 528 - b.span, x=MARGIN)


def _reel_caption(ov: Image.Image, label: str, quote: str, y0: int = 1302):
    d = ImageDraw.Draw(ov)
    if label:
        d.text((MARGIN, y0), label, font=font(500, 26), fill=(205, 205, 205), anchor="lm")
    b = _fit(quote, 54, 81, 1080 - 2 * MARGIN)
    draw_block(d, b, y0 + 66, x=MARGIN)