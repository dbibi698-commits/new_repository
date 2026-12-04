# -*- coding: utf-8 -*-
"""
Surprise Brain (Part A) — worklog: agent-ra ki kaj korlo, tar log.

Append-only JSONL: logs/<agent>-YYYY-MM-DD.jsonl, proti line ekta kaj:
  {"time_ist", "agent", "what", "result"}

SUDHU log kora kaj-i kokhono ferot jay — log-e ja nei, ta "korechi"
bole claim kora hoy na. Khali din -> ([], counts-of-0), kono fake na.
"""

import json
import os
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def _now_ist():
    return datetime.now(IST)


def _today_str(now=None):
    return (_now_ist() if now is None else now).strftime("%Y-%m-%d")


def _file_for(agent, date_str, log_dir):
    safe_agent = "".join(c if c.isalnum() or c in ("-", "_") else "_"
                         for c in (agent or "unknown"))
    return os.path.join(log_dir, f"{safe_agent}-{date_str}.jsonl")


def log_work(agent, what, result, log_dir="logs"):
    """Ekta kaj log koro. Entry dict-ta ferot jay."""
    now = _now_ist()
    entry = {"time_ist": now.isoformat(timespec="seconds"),
             "agent": agent or "unknown",
             "what": what or "", "result": result or ""}
    path = _file_for(agent, now.strftime("%Y-%m-%d"), log_dir)
    try:
        os.makedirs(log_dir, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"[worklog] log likhte parlam na ({exc}) — kaj-ta log holo na!")
    return entry


def _read_file(path):
    """Ekta JSONL file poro — corrupt line skip, baki-ta rakho."""
    items = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    items.append(item)
    except OSError:
        pass
    return items


def today(agent=None, log_dir="logs"):
    """Ajker log kora kaj. Returns (items, counts).

    agent dile sudhu oi agent-er kaj; na dile sob agent-er.
    counts: {agent: kotota kaj}. Khali hole ([], counts-of-0) —
    agent dile {agent: 0}, na dile {}.
    """
    date_str = _today_str()
    items = []
    if agent:
        items = _read_file(_file_for(agent, date_str, log_dir))
        counts = {agent: len(items)}
        return items, counts
    try:
        names = os.listdir(log_dir)
    except OSError:
        return [], {}
    for name in sorted(names):
        if not name.endswith(f"-{date_str}.jsonl"):
            continue
        items.extend(_read_file(os.path.join(log_dir, name)))
    counts = {}
    for item in items:
        counts[item.get("agent", "unknown")] = \
            counts.get(item.get("agent", "unknown"), 0) + 1
    items.sort(key=lambda e: e.get("time_ist", ""))
    return items, counts


def report(agent, date_str, log_dir="logs"):
    """Ek din-er report. Returns (text, items).

    date_str: "YYYY-MM-DD". Khali din hole text-ta plainly bole
    kono kaj log kora hoy ni — fake list na.
    """
    agent = agent or "unknown"
    items = _read_file(_file_for(agent, date_str, log_dir=log_dir))
    if not items:
        return (f"📋 **{agent} — {date_str}:** kono kaj log kora hoy ni. "
                "Log-e ja nei, ta ami 'korechi' bolbo na.", items)
    lines = [f"📋 **{agent} — {date_str} ({len(items)}-ta kaj):**"]
    for item in items:
        time_part = (item.get("time_ist", "") or "")[11:16] or "??:??"
        lines.append(f"• {time_part} — {item.get('what', '')} "
                     f"→ {item.get('result', '')}")
    return "\n".join(lines), items
