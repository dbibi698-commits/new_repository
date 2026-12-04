# -*- coding: utf-8 -*-
"""
Fetch a prebuilt libopus shared library WITHOUT apt-get.

Why: discord.py needs libopus to LISTEN (decode incoming Opus voice) and
to SPEAK (encode outgoing Opus). Render's native Python build cannot run
apt-get (it fails deterministically), so the live build has no libopus and
the bot sits in voice completely silent. This script downloads the Debian
bookworm libopus0 .deb (~195 KB), extracts libopus.so.0 with pure-Python
ar + tar.xz parsing (stdlib only — no dpkg, no ar binary needed), and
drops it next to this file as libopus.so.0.

The extracted library only needs libm + libc (max GLIBC_2.29), so it
loads on any Render native image (Ubuntu 22.04/24.04, glibc 2.35+).

Run at build time (render.yaml buildCommand):
    pip install -r requirements.txt && python build_opus.py

Also safe to run at bot startup as a fallback (voice_chat calls
ensure_opus() if no libopus is loadable yet) — it is a no-op when a
working libopus.so.0 already exists.
"""

import ctypes
import io
import os
import tarfile
import urllib.request

LIBOPUS_URLS = [
    # Debian bookworm — verified: 195,192 bytes, libopus.so.0.8.0 inside.
    "https://deb.debian.org/debian/pool/main/o/opus/libopus0_1.3.1-3_amd64.deb",
    # Fallbacks (newer Debian releases) if the first URL ever moves.
    "https://deb.debian.org/debian/pool/main/o/opus/libopus0_1.5.2-2_amd64.deb",
    "https://deb.debian.org/debian/pool/main/o/opus/libopus0_1.6.1-1+b1_amd64.deb",
]

LIB_NAME = "libopus.so.0"
DOWNLOAD_TIMEOUT = 30


def _extract_libopus(deb_bytes):
    """Pull libopus.so.0* bytes out of a .deb (ar archive + data.tar.*).

    Returns (filename, file_bytes) or None when the archive has no
    libopus shared library.
    """
    if deb_bytes[:8] != b"!<arch>\n":
        return None
    pos = 8
    data_tar = None
    while pos + 60 <= len(deb_bytes):
        header = deb_bytes[pos:pos + 60]
        name = header[0:16].decode("utf-8", "replace").strip()
        try:
            size = int(header[48:58].decode().strip() or "0")
        except ValueError:
            return None
        body_start = pos + 60
        body = deb_bytes[body_start:body_start + size]
        if name.startswith("data.tar"):
            data_tar = body
            break
        pos = body_start + size + (size % 2)
    if data_tar is None:
        return None
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data_tar), mode="r:*")
    except (tarfile.TarError, EOFError, OSError):
        return None
    for member in tf.getmembers():
        if "libopus.so.0" in member.name and member.isreg():
            data = tf.extractfile(member).read()
            if data[:4] == b"\x7fELF":
                return os.path.basename(member.name), data
    return None


def _loads(path):
    """True when the .so at `path` can actually be loaded (ctypes)."""
    try:
        ctypes.CDLL(path)
        return True
    except OSError:
        return False


def ensure_opus(dest_dir=None):
    """Make sure a loadable libopus.so.0 exists in `dest_dir`.

    Returns the full path to a working libopus.so.0, or None when no
    source worked (network down, all URLs moved, ...). Never raises —
    the caller logs the result and keeps going without voice receive.
    """
    dest_dir = dest_dir or os.path.dirname(os.path.abspath(__file__))
    target = os.path.join(dest_dir, LIB_NAME)
    try:
        if os.path.isfile(target) and _loads(target):
            return target
    except Exception:
        pass
    for url in LIBOPUS_URLS:
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "editz-agents-discord/1.0"})
            with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
                deb = resp.read()
        except Exception as exc:
            print(f"[opus] download failed {url}: {exc}")
            continue
        try:
            found = _extract_libopus(deb)
        except Exception as exc:
            print(f"[opus] extract failed {url}: {exc}")
            continue
        if not found:
            print(f"[opus] no libopus in {url}")
            continue
        _name, blob = found
        try:
            with open(target, "wb") as f:
                f.write(blob)
            os.chmod(target, 0o644)
        except OSError as exc:
            print(f"[opus] cannot write {target}: {exc}")
            return None
        if _loads(target):
            print(f"[opus] libopus ready at {target} (from {url})")
            return target
        print(f"[opus] downloaded .so does not load ({url})")
        try:
            os.unlink(target)
        except OSError:
            pass
    print("[opus] no working libopus available — voice receive disabled")
    return None


if __name__ == "__main__":
    path = ensure_opus()
    print("libopus:", path if path else "UNAVAILABLE")
