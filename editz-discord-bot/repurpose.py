# -*- coding: utf-8 -*-
"""
Repurpose (Surprise B) — lomba video theke 3-ta Shorts katar jonno.

- pick_segments(duration, transcript_cues) -> 3 segments:
    1. HOOK — prothom 15 sec (viewer dhore rakhar jaiga).
    2-3. PEAK — video-r baki ongshe chhorano 2-ta best moment,
    transcript cue-r kachakachi snap kora hoy.
- cut_shorts(video_bytes, segments, ffmpeg_fn) -> [(mp4_bytes, caption)]:
  prottek segment 1080x1920-e crop/scale + caption burn kora hoy.
  ffmpeg runner inject kora jay; default imageio-ffmpeg-er moto
  (videomaker.py-er ffmpeg_exe()-er moto kore khuje ney).
- Failure LOUD: VideoMakerError raise hoy — kokhono silent skip na,
  kokhono khali list diye fake success na.

NOTE (integration-er jonno): segment timing-e duration lagbe — ashol
video-r duration ffmpeg -i diye probe kore nite hobe (bot.py paste
block-e ei kotha-ta lekha ache).
"""

import os
import subprocess
import tempfile

try:
    from videomaker import VideoMakerError
except Exception:  # videomaker import na hole local fallback
    class VideoMakerError(Exception):
        """Hard failure cutting shorts (human-readable reason)."""


SHORT_COUNT = 3
HOOK_SECONDS = 15.0
SEGMENT_SECONDS = 15.0
WIDTH = 1080
HEIGHT = 1920

# 1080x1920-e crop/scale (vertical Shorts) — videomaker-er moto.
_SCALE_CROP = (
    f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
    f"crop={WIDTH}:{HEIGHT},setsar=1,format=yuv420p"
)


def _clamp_segment(start, length, duration):
    """Segment-ke [0, duration]-er modhye rakho; length kom holeo cholbe."""
    duration = float(duration)
    start = max(0.0, min(float(start), max(0.0, duration - 1.0)))
    end = min(duration, start + float(length))
    if end - start < 1.0:
        # Duration khub chhoto hole ja ache tai nao.
        start = 0.0
        end = duration
    return {"start": round(start, 3), "end": round(end, 3)}


def _nearest_cue(target, cues):
    """`target` sec-er sobcheye kachher cue time-ta dao (10s-er modhye).

    Cue: {"time": seconds, "text": "..."}. 10s-er baire hole None.
    """
    best = None
    for cue in cues or []:
        try:
            t = float((cue or {}).get("time"))
        except (TypeError, ValueError):
            continue
        if best is None or abs(t - target) < abs(best[0] - target):
            best = (t, str((cue or {}).get("text") or ""))
    if best and abs(best[0] - target) <= 10.0:
        return best
    return None


def pick_segments(duration, transcript_cues=None):
    """3-ta Shorts segment bacho.

    duration: ashol video-r length (seconds). transcript_cues:
    [{"time": sec, "text": "..."}] — peak moment-er hint.
    Returns [{"start", "end", "label", "caption"}] x 3, start onujayi sorted.
    Khali/invalid duration hole ValueError (caller-ke LOUDLY janate).
    """
    try:
        duration = float(duration)
    except (TypeError, ValueError):
        raise ValueError("video-r duration thik moto dao")
    if duration <= 0:
        raise ValueError("video-r duration thik moto dao")
    cues = list(transcript_cues or [])

    segments = []
    # 1. HOOK — prothom 15 sec.
    hook = _clamp_segment(0.0, HOOK_SECONDS, duration)
    hook.update({"label": "hook",
                 "caption": "Hook — prothom 15 sec"})
    segments.append(hook)

    # 2-3. PEAK — 1/3 ar 2/3 point-e, cue-r kachhe snap kore.
    for i, frac in enumerate((1 / 3, 2 / 3), start=1):
        target = duration * frac
        cue = _nearest_cue(target, cues)
        if cue:
            start = cue[0]
            caption = cue[1] or f"Peak {i}"
        else:
            start = target
            caption = f"Peak {i}"
        # Segment jeno hook-er sathe overlap na kore.
        start = max(start, hook["end"] + 1.0)
        seg = _clamp_segment(start, SEGMENT_SECONDS, duration)
        seg.update({"label": f"peak_{i}", "caption": caption})
        segments.append(seg)

    segments.sort(key=lambda s: s["start"])
    return segments


