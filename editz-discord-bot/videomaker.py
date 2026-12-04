"""Video assembler for the Editz Agents Discord bot.

Takes image/clip segments + optional narration/music audio + captions and
produces a vertical 1080x1920 H.264/AAC .mp4.

No network access. ffmpeg comes from imageio-ffmpeg (static binary, same
approach as voice_chat.ffmpeg_exe()) with a system-ffmpeg fallback. There is
no ffprobe guarantee, so durations are parsed from ``ffmpeg -i`` stderr.

Public API:
    VideoMakerError            - raised on hard failure (human-readable reason)
    build_captions_from_script - pure function, splits script text into chunks
    probe_audio_seconds        - duration of audio bytes via ffmpeg, or None
    assemble_video             - (mp4_bytes, captions_burned) tuple
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile

__all__ = [
    "VideoMakerError",
    "build_captions_from_script",
    "probe_audio_seconds",
    "assemble_video",
    "ffmpeg_exe",
]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

WIDTH = 1080
HEIGHT = 1920
FPS = 30
CRF = 23
AUDIO_BITRATE = "128k"
MIN_SECONDS = 15.0
MAX_SECONDS = 90.0
DEFAULT_SEGMENT_SECONDS = 3.0
MAX_CAPTION_LINE = 42
MAX_CAPTION_LINES = 2
CAPTION_CHUNK_SECONDS = 2.5  # target only; actual chunk time = total / n_chunks
MUSIC_VOLUME = 0.15
_FFMPEG_TIMEOUT = 300


class VideoMakerError(Exception):
    """Hard failure assembling a video (human-readable reason)."""


# ---------------------------------------------------------------------------
# ffmpeg discovery (mirrors voice_chat.ffmpeg_exe())
# ---------------------------------------------------------------------------

def ffmpeg_exe():
    """Path to a usable ffmpeg binary, or None.

    imageio-ffmpeg (pip) ships a static binary — the primary source on
    Render. Falls back to a system ffmpeg if one exists.
    """
    try:
        import imageio_ffmpeg

        path = imageio_ffmpeg.get_ffmpeg_exe()
        if path and os.path.isfile(path):
            return path
    except Exception:
        pass
    return shutil.which("ffmpeg")


def _require_ffmpeg():
    exe = ffmpeg_exe()
    if not exe:
        raise VideoMakerError("ffmpeg paoa jayni — video banano jabe na")
    return exe


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):([\d.]+)")


def _parse_duration_seconds(stderr_text):
    """Parse 'Duration: HH:MM:SS.cs' from ffmpeg -i output, or None."""
    if not stderr_text:
        return None
    m = _DURATION_RE.search(stderr_text)
    if not m:
        return None
    try:
        hours = int(m.group(1))
        minutes = int(m.group(2))
        seconds = float(m.group(3))
    except ValueError:
        return None
    return hours * 3600.0 + minutes * 60.0 + seconds


def _run_ffmpeg(exe, args, timeout=_FFMPEG_TIMEOUT):
    """Run ffmpeg; return (returncode, stderr). Never raises on ffmpeg error.

    A timeout is reported as a failure (rc 1) instead of propagating, so
    callers can turn it into a VideoMakerError.
    """
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-y", "-nostdin"] + args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
        return proc.returncode, proc.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 1, "ffmpeg timed out"


# ---------------------------------------------------------------------------
# Captions
# ---------------------------------------------------------------------------

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+")
_WORD_SPLIT_RE = re.compile(r"\s+")


def _split_long_word(word, limit):
    """Hard-split a single word longer than the line limit."""
    return [word[i:i + limit] for i in range(0, len(word), limit)] or [word]


def build_captions_from_script(script_text: str, total_seconds: float) -> list[dict]:
    """Split script text into caption chunks.

    Sentences are split first, then words are packed so each chunk is at most
    2 lines of at most 42 characters each (lines joined with "\\n"). Chunks
    are laid out sequentially from 0, each lasting total_seconds / n_chunks.
    Pure function — no ffmpeg, never raises. Empty input -> [].
    """
    try:
        if not script_text or not str(script_text).strip():
            return []
        if not total_seconds or float(total_seconds) <= 0:
            return []
        total_seconds = float(total_seconds)

        text = " ".join(str(script_text).split())
        sentences = [s for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]

        chunks = []          # list of list-of-lines
        cur_lines = [""]     # lines of the chunk being built

        def flush():
            nonlocal cur_lines
            lines = [ln for ln in cur_lines if ln]
            if lines:
                chunks.append(lines)
            cur_lines = [""]

        for sentence in sentences:
            for word in _WORD_SPLIT_RE.split(sentence):
                if not word:
                    continue
                for piece in _split_long_word(word, MAX_CAPTION_LINE):
                    line = cur_lines[-1]
                    add = piece if not line else line + " " + piece
                    if len(add) <= MAX_CAPTION_LINE:
                        cur_lines[-1] = add
                    elif len(cur_lines) < MAX_CAPTION_LINES:
                        cur_lines.append(piece)
                    else:
                        flush()
                        cur_lines = [piece]
        flush()

        if not chunks:
            return []
        chunk_dur = total_seconds / len(chunks)
        out = []
        for i, lines in enumerate(chunks):
            out.append({
                "start": round(i * chunk_dur, 3),
                "end": round((i + 1) * chunk_dur, 3),
                "text": "\n".join(lines),
            })
        # Make the last chunk end exactly on the total.
        out[-1]["end"] = round(total_seconds, 3)
        return out
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Audio probing
# ---------------------------------------------------------------------------

def probe_audio_seconds(audio_bytes: bytes) -> float | None:
    """Duration in seconds of audio bytes, or None when unparsable.

    Writes the bytes to a temp file and parses ``ffmpeg -i`` stderr.
    Never raises.
    """
    try:
        if not audio_bytes:
            return None
        exe = ffmpeg_exe()
        if not exe:
            return None
        with tempfile.TemporaryDirectory(prefix="vm_probe_") as tmp:
            path = os.path.join(tmp, "audio.bin")
            with open(path, "wb") as fh:
                fh.write(audio_bytes)
            _rc, stderr = _run_ffmpeg(exe, ["-i", path], timeout=60)
            return _parse_duration_seconds(stderr)
    except Exception:
        return None


def probe_video_seconds(video_bytes: bytes) -> float | None:
    """Duration in seconds of video bytes, or None when unparsable.

    Same ffmpeg -i stderr parse as probe_audio_seconds. Used by
    !repurpose so peak segments land on the REAL duration instead of
    assuming 60s. Never raises.
    """
    try:
        if not video_bytes:
            return None
        exe = ffmpeg_exe()
        if not exe:
            return None
        with tempfile.TemporaryDirectory(prefix="vm_probe_") as tmp:
            path = os.path.join(tmp, "video.bin")
            with open(path, "wb") as fh:
                fh.write(video_bytes)
            _rc, stderr = _run_ffmpeg(exe, ["-i", path], timeout=60)
            return _parse_duration_seconds(stderr)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# SRT writing
# ---------------------------------------------------------------------------

def _srt_timestamp(seconds):
    seconds = max(0.0, float(seconds))
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _write_srt(captions, path):
    with open(path, "w", encoding="utf-8") as fh:
        for i, cap in enumerate(captions, 1):
            start = float(cap.get("start", 0.0))
            end = float(cap.get("end", start + 1.0))
            if end <= start:
                end = start + 0.5
            text = str(cap.get("text", "")).strip()
            if not text:
                continue
            fh.write(f"{i}\n{_srt_timestamp(start)} --> {_srt_timestamp(end)}\n")
            fh.write(text.replace("\r\n", "\n").replace("\r", "\n"))
            fh.write("\n\n")


def _escape_subtitles_path(path):
    """Escape a file path for the ffmpeg subtitles filter argument."""
    return (
        path.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace(",", "\\,")
    )


# ---------------------------------------------------------------------------
# Segment normalisation
# ---------------------------------------------------------------------------

_SCALE_PAD = (
    f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
    f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
    "setsar=1,format=yuv420p"
)


def _encode_segment(exe, seg, duration, tmpdir, index):
    """Encode one image/clip segment to a normalised 1080x1920 mp4.

    Returns the path of the intermediate file. Raises VideoMakerError.
    """
    kind = seg["kind"]
    data = seg["data"]
    src_ext = ".png" if kind == "image" else ".mp4"
    src = os.path.join(tmpdir, f"seg{index}_src{src_ext}")
    out = os.path.join(tmpdir, f"seg{index}.mp4")
    with open(src, "wb") as fh:
        fh.write(data)

    # Fast decodability probe: decode one frame only. A corrupt image
    # under `-loop 1` can make ffmpeg spin instead of failing, so this
    # cheap check turns garbage input into a quick, clean error.
    rc, _stderr = _run_ffmpeg(
        exe, ["-i", src, "-frames:v", "1", "-f", "null", "-"], timeout=30
    )
    if rc != 0:
        raise VideoMakerError(
            f"segment {index + 1} ({kind}) khola jayni — file ta thik ache kina dekho"
        )

    if kind == "image":
        cmd = [
            "-loop", "1", "-framerate", str(FPS), "-i", src,
            "-t", f"{duration:.3f}",
            "-vf", _SCALE_PAD,
            "-r", str(FPS),
            "-c:v", "libx264", "-crf", str(CRF), "-preset", "veryfast",
            "-an", out,
        ]
    else:  # clip
        cmd = [
            "-i", src,
            "-t", f"{duration:.3f}",
            "-vf", f"{_SCALE_PAD},fps={FPS}",
            "-r", str(FPS),
            "-c:v", "libx264", "-crf", str(CRF), "-preset", "veryfast",
            "-an", out,
        ]
    rc, stderr = _run_ffmpeg(exe, cmd)
    if rc != 0 or not os.path.isfile(out) or os.path.getsize(out) == 0:
        tail = (stderr or "").strip().splitlines()[-1:] if stderr else []
        detail = (" — " + tail[0]) if tail else ""
        raise VideoMakerError(
            f"segment {index + 1} ({kind}) encode korte parini{detail}"
        )
    return out


def _concat_segments(exe, part_paths, tmpdir):
    """Concatenate normalised segments (same codec/params) into one mp4."""
    list_path = os.path.join(tmpdir, "concat.txt")
    with open(list_path, "w", encoding="utf-8") as fh:
        for p in part_paths:
            fh.write(f"file '{p}'\n")
    out = os.path.join(tmpdir, "concat.mp4")
    rc, stderr = _run_ffmpeg(
        exe,
        ["-f", "concat", "-safe", "0", "-i", list_path,
         "-c", "copy", out],
    )
    if rc != 0 or not os.path.isfile(out) or os.path.getsize(out) == 0:
        raise VideoMakerError("clip gulo jora dite parini (concat failed)")
    return out


# ---------------------------------------------------------------------------
# Final assembly
# ---------------------------------------------------------------------------

def _final_pass(exe, video_path, audio_path, music_path, srt_path,
                total_seconds, out_path):
    """Mux video + audio (+ optional burned captions). Returns (rc, stderr).

    Inputs: 0 = concat video (no audio), 1 = narration (optional),
    2 = music (optional, stream-looped). Captions are burned with the
    subtitles filter when srt_path is given.
    """
    args = ["-i", video_path]
    if audio_path:
        args += ["-i", audio_path]
    if music_path:
        args += ["-stream_loop", "-1", "-i", music_path]

    # Stream indices: video is 0; narration is 1 if present; music is
    # 1 (no narration) or 2 (with narration).
    audio_idx = 1 if audio_path else None
    music_idx = (2 if audio_path else 1) if music_path else None

    total = f"{total_seconds:.3f}"
    filters = []
    video_label = "0:v"
    if srt_path:
        filters.append(
            f"[0:v]subtitles='{_escape_subtitles_path(srt_path)}'[v]"
        )
        video_label = "[v]"

    audio_label = None
    if audio_idx is not None and music_idx is not None:
        filters.append(
            f"[{audio_idx}:a]volume=1.0,atrim=0:{total},"
            f"apad=whole_dur={total},asetpts=PTS-STARTPTS[a0]"
        )
        filters.append(
            f"[{music_idx}:a]volume={MUSIC_VOLUME},atrim=0:{total},"
            f"asetpts=PTS-STARTPTS[a1]"
        )
        filters.append("[a0][a1]amix=inputs=2:duration=first:normalize=0[aout]")
        audio_label = "[aout]"
    elif audio_idx is not None:
        filters.append(
            f"[{audio_idx}:a]atrim=0:{total},apad=whole_dur={total},"
            "asetpts=PTS-STARTPTS[aout]"
        )
        audio_label = "[aout]"
    elif music_idx is not None:
        filters.append(
            f"[{music_idx}:a]volume=1.0,atrim=0:{total},"
            "asetpts=PTS-STARTPTS[aout]"
        )
        audio_label = "[aout]"

    if filters:
        args += ["-filter_complex", ";".join(filters)]
    args += ["-map", video_label]
    if audio_label:
        args += ["-map", audio_label]
    args += [
        "-c:v", "libx264", "-crf", str(CRF), "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-t", total,
    ]
    if audio_label:
        args += ["-c:a", "aac", "-b:a", AUDIO_BITRATE]
    args += ["-movflags", "+faststart", out_path]
    return _run_ffmpeg(exe, args)


def _resolve_durations(segments, total_seconds):
    """Per-segment durations summing (approximately) to total_seconds."""
    n = len(segments)
    explicit = [seg.get("duration") for seg in segments]
    fixed = sum(d for d in explicit if d is not None)
    flex_idx = [i for i, d in enumerate(explicit) if d is None]
    durations = list(explicit)
    if flex_idx:
        remaining = total_seconds - fixed
        if remaining <= 0:
            # Explicit durations already cover the total; give flex
            # segments a minimum slice each and let the total grow.
            share = 1.0
            for i in flex_idx:
                durations[i] = share
        else:
            share = remaining / len(flex_idx)
            for i in flex_idx:
                durations[i] = share
    return [max(0.1, float(d)) for d in durations]


def assemble_video(segments, audio_bytes=None, captions=None,
                   music_bytes=None, target_seconds=None) -> (bytes, bool):
    """Assemble a vertical 1080x1920 mp4 from segments.

    Returns (mp4_bytes, captions_burned). Raises VideoMakerError on hard
    failure. If caption burn-in fails, the assembly is retried without
    captions and captions_burned is False.
    """
    # ---- validate inputs first -------------------------------------------
    if not segments:
        raise VideoMakerError("kono visual nei — photo/clip dao")
    if not isinstance(segments, (list, tuple)):
        raise VideoMakerError("kono visual nei — photo/clip dao")
    for i, seg in enumerate(segments):
        if not isinstance(seg, dict):
            raise VideoMakerError(f"segment {i + 1} thik moto dao")
        if seg.get("kind") not in ("image", "clip"):
            raise VideoMakerError(
                f"segment {i + 1}: kind 'image' ba 'clip' hote hobe"
            )
        data = seg.get("data")
        if not isinstance(data, (bytes, bytearray)) or len(data) == 0:
            raise VideoMakerError(f"segment {i + 1}: khali file dao ni")
        dur = seg.get("duration")
        if dur is not None:
            try:
                dur = float(dur)
            except (TypeError, ValueError):
                raise VideoMakerError(f"segment {i + 1}: duration thik nao")
            if dur <= 0:
                raise VideoMakerError(f"segment {i + 1}: duration thik nao")
    if audio_bytes is not None and not audio_bytes:
        audio_bytes = None
    if music_bytes is not None and not music_bytes:
        music_bytes = None
    captions = list(captions) if captions else None

    exe = _require_ffmpeg()

    # ---- total length ------------------------------------------------------
    audio_len = probe_audio_seconds(audio_bytes) if audio_bytes else None
    if target_seconds is not None:
        try:
            total = float(target_seconds)
        except (TypeError, ValueError):
            raise VideoMakerError("target_seconds thik nao")
        if total <= 0:
            raise VideoMakerError("target_seconds thik nao")
    elif audio_len:
        total = audio_len
    else:
        explicit = [s.get("duration") for s in segments]
        if all(d is not None for d in explicit):
            total = sum(float(d) for d in explicit)
        else:
            total = DEFAULT_SEGMENT_SECONDS * len(segments)
    total = max(MIN_SECONDS, min(MAX_SECONDS, total))

    durations = _resolve_durations(segments, total)
    # Keep the video length honest: if flex segments forced growth, use it.
    total = max(total, sum(durations))
    total = min(MAX_SECONDS, total)

    with tempfile.TemporaryDirectory(prefix="videomaker_") as tmpdir:
        audio_path = None
        music_path = None
        if audio_bytes:
            audio_path = os.path.join(tmpdir, "narration.mp3")
            with open(audio_path, "wb") as fh:
                fh.write(audio_bytes)
        if music_bytes:
            music_path = os.path.join(tmpdir, "music.mp3")
            with open(music_path, "wb") as fh:
                fh.write(music_bytes)

        # ---- normalise each segment, then concat (hard cuts) --------------
        part_paths = []
        for i, seg in enumerate(segments):
            part_paths.append(_encode_segment(exe, seg, durations[i], tmpdir, i))
        concat_path = _concat_segments(exe, part_paths, tmpdir)

        # ---- captions SRT --------------------------------------------------
        srt_path = None
        if captions:
            srt_path = os.path.join(tmpdir, "captions.srt")
            _write_srt(captions, srt_path)

        # ---- final pass (with captions first, retry without on failure) ---
        out_path = os.path.join(tmpdir, "output.mp4")
        attempts = []
        if srt_path:
            attempts.append(srt_path)
        attempts.append(None)
        last_stderr = ""
        for attempt_srt in attempts:
            if os.path.isfile(out_path):
                os.remove(out_path)
            rc, stderr = _final_pass(
                exe, concat_path, audio_path, music_path,
                attempt_srt, total, out_path,
            )
            last_stderr = stderr or ""
            if rc == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
                with open(out_path, "rb") as fh:
                    return fh.read(), attempt_srt is not None
        tail = (last_stderr.strip().splitlines() or [""]) [-1]
        raise VideoMakerError(
            "video banano jayni (ffmpeg fail)"
            + (f" — {tail}" if tail else "")
        )
