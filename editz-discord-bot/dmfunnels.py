# -*- coding: utf-8 -*-
"""
DM funnels (Surprise B) — keyword-triggered auto-replies.

- KeywordFunnel {keyword, replies[2], enabled}: ekta keyword-e 2-ta
  reply (prothom-ta instant, ditiyo-ta follow-up).
- draft_funnel(keyword, context, generate_fn) — Gemini diye 2-ta
  reply draft koro; Gemini fail korle default replies.
- match_funnel(message_text, funnels) — case-insensitive substring
  match, SUDHU enabled funnel.
- can_auto_send(funnel, hours_since_user_message) -> (bool, reason):
  auto-send SUDHU jokhon enabled AND 24h window-er modhye.
  (Instagram DM API 24h-er baire pathate pare na — social.py-er
  send_ig_dm()-eo ei rule ache.)
- funnel_summary(funnels) -> Banglish list.
"""

DM_WINDOW_HOURS = 24


class KeywordFunnel:
    """Ekta keyword + 2-ta reply + on/off switch."""

    def __init__(self, keyword, replies=None, enabled=True):
        self.keyword = (keyword or "").strip().lower()
        replies = list(replies or [])
        self.replies = [str(r) for r in replies[:2]]
        while len(self.replies) < 2:
            self.replies.append("")
        self.enabled = bool(enabled)

    def __repr__(self):
        return (f"KeywordFunnel(keyword={self.keyword!r}, "
                f"enabled={self.enabled})")

    def to_dict(self):
        return {"keyword": self.keyword, "replies": list(self.replies),
                "enabled": self.enabled}

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(data.get("keyword", ""),
                   data.get("replies") or [], data.get("enabled", True))


def _default_replies(keyword):
    kw = (keyword or "").strip() or "link"
    return [
        f"Thanks for messaging! '{kw}' niye details pathacchi — "
        "ektu wait koro 🙏",
        f"'{kw}'-er link/details ekhane: bolle aro help korbo. "
        "Kono question thakle likho!",
    ]


def draft_funnel(keyword, context, generate_fn):
    """Keyword-er jonno 2-ta reply draft koro (Gemini, fallback default).

    generate_fn(prompt) -> (text, model). Reply-ta 2 line-e ashle
    sei 2 line; na hole default replies. Kokhono raise kore na.
    """
    keyword = (keyword or "").strip().lower()
    if not keyword:
        keyword = "link"
    replies = None
    if generate_fn is not None:
        prompt = (
            f"Instagram DM funnel: keu '{keyword}' likhle bot-ke 2-ta "
            "short friendly reply dite hobe (Hinglish/Banglish, human-like).\n"
            f"Context: {context or ''}\n"
            "Return EXACTLY 2 lines — prothom line reply 1, ditiyo line "
            "reply 2. Onno kichu likho na."
        )
        try:
            text, _model = generate_fn(prompt)
        except Exception:
            text = ""
        if text:
            lines = [ln.strip() for ln in str(text).splitlines()
                     if ln.strip()]
            # Numbered/bulleted line hole prefix soriye dao.
            cleaned = []
            for ln in lines:
                ln = ln.strip()
                if ln[:2] in ("1.", "2.", "1)", "2)"):
                    ln = ln[2:].strip()
                elif ln.startswith(("- ", "* ")):
                    ln = ln[2:].strip()
                if ln:
                    cleaned.append(ln)
            if len(cleaned) >= 2:
                replies = cleaned[:2]
    if not replies:
        replies = _default_replies(keyword)
    return KeywordFunnel(keyword, replies, enabled=True)


def match_funnel(message_text, funnels):
    """Message-e kon funnel-er keyword ache? (case-insensitive substring)

    SUDHU enabled funnel match kore; na pele None.
    """
    text = (message_text or "").lower()
    if not text:
        return None
    for funnel in funnels or []:
        if funnel is None or not getattr(funnel, "enabled", False):
            continue
        keyword = (getattr(funnel, "keyword", "") or "").strip().lower()
        if keyword and keyword in text:
            return funnel
    return None


def can_auto_send(funnel, hours_since_user_message):
    """Auto-send kora jabe kina — (bool, reason).

    SUDHU jokhon funnel enabled AND user-er last message-er 24h-er
    modhye. 24h perole manual reply lagbe (API-er rule).
    """
    if funnel is None:
        return False, "kono funnel nei — auto-send korbo na"
    if not getattr(funnel, "enabled", False):
        return False, (f"funnel '{funnel.keyword}' OFF ache — "
                       "auto-send korbo na")
    try:
        hours = float(hours_since_user_message)
    except (TypeError, ValueError):
        return False, "last message-er somoy jana jayni — auto-send korbo na"
    if hours < 0:
        return False, "last message-er somoy thik na — auto-send korbo na"
    if hours > DM_WINDOW_HOURS:
        return False, (f"24-hour window sesh ({hours:.1f}h hoye geche) — "
                       "IG app-e giye manually reply koro")
    return True, (f"auto-send kora jabe ({hours:.1f}h-er modhye, "
                   "24h window-e achi)")


def funnel_summary(funnels):
    """Sob funnel-er Banglish list."""
    funnels = list(funnels or [])
    if not funnels:
        return "📩 Kono DM funnel nei — `!dmfunnel add <keyword>` diye banao."
    lines = ["📩 **DM Funnels:**"]
    for f in funnels:
        mark = "✅ ON" if f.enabled else "⛔ OFF"
        first = f.replies[0][:60] if f.replies and f.replies[0] else "(reply nei)"
        lines.append(f"• `{f.keyword}` — {mark} — reply: {first}")
    return "\n".join(lines)