def _default_ffmpeg_runner(video_bytes, segment, caption):
    """ffmpeg diye ekta segment kato: 1080x1920 + caption burn.

    Returns mp4 bytes. Failure hole VideoMakerError.
    Caption burn: drawtext (font na pele caption chara-i encode hoy,
    kintu segment-ta toiri hoy — caption missing holeo video thake).
    """
    exe = None
    try:
        import imageio_ffmpeg
        path = imageio_ffmpeg.get_ffmpeg_exe()
        if path and os.path.isfile(path):
            exe = path
    except Exception:
        pass
    if not exe:
        import shutil
        exe = shutil.which("ffmpeg")
    if not exe:
        raise VideoMakerError("ffmpeg paoa jayni — Shorts kata jabe na")
    start = float(segment["start"])
    length = max(1.0, float(segment["end"]) - start)
    safe_caption = (caption or "").replace("'", "").replace(":", " ")
    safe_caption = " ".join(safe_caption.split())[:80]
    vf = _SCALE_CROP
    if safe_caption:
        vf += (f",drawtext=text='{safe_caption}':fontsize=48:"
               "fontcolor=white:borderw=2:bordercolor=black:"
               "x=(w-text_w)/2:y=h-220")
    with tempfile.TemporaryDirectory(prefix="repurpose_") as tmp:
        src = os.path.join(tmp, "in.mp4")
        out = os.path.join(tmp, "out.mp4")
        with open(src, "wb") as fh:
            fh.write(video_bytes)
        cmd = [exe, "-y", "-nostdin", "-ss", f"{start:.3f}",
               "-i", src, "-t", f"{length:.3f}",
               "-vf", vf, "-c:v", "libx264", "-crf", "23",
               "-preset", "veryfast", "-pix_fmt", "yuv420p",
               "-an", out]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=300)
        except subprocess.TimeoutExpired:
            raise VideoMakerError("Shorts kata-r somoy ffmpeg timeout holo")
        except OSError as exc:
            raise VideoMakerError(f"ffmpeg chalate parlam na ({exc})")
        if (proc.returncode != 0 or not os.path.isfile(out)
                or os.path.getsize(out) == 0):
            tail = (proc.stderr.decode(errors="ignore").strip()
                    .splitlines() or [""])
            raise VideoMakerError(
                "Shorts kata jayni (ffmpeg fail)"
                + (f" — {tail[-1]}" if tail[-1] else ""))
        with open(out, "rb") as fh:
            return fh.read()


def cut_shorts(video_bytes, segments, ffmpeg_fn=None):
    """Prottek segment theke ekta 1080x1920 Shorts banao.

    Returns [(mp4_bytes, caption)] — segment-er order-e.
    ffmpeg_fn(video_bytes, segment, caption) -> mp4 bytes (injected,
    test-er jonno); default imageio-ffmpeg runner.
    Ekta segment-o fail korle VideoMakerError raise hoy — kono silent
    skip na, kono fake success na.
    """
    if not video_bytes:
        raise VideoMakerError("video bytes dao ni — Shorts kata jabe na")
    if not segments:
        raise VideoMakerError("kono segment dao ni — Shorts kata jabe na")
    runner = ffmpeg_fn or _default_ffmpeg_runner
    out = []
    for i, segment in enumerate(segments, 1):
        caption = str((segment or {}).get("caption") or "")
        try:
            data = runner(video_bytes, segment, caption)
        except VideoMakerError:
            raise
        except Exception as exc:
            raise VideoMakerError(
                f"Short {i} kata jayni ({exc})")
        if not data:
            raise VideoMakerError(
                f"Short {i} khali file dilo — kata jayni")
        out.append((data, caption))
    return out
