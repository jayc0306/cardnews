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


def _segments(story: dict, dur: float) -> list[tuple[float, float]]:
    """핵심 구간 여러 개(시간 순, 합계 59초 이하). 없으면 video_clip 한 구간."""
    segs = []
    for c in story.get("segments") or []:
        try:
            a, b = max(0.0, float(c["start"])), min(float(c["end"]), dur or float(c["end"]))
        except Exception:
            continue
        if b - a >= 1.0:
            segs.append((a, b))
    segs.sort()
    out, total = [], 0.0
    for a, b in segs:
        if out and a < out[-1][1]:
            a = out[-1][1]
        if b - a < 1.0:
            continue
        b = min(b, a + CLIP_MAX - total)
        if b - a < 1.0:
            break
        out.append((a, b))
        total += b - a
    return out or [_clip(story, dur)]


def _to_out(segs, t: float) -> float | None:
    """원본 영상의 초 → 편집본의 초 (잘려 나간 부분이면 None)."""
    off = 0.0
    for a, b in segs:
        if a - 0.3 <= t <= b + 0.3:
            return off + min(max(t, a), b) - a
        off += b - a
    return None


def _cut(video: str, segs, out: str) -> str:
    """여러 구간을 이어 붙인 편집본 (소리 포함, 이음새는 짧은 페이드)."""
    if len(segs) == 1:
        a, b = segs[0]
        inputs, fc = ["-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", video], "[0:v]setpts=PTS-STARTPTS,fps=30,setsar=1[out]"
        amap = "0:a?"
        cmd = [_bin("ffmpeg"), "-y", "-loglevel", "error"] + inputs + ["-filter_complex", fc, "-map", "[out]", "-map", amap,
               "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", out]
        subprocess.run(cmd, check=True)
        return out
    audio = _has_audio(video)
    info = probe(video)
    w, h = info["w"] // 2 * 2, info["h"] // 2 * 2
    inputs, parts, cat = [], [], ""
    for i, (a, b) in enumerate(segs):
        inputs += ["-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", video]
        parts.append(f"[{i}:v]setpts=PTS-STARTPTS,fps=30,scale={w}:{h},setsar=1[v{i}]")
        if audio:
            d = b - a
            parts.append(f"[{i}:a]asetpts=PTS-STARTPTS,aresample=48000,afade=t=in:d=0.08,"
                         f"afade=t=out:st={max(0.0, d - 0.12):.2f}:d=0.12[a{i}]")
        cat += f"[v{i}]" + (f"[a{i}]" if audio else "")
    parts.append(f"{cat}concat=n={len(segs)}:v=1:a={1 if audio else 0}[out]" + ("[aout]" if audio else ""))
    cmd = [_bin("ffmpeg"), "-y", "-loglevel", "error"] + inputs + ["-filter_complex", ";".join(parts), "-map", "[out]"]
    if audio:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p", out]
    subprocess.run(cmd, check=True)
    return out


def _broll(story: dict, segs, video: str, img_dir: str | None, total: float) -> list[dict]:
    """자막에 맞춰 영상 칸을 잠깐 덮는 보조 화면(같은 영상의 다른 장면 또는 찾은 사진). 소리는 원래 말이 계속 나온다."""
    n_img = len(os.listdir(img_dir)) if img_dir and os.path.isdir(img_dir) else 0
    out = []
    for b in story.get("broll") or []:
        if not isinstance(b, dict):
            continue
        a, z = _to_out(segs, float(b.get("start", -1) or -1)), _to_out(segs, float(b.get("end", -1) or -1))
        if a is None or z is None or z - a < 1.0:
            continue
        z = min(z, a + 6.0, total)
        if out and a < out[-1]["z"]:
            continue
        ii = b.get("image_index")
        if isinstance(ii, int) and 0 <= ii < n_img:
            out.append({"a": a, "z": z, "img": os.path.join(img_dir, f"{ii:02d}.jpg")})
        elif b.get("frame") not in (None, ""):
            out.append({"a": a, "z": z, "src": float(b["frame"])})
    return out


def _broll_filters(items, video: str, inputs: list, last: str, w: int, h: int) -> tuple[str, str]:
    """[last] 영상 칸(w×h) 위에 보조 화면을 정해진 시간에만 겹친다."""
    fc = ""
    for j, it in enumerate(items):
        d = it["z"] - it["a"]
        if "img" in it:
            inputs += ["-loop", "1", "-t", f"{d:.2f}", "-i", it["img"]]
            k = sum(1 for x in inputs if x == "-i") - 1
            fc += (f";[{k}:v]fps=30,scale={int(w * 1.08)}:{int(h * 1.08)}:force_original_aspect_ratio=increase,"
                   f"crop={w}:{h}:x='(iw-{w})/2*(1-t/{d:.2f})':y='(ih-{h})/2',setsar=1,"
                   f"setpts=PTS-STARTPTS+{it['a']:.2f}/TB[br{j}]")
        else:
            inputs += ["-ss", f"{it['src']:.2f}", "-t", f"{d:.2f}", "-i", video]
            k = sum(1 for x in inputs if x == "-i") - 1
            band = "crop=iw:ih*0.78:0:0," if h < w else ""  # 가로 영상은 본편과 똑같이 아래 자막 띠를 잘라 냄
            fc += (f";[{k}:v]fps=30,{band}scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,"
                   f"setpts=PTS-STARTPTS+{it['a']:.2f}/TB[br{j}]")
        fc += f";[{last}][br{j}]overlay=0:0:eof_action=pass:enable='between(t,{it['a']:.2f},{it['z']:.2f})'[bo{j}]"
        last = f"bo{j}"
    return fc, last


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
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)


