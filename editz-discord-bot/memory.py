# -*- coding: utf-8 -*-
"""
Surprise Brain (Part A) — memory: chhoto JSON store (prefs + video log).

Ekta JSON list file-e sob entry thake:
  {"time_ist", "kind", "agent", "data"}
kind: "pref" (get_pref/set_pref), "video" (record_video), ba jekono
custom kind (record diye).

HONEST NOTE — Render free filesystem ephemeral: redeploy hole
memory.json MUCHHE JABE. Eta sudhu ek deploy-er modhye restart
survive kore. Permanent memory lagle pore Supabase/DB-te nite hobe —
ekhon oi claim kora hobe na.

Missing/corrupt file -> khali memory diye shuru, kokhono crash na.
"""

import json
import os
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def _now_ist():
    return datetime.now(IST).isoformat(timespec="seconds")


class Memory:
    """JSON-list memory. path default "memory.json" (bot folder-e)."""

    def __init__(self, path="memory.json"):
        self.path = path
        self._entries = self._load()

    # ---------------------------------------------------------------- io

    def _load(self):
        """Missing/corrupt file -> [] (khali shuru, loud na — file-ta
        user-er data na, system state; corrupt hole notun kore shuru)."""
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [e for e in data if isinstance(e, dict)]
        except (OSError, ValueError):
            pass
        return []

    def _save(self):
        """Atomic save (tmp + replace). Fail korle False — caller-ke
        janano hoy na chup kore, record() False ferot dey na, kintu
        _save-er result record-e check kora jay na... tai _save nije
        print kore (loud) ar False ferot dey."""
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._entries, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            return True
        except OSError as exc:
            print(f"[memory] save fail korlo ({exc}) — data disk-e gelo na!")
            return False

    # ---------------------------------------------------------------- core

    def record(self, kind, agent, data):
        """Ekta entry log koro. Entry-ta ferot jay."""
        entry = {"time_ist": _now_ist(), "kind": kind,
                 "agent": agent or "", "data": data}
        self._entries.append(entry)
        self._save()
        return entry

    def recent(self, kind, n=10):
        """Oi kind-er shesh n-ta entry, newest age."""
        out = [e for e in self._entries if e.get("kind") == kind]
        return out[-n:][::-1]

    def search(self, text):
        """Case-insensitive substring search — sob entry-r upore."""
        needle = (text or "").lower()
        if not needle:
            return []
        out = []
        for entry in self._entries:
            blob = json.dumps(entry, ensure_ascii=False).lower()
            if needle in blob:
                out.append(entry)
        return out

    # ---------------------------------------------------------------- prefs

    def get_pref(self, key, default=None):
        """Latest value for `key`, na thakle default."""
        for entry in reversed(self._entries):
            if entry.get("kind") != "pref":
                continue
            data = entry.get("data") or {}
            if isinstance(data, dict) and data.get("key") == key:
                return data.get("value")
        return default

    def set_pref(self, key, value):
        """Pref set koro (append-only — purono value history-te thake)."""
        return self.record("pref", "system", {"key": key, "value": value})

    # ---------------------------------------------------------------- videos

    def record_video(self, video_id, title, platform, views, engagement):
        """Ekta video-r performance log koro.

        views: int/str view count. engagement: number (jemon
        likes+comments, ba engagement rate) — best_performing() ei
        number diye rank kore. Ja dao tai store hoy, invent kora hoy na.
        """
        return self.record("video", "system", {
            "video_id": video_id, "title": title, "platform": platform,
            "views": views, "engagement": engagement,
        })

    def best_performing(self, n=5):
        """Engagement-ranked top n video + ek line "what worked" summary.

        Returns (videos, summary). videos: data dict-er list (notun
        kore sort kora). summary: ek line Banglish, kokhono invent na —
        sudhu log kora video theke.
        """
        videos = []
        for entry in self._entries:
            if entry.get("kind") != "video":
                continue
            data = entry.get("data") or {}
            if not isinstance(data, dict):
                continue
            try:
                score = float(data.get("engagement") or 0)
            except (TypeError, ValueError):
                score = 0
            videos.append((score, data))
        videos.sort(key=lambda pair: pair[0], reverse=True)
        top = [data for _score, data in videos[:n]]
        if not top:
            return [], ("Ekhono kono video log kora hoy ni — age video "
                       "upload/log koro, tarpor best-performer dekhabe.")
        best = top[0]
        summary = (f"Top performer: '{best.get('title', '?')}' "
                   f"({best.get('platform', '?')}) — "
                   f"{best.get('views', 0)} views, engagement "
                   f"{best.get('engagement', 0)}. Ei format/topic-ta "
                   f"abar try koro.")
        return top, summary
