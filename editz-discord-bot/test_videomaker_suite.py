"""Standalone tests for videomaker.py — no network, no PIL needed.

Run: ~/workspace/editz-agents-discord/.venv/bin/python \
         ~/workspace/.tmp/test-snippets-videomaker.py
"""
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import wave
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from videomaker import (  # noqa: E402
    VideoMakerError,
    assemble_video,
    build_captions_from_script,
    ffmpeg_exe,
    probe_audio_seconds,
)

PASSES = 0
FAILS = 0
FAIL_NAMES = []


def check(name, cond, extra=""):
    global PASSES, FAILS
    if cond:
        PASSES += 1
        print(f"  PASS: {name}")
    else:
        FAILS += 1
        FAIL_NAMES.append(name)
        print(f"  FAIL: {name} {extra}")


# ---------------------------------------------------------------------------
# Test-input generators (no network, no PIL)
# ---------------------------------------------------------------------------

def make_png(width, height, rgb):
    """Minimal truecolour PNG via zlib+struct."""
    def chunk(ctype, data):
        c = struct.pack(">I", len(data)) + ctype + data
        return c + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(
        b"\x00" + bytes(rgb) * width for _ in range(height)
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def make_tone_wav(seconds, freq=440.0, rate=22050):
    """Sine-tone WAV bytes (ffmpeg reads WAV fine; real input is MP3)."""
    frames = int(seconds * rate)
    buf = bytearray()
    for i in range(frames):
        v = int(12000 * math.sin(2 * math.pi * freq * i / rate))
        buf += struct.pack("<h", v)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        path = tf.name
    try:
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(buf))
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        os.unlink(path)


def make_test_clip(seconds=5.0):
    """Tiny mp4 via lavfi testsrc, using the same ffmpeg binary."""
    exe = ffmpeg_exe()
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        path = tf.name
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-y", "-nostdin",
             "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=640x360:rate=30",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-500:]
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        os.unlink(path)


# ---------------------------------------------------------------------------
# ffmpeg -i inspection helpers
# ---------------------------------------------------------------------------

def ffprobe_like(data):
    """Run ffmpeg -i on bytes; return (duration_s, has_video, has_audio,
    (w, h) or None). Parses stderr text."""
    exe = ffmpeg_exe()
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tf.write(data)
        path = tf.name
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-i", path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
        )
        err = proc.stderr.decode("utf-8", "replace")
    finally:
        os.unlink(path)
    dur = None
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    has_video = "Video:" in err
    has_audio = "Audio:" in err
    res = None
    # Resolution appears after the pixel format, e.g. "yuv420p, 1080x1920".
    # (A naive (\d+)x(\d+) also matches the codec tag "0x31637661".)
    mv = re.search(r", (\d+)x(\d+)", err)
    if mv:
        res = (int(mv.group(1)), int(mv.group(2)))
    return dur, has_video, has_audio, res