def render_video_post(story: dict, video: str, out_dir: str, brand: str, cover_img: Image.Image | None = None,
                      img_dir: str | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    info = probe(video)
    portrait = (info.get("h") or 0) > (info.get("w") or 1) * 1.1  # 세로 영상(쇼츠·직캠 등)은 화면을 꽉 채움
    segs = _segments(story, info["dur"])
    s = segs[0][0]
    t = sum(b - a for a, b in segs)
    cut = _cut(video, segs, os.path.join(out_dir, "_cut.mp4"))
    brolls = _broll(story, segs, video, img_dir, t)

    # 1) 표지
    if cover_img is None:
        cf = story.get("cover_frame")
        cover_img = frame_at(video, float(cf) if cf not in (None, "") else s + min(2.0, t / 2))
        if cover_img.width > cover_img.height:  # 가로 영상: 아래쪽 자막 줄을 잘라 제목과 겹치지 않게
            cover_img = cover_img.crop((0, 0, cover_img.width, int(cover_img.height * 0.8)))
    cover = one_card(story["cover_headline"], cover_img, brand, 1080, PHOTO_H)
    cover_path = os.path.join(out_dir, "card_01.png")
    cover.save(cover_path, optimize=True)

    src = ["-i", cut]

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
    if portrait:
        fc = "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30[v]"
        bfc, vl = _broll_filters(brolls, video, inputs, "v", 1080, 1920)
        fc += bfc + f";[{vl}][1:v]overlay=0:0:shortest=1[c1]"
    else:
        fc = (f"[0:v]crop=w='min(iw\\,ih*0.78*{VID_AR})':h='min(ih*0.78\\,iw/{VID_AR})':"
              "x='(iw-ow)/2':y='max(0\\,(ih*0.78-oh)*0.4)',"
              f"scale=1080:{VID_H},setsar=1,fps=30[v]")
        bfc, vl = _broll_filters(brolls, video, inputs, "v", 1080, VID_H)
        fc += bfc + (f";color=c=black:s=1080x1920:r=30[bg];[bg][{vl}]overlay=0:{VID_Y}:shortest=1[c0];"
                     "[c0][1:v]overlay=0:0:shortest=1[c1]")
    last = "c1"
    for i, c in enumerate(caps):
        a = _to_out(segs, float(c.get("start", 0) or 0))
        z = _to_out(segs, float(c.get("end", 0) or 0))
        if a is None:
            continue
        if z is None or z <= a:
            z = min(t, a + 4)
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

    # 4) 릴스 커버(프로필 격자 썸네일, issue.snack형). 격자는 가운데 3:4(y 240~1680)만 보이므로 전부 그 안에 배치:
    #    위 사진 → 사진 아래 걸친 인용 말풍선 → 흰 큰 제목 3줄 → 작은 로고
    reel_cover = os.path.join(out_dir, "reel_cover.png")
    cf = story.get("cover_frame")
    fr = frame_at(video, float(cf) if cf not in (None, "") else s + min(2.0, t / 2))
    if fr.width > fr.height:
        fr = fr.crop((0, 0, fr.width, int(fr.height * 0.8)))
    render_reel_cover(fr, story, brand).save(reel_cover, optimize=True)
    try:
        os.remove(cut)
    except OSError:
        pass
    return {"cards": [cover_path, card_mp4], "reel": reel, "reel_cover": reel_cover}


MARGIN = 70
VID_Y, VID_H = 600, 652
VID_AR = round(1080 / VID_H, 4)


SAFE_TOP, SAFE_BOT = 240, 1680  # 프로필 격자(3:4)에 보이는 범위


def render_reel_cover(photo: Image.Image, story: dict, brand: str) -> Image.Image:
    c = Image.new("RGB", (1080, 1920), (0, 0, 0))
    ph_h = 760
    c.paste(cover_crop(photo.convert("RGB"), 1080, ph_h, 0.3), (0, SAFE_TOP))
    d = ImageDraw.Draw(c)
    # 인용 말풍선: 흰 바탕 + 빨간 테두리, 사진 아래 끝에 걸쳐 오른쪽 정렬
    q = (story.get("thumb_quote") or "").strip().strip('"\u201c\u201d')
    if not q:
        cap = next((x for x in story.get("captions") or [] if isinstance(x, dict) and x.get("quote")), None)
        if cap:
            q = cap["quote"].replace("[[", "").replace("]]", "").replace("\n", " ").strip().strip('"\u201c\u201d')
    if q:
        if len(q) > 22:
            q = q[:21] + "…"
        f = font(800, 34)
        txt = f"\u201c{q}\u201d"
        tw = f.getlength(txt)
        x1, yc = 1080 - 48, SAFE_TOP + ph_h
        d.rectangle([x1 - tw - 36, yc - 34, x1, yc + 34], fill=WHITE, outline=RED, width=4)
        d.text((x1 - 18, yc), txt, font=f, fill=(0, 0, 0), anchor="rm")
    title = (story.get("thumb_title") or story.get("reel_title") or story.get("cover_headline") or "").strip()
    y_top = SAFE_TOP + ph_h + 70
    b = None
    for k in (1.0, 0.92, 0.85, 0.78, 0.72):
        b = block(title, int(80 * k), int(104 * k), 1080 - 2 * 60, w=800, bold_w=900, color=WHITE)
        if len(b.lines) <= 4 and y_top + 46 * k + b.span + 46 * k <= SAFE_BOT - 150:
            break
    draw_block(d, b, y_top + b.size * 0.6, x=60)
    brand_mark(c, brand, 26, SAFE_BOT - 90, cx=540)
    return c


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