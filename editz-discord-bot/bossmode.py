# -*- coding: utf-8 -*-
"""
Boss Mode — "Aajker Kaaj" (Surprise B).

Ek din-er 6-step plan, 6 agent-er chain-er order-e:
  research -> script -> voice -> visual -> editor -> dm

- build_day_plan(niche, generate_fn, memory=None) -> plan dict.
  Gemini fail korle default plan (kokhono khali plan na).
- run_day_plan(plan, step_runner_fn, narrate_fn) — prottek step-er
  age narrate kore, fail kora step LOUDLY log kore, plan CHOLTE
  thake — kokhono fake-done na.
- format_day_summary(result) -> Banglish summary text.

generate_fn(prompt) -> (text, model) — gemini.generate_text-er moto.
step_runner_fn(step_dict) -> (ok: bool, note: str).
narrate_fn(text) — progress narration (voice_chat-er moto text
narration; ack instant, full reply stream hoy ~1-2s-e — kokhono
millisecond-e full reply-er claim kora hobe na).
"""

DAY_STEPS = ["research", "script", "voice", "visual", "editor", "dm"]

STEP_TITLES = {
    "research": "Research — trending + niche idea",
    "script": "Script — reel script + hook + CTA",
    "voice": "Voice — voiceover banano",
    "visual": "Visual — photo/clip/visual ready",
    "editor": "Editor — video assemble + captions",
    "dm": "DM — post + comment/DM funnel ready",
}

DEFAULT_TASKS = {
    "research": "Niche-er trending topic + 3-ta reel idea ber koro",
    "script": "Best idea-ta diye 60s reel script + hook + CTA likho",
    "voice": "Script-er voiceover banao (nijer voice-e)",
    "visual": "Script onujayi visual/photo/clip ready koro",
    "editor": "Video assemble koro (1080x1920, captions soho)",
    "dm": "Post koro ar comment/DM funnel ready rakho",
}


def _default_plan(niche):
    niche = (niche or "").strip() or "general"
    return {
        "niche": niche,
        "steps": [
            {"step": key, "agent": key,
             "title": STEP_TITLES[key],
             "task": DEFAULT_TASKS[key], "status": "pending",
             "note": ""}
            for key in DAY_STEPS
        ],
    }


def build_day_plan(niche, generate_fn, memory=None):
    """Aajker 6-step plan banao.

    Gemini diye niche onujayi task likhano hoy; Gemini fail korle /
    reply khali/unparseable hole DEFAULT plan (kokhono raise na).
    memory: ager din-er note (optional, prompt-e jay).
    Returns {"niche": str, "steps": [6 x {step, agent, title, task,
    status, note}]}.
    """
    niche = (niche or "").strip() or "general"
    plan = _default_plan(niche)
    if generate_fn is None:
        return plan
    memory_text = ""
    if memory:
        if isinstance(memory, dict):
            memory_text = "\n".join(
                f"- {k}: {v}" for k, v in memory.items())
        else:
            memory_text = str(memory)
    prompt = (
        f"Niche: {niche}.\n"
        + (f"Ager kaj-er note:\n{memory_text}\n" if memory_text else "")
        + "Aajker creator din-er jonno 6-ta step-er plan dao, ei order-e:\n"
        "research, script, voice, visual, editor, dm.\n"
        "Proti step-e EXACTLY ei format-e ek line:\n"
        "'research: <ek line-e kaj-ta>'\n"
        "'script: <ek line-e kaj-ta>'\n"
        "Evabe 6 line. Onno kichu likho na."
    )
    try:
        text, _model = generate_fn(prompt)
    except Exception:
        return plan
    if not text or not str(text).strip():
        return plan
    tasks = {}
    for line in str(text).splitlines():
        line = line.strip()
        if ":" not in line:
            continue
        key, task = line.split(":", 1)
        key = key.strip().lower()
        task = task.strip()
        if key in DEFAULT_TASKS and task:
            tasks[key] = task
    if not tasks:
        return plan
    for step in plan["steps"]:
        if step["step"] in tasks:
            step["task"] = tasks[step["step"]]
    return plan


def run_day_plan(plan, step_runner_fn, narrate_fn=None):
    """Plan-ta chalao — prottek step-er age narrate, fail LOUDLY log.

    step_runner_fn(step) -> (ok, note). narrate_fn(text) — na dile
    print() use hoy. Fail kora step-er poreo plan CHOLTE thake.
    Returns {"niche", "done": [step keys], "failed": [{step, note}],
    "results": [{step, ok, note}]} — kokhono fake-done na.
    """
    plan = plan or _default_plan("general")
    steps = plan.get("steps") or []
    narrate = narrate_fn or (lambda msg: print(msg))
    results = []
    done = []
    failed = []
    total = len(steps) or 1
    for i, step in enumerate(steps, 1):
        key = step.get("step", f"step-{i}")
        title = step.get("title") or STEP_TITLES.get(key, key)
        narrate(f"⏳ Step {i}/{total}: {title} — {step.get('task', '')}")
        try:
            ok, note = step_runner_fn(step)
        except Exception as exc:
            ok, note = False, f"runner crash korlo ({exc})"
        note = str(note or "")
        step["status"] = "done" if ok else "failed"
        step["note"] = note
        results.append({"step": key, "ok": bool(ok), "note": note})
        if ok:
            done.append(key)
            narrate(f"✅ Step {i}/{total} sesh: {title}"
                    + (f" — {note}" if note else ""))
        else:
            # LOUD failure — lukano hobe na, plan cholbe.
            failed.append({"step": key, "note": note})
            narrate(f"❌ Step {i}/{total} FAIL korlo: {title} — "
                    f"{note or 'karon jana jayni'}. Porer step-e jacchi, "
                    "eta pore abar try koro.")
    return {"niche": plan.get("niche", ""),
            "done": done, "failed": failed, "results": results}


def format_day_summary(result):
    """Run-er summary — Banglish, LOUD failures soho."""
    result = result or {}
    niche = result.get("niche") or ""
    done = result.get("done") or []
    failed = result.get("failed") or []
    total = len(result.get("results") or []) or len(DAY_STEPS)
    lines = [f"📋 **Aajker Kaaj** ({niche}) — "
             f"{len(done)}/{total} step sesh"]
    for r in result.get("results") or []:
        mark = "✅" if r.get("ok") else "❌"
        note = f" — {r['note']}" if r.get("note") else ""
        lines.append(f"{mark} {r.get('step', '')}{note}")
    if failed:
        lines.append("")
        lines.append("⚠️ Fail kora step gulo pore abar try koro — "
                     "fake-done kora hoy ni.")
    elif len(done) == total and total:
        lines.append("")
        lines.append("🎉 Sob step sesh — darun!")
    return "\n".join(lines)