def subtitles_filter_available():
    exe = ffmpeg_exe()
    proc = subprocess.run(
        [exe, "-hide_banner", "-filters"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
    )
    return b" subtitles " in proc.stdout or b" subtitles" in proc.stdout


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def main():
    print("== videomaker tests ==")
    print(f"ffmpeg: {ffmpeg_exe()}")
    print(f"subtitles filter present: {subtitles_filter_available()}")

    img_red = make_png(640, 360, (200, 30, 30))
    img_blue = make_png(800, 600, (30, 60, 200))
    img_green = make_png(400, 400, (30, 180, 60))

    # (1) images-only assembly
    print("-- (1) images-only --")
    try:
        out, burned = assemble_video(
            [{"kind": "image", "data": img_red, "duration": None},
             {"kind": "image", "data": img_blue, "duration": None}],
            target_seconds=16.0,
        )
        check("images-only: non-empty mp4 bytes",
              isinstance(out, bytes) and len(out) > 1000, f"len={len(out)}")
        check("images-only: under 25 MB", len(out) < 25 * 1024 * 1024,
              f"len={len(out)}")
        dur, hv, ha, res = ffprobe_like(out)
        check("images-only: has video stream", hv)
        check("images-only: 1080x1920", res == (1080, 1920), f"res={res}")
        check("images-only: duration ~16s",
              dur is not None and abs(dur - 16.0) <= 1.5, f"dur={dur}")
        check("images-only: no audio track", not ha)
    except Exception as e:  # noqa: BLE001
        check(f"images-only: no exception ({type(e).__name__}: {e})", False)

    # (2) images + narration audio
    print("-- (2) images + narration --")
    try:
        narration = make_tone_wav(16.0, freq=440.0)
        out, burned = assemble_video(
            [{"kind": "image", "data": img_red, "duration": None},
             {"kind": "image", "data": img_green, "duration": None}],
            audio_bytes=narration,
        )
        dur, hv, ha, res = ffprobe_like(out)
        check("narration: non-empty output", len(out) > 1000)
        check("narration: has audio stream", ha)
        check("narration: duration matches audio ~16s",
              dur is not None and abs(dur - 16.0) <= 1.5, f"dur={dur}")
        check("narration: 1080x1920", res == (1080, 1920), f"res={res}")
    except Exception as e:  # noqa: BLE001
        check(f"narration: no exception ({type(e).__name__}: {e})", False)

    # (3) images + narration + music
    print("-- (3) narration + music --")
    try:
        narration = make_tone_wav(16.0, freq=440.0)
        music = make_tone_wav(8.0, freq=220.0)
        out, burned = assemble_video(
            [{"kind": "image", "data": img_blue, "duration": None}],
            audio_bytes=narration, music_bytes=music,
        )
        dur, hv, ha, res = ffprobe_like(out)
        check("music mix: non-empty output", len(out) > 1000)
        check("music mix: has audio stream", ha)
        check("music mix: duration ~16s",
              dur is not None and abs(dur - 16.0) <= 1.5, f"dur={dur}")
    except Exception as e:  # noqa: BLE001
        check(f"music mix: no exception ({type(e).__name__}: {e})", False)

    # (4) captions burn-in
    print("-- (4) captions --")
    try:
        caps = build_captions_from_script(
            "Hello world, this is a test of the caption system. "
            "It should burn text onto the video.", 16.0)
        check("captions: built non-empty list", len(caps) > 0)
        out, burned = assemble_video(
            [{"kind": "image", "data": img_red, "duration": None}],
            audio_bytes=make_tone_wav(16.0, freq=330.0),
            captions=caps,
        )
        dur, hv, ha, res = ffprobe_like(out)
        if subtitles_filter_available():
            check("captions: burned (filter available)", burned is True,
                  f"burned={burned}")
        else:
            check("captions: not burned, video still assembles",
                  burned is False and len(out) > 1000, f"burned={burned}")
        check("captions: video valid", hv and dur is not None
              and abs(dur - 16.0) <= 1.5, f"dur={dur}")
    except Exception as e:  # noqa: BLE001
        check(f"captions: no exception ({type(e).__name__}: {e})", False)

    # (5) clip segment
    print("-- (5) clip segment --")
    try:
        clip = make_test_clip(5.0)
        out, burned = assemble_video(
            [{"kind": "clip", "data": clip, "duration": 4.0},
             {"kind": "image", "data": img_blue, "duration": None}],
            target_seconds=16.0,
        )
        dur, hv, ha, res = ffprobe_like(out)
        check("clip: non-empty output", len(out) > 1000)
        check("clip: has video stream", hv)
        check("clip: 1080x1920", res == (1080, 1920), f"res={res}")
        check("clip: duration ~16s",
              dur is not None and abs(dur - 16.0) <= 1.5, f"dur={dur}")
    except Exception as e:  # noqa: BLE001
        check(f"clip: no exception ({type(e).__name__}: {e})", False)

    # (6) build_captions_from_script chunking
    print("-- (6) caption chunking --")
    caps = build_captions_from_script(
        "First sentence here. Second sentence is a bit longer than the "
        "first one, and it keeps going for a while. Third sentence adds "
        "even more words so the text cannot fit on two short lines. "
        "Fourth and final sentence wraps it all up nicely.", 10.0)
    check("chunking: returns chunks", len(caps) >= 2, f"n={len(caps)}")
    ok_lines = all(
        all(len(line) <= 42 for line in c["text"].split("\n"))
        and len(c["text"].split("\n")) <= 2 for c in caps
    )
    check("chunking: <=42 chars/line, <=2 lines", ok_lines)
    check("chunking: starts at 0", caps and caps[0]["start"] == 0.0)
    check("chunking: ends at total",
          caps and abs(caps[-1]["end"] - 10.0) < 0.01, f"end={caps[-1]['end'] if caps else None}")
    check("chunking: sequential, no gaps",
          all(abs(caps[i]["end"] - caps[i + 1]["start"]) < 0.01
              for i in range(len(caps) - 1)))
    check("chunking: empty input -> []",
          build_captions_from_script("   ", 5.0) == [])
    check("chunking: empty input (None-ish) -> []",
          build_captions_from_script("", 5.0) == [])

    # (7) probe_audio_seconds
    print("-- (7) probe_audio_seconds --")
    tone = make_tone_wav(3.0, freq=440.0)
    got = probe_audio_seconds(tone)
    check("probe: 3s tone -> ~3.0s",
          got is not None and abs(got - 3.0) < 0.2, f"got={got}")
    check("probe: garbage bytes -> None",
          probe_audio_seconds(b"not audio at all") is None)
    check("probe: empty bytes -> None", probe_audio_seconds(b"") is None)

    # (8) empty segments raises
    print("-- (8) empty segments --")
    try:
        assemble_video([])
        check("empty segments raises VideoMakerError", False)
    except VideoMakerError as e:
        check("empty segments raises VideoMakerError", True)
        check("empty segments message mentions visual",
              "visual" in str(e) or "photo" in str(e), f"msg={e}")
    except Exception as e:  # noqa: BLE001
        check(f"empty segments raises VideoMakerError (got {type(e).__name__})", False)

    # (9) garbage image bytes raise VideoMakerError (no crash)
    print("-- (9) garbage image --")
    try:
        assemble_video([{"kind": "image", "data": b"\x00\x01\x02garbage",
                         "duration": None}], target_seconds=16.0)
        check("garbage image raises VideoMakerError", False)
    except VideoMakerError:
        check("garbage image raises VideoMakerError", True)
    except Exception as e:  # noqa: BLE001
        check(f"garbage image raises VideoMakerError (got {type(e).__name__}: {e})", False)

    print(f"\n== summary: {PASSES} passed, {FAILS} failed ==")
    if FAIL_NAMES:
        print("failed:", "; ".join(FAIL_NAMES))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
