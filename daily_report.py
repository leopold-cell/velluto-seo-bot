#!/usr/bin/env python3
"""
Daily SEO/GEO report — emailed at the end of every run.sh.

Two jobs in one mail:
  1. Daily summary (always): what published, GSC clicks/impressions, ranking
     movement, GEO citation rate, today's optimisation focus, spend.
  2. Health / alert: if anything needs Leopold's attention (a failed pipeline
     step, dead Google/Pinterest creds, a blocked article, a failed push, …),
     the subject is flagged ⚠️ and an ACTION NEEDED block is put at the top.

Reads run.sh's outcome via env (RUN_FAILED newline-list, RUN_PUSH_OK) plus the
on-disk artifacts. Never raises — reporting must not break the pipeline.
"""
from __future__ import annotations

import datetime
import json
import os

import mailer

BASE  = os.path.dirname(os.path.abspath(__file__))
TODAY = datetime.date.today()
TODAY_S = TODAY.isoformat()
LOG_PATH = "/var/log/seo-bot.log"


def _load(path, default):
    try:
        with open(os.path.join(BASE, path), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _geo_week_trend(history: dict) -> str:
    """Ø Velluto-citation-rate of the last 7 REAL measurements vs the 7 before."""
    real = [(d, r) for d, r in sorted(history.items())
            if not r.get("stale") and r.get("aio_serps", 0) > 0]
    if len(real) < 2:
        return ""
    cur = real[-7:]
    prev = real[-14:-7]
    cur_rate = sum(r.get("velluto_citation_rate", 0) for _, r in cur) / len(cur)
    line = f"Ø Citation-Rate {cur_rate:.1f}% (letzte {len(cur)} Messungen)"
    if prev:
        prev_rate = sum(r.get("velluto_citation_rate", 0) for _, r in prev) / len(prev)
        arrow = "▲" if cur_rate > prev_rate else ("▼" if cur_rate < prev_rate else "▪")
        line += f" {arrow} vs. {prev_rate:.1f}% davor"
    return line


def _vis(day: dict) -> float:
    s = []
    for _, p in day.items():
        v = p.get("Velluto", 0)
        s.append(100.0 if 0 < v <= 3 else 70.0 if 0 < v <= 10 else 30.0 if 0 < v <= 20 else 0.0)
    return round(sum(s) / len(s), 1) if s else 0.0


def _current_run_log() -> str:
    """Return only the log of the CURRENT run (since the last '[SEO Bot] Starting'
    marker). The log is cumulative/append-only, so scanning the whole tail would
    keep re-flagging already-fixed errors from previous runs."""
    try:
        with open(LOG_PATH, encoding="utf-8", errors="ignore") as f:
            txt = "".join(f.readlines()[-3000:])
    except Exception:
        return ""
    idx = txt.rfind("[SEO Bot] Starting")
    return txt[idx:] if idx != -1 else txt


def build() -> tuple[str, str]:
    problems: list[str] = []   # ACTION NEEDED items
    notes:    list[str] = []   # FYI warnings

    # ── run.sh outcome (from env) ───────────────────────────────────────────
    failed_steps = [s for s in (os.getenv("RUN_FAILED", "").splitlines()) if s.strip()]
    push_ok = os.getenv("RUN_PUSH_OK", "true").lower() != "false"
    for s in failed_steps:
        problems.append(f"Pipeline-Schritt fehlgeschlagen: {s}")
    if not push_ok:
        problems.append("git push fehlgeschlagen — Änderungen NICHT auf GitHub gesichert (Auth/Deploy-Key prüfen).")

    # ── Published today ─────────────────────────────────────────────────────
    pub = _load("published_today.json", [])
    if isinstance(pub, dict):
        pub = pub.get("articles", []) if "articles" in pub else [pub]
    pub_titles = [p.get("title", "?") for p in pub] if isinstance(pub, list) else []
    # Publishing stopped on 2026-08-12 and nobody noticed for nine days, because
    # this was a note: the quiet section, under a subject line that still read "✅".
    # A pipeline whose whole purpose is publishing must not report a nine-day
    # standstill as a footnote. One quiet day is normal; two is a fault.
    pw_path = os.path.join(BASE, "data", "publish_watch.json")
    pw = _load("data/publish_watch.json", {}) or {}
    if pub_titles:
        pw = {"last_published": TODAY_S}
    else:
        last = pw.get("last_published")
        gap = None
        if last:
            try:
                gap = (TODAY - datetime.date.fromisoformat(last)).days
            except Exception:
                gap = None
        # With publish_weekdays (e.g. Mon/Wed/Fri) the longest normal quiet stretch is the
        # biggest gap between publishing days (Fri→Mon = 3), so alert two days beyond it.
        try:
            import yaml
            _days = sorted((yaml.safe_load(open(os.path.join(BASE, "config", "publishing_rules.yml"),
                            encoding="utf-8")) or {}).get("content", {}).get("publish_weekdays") or range(7))
            _gaps = [((_days[(i + 1) % len(_days)] - d) % 7) or 7 for i, d in enumerate(_days)]
            _quiet_ok = max(_gaps) if len(_days) > 1 else 7
        except Exception:
            _days, _quiet_ok = list(range(7)), 1
        if gap is not None and gap >= _quiet_ok + 1 and gap >= 2:
            problems.append(
                f"Seit {gap} Tagen kein Artikel veröffentlicht (zuletzt {last}). "
                "Ursache: Keyword-Queue leer oder Quality Gate "
                "(output/quality_gate_failures.json).")
        elif TODAY.weekday() in _days:
            notes.append("Heute wurde kein neuer Artikel veröffentlicht "
                         "(evtl. Keyword-Pool leer oder Generierung fehlgeschlagen).")
    # The queue running dry is the other way publishing stops, and it leaves no gate
    # failure behind (2026-10-24 → 11-04: eleven silent days). Warn before it happens.
    try:
        from en_keyword_queue import get_en_queue_status, get_next_en_keyword
        st = get_en_queue_status()
        left = st["total"] - st["used"]
        if get_next_en_keyword() is None:
            problems.append(
                "Keyword-Queue leer (en_keyword_queue.py): es wird KEIN Artikel mehr erzeugt, "
                "der dynamische Fallback ist aus. Neue kaufnahe Keywords eintragen.")
        elif left <= 3:
            notes.append(f"Keyword-Queue fast leer: nur noch {left} offene Keywords — nachfüllen.")
    except Exception:
        pass
    # Unattended stretches: say what the automatic duplicate merge did, and flag a
    # missing ChatGPT measurement (an invalid OpenAI key is only fixable on the server).
    try:
        ml = _load("data/merge_duplicates_log.json", []) or []
        if ml and ml[-1].get("date") == TODAY_S:
            last = ml[-1]
            notes.append(f"Duplikat-Merge heute: {len(last.get('merged', []))} zusammengelegt, "
                         f"{len(last.get('held', []))} Gruppen zur Prüfung zurückgehalten "
                         "(data/merge_duplicates_log.json).")
        cg = _load("data/chatgpt_geo.json", None)
        cg_last = (cg[-1].get("date") if isinstance(cg, list) and cg else None)
        if not cg_last or (TODAY - datetime.date.fromisoformat(cg_last)).days > 21:
            st = _load("data/chatgpt_status.json", None) or {}
            why = st.get("reason") if not st.get("ok") else ""
            err = st.get("error", "")
            notes.append("ChatGPT-Messung fehlt oder ist älter als 21 Tage"
                         + (f" — Grund ({st.get('date')}): {why}" if why else ": Grund noch unbekannt")
                         + (f" [{err[:160]}]" if err else "") + ".")
    except Exception:
        pass
    try:
        os.makedirs(os.path.dirname(pw_path), exist_ok=True)
        with open(pw_path, "w", encoding="utf-8") as _f:
            json.dump(pw, _f, ensure_ascii=False, indent=1)
    except Exception:
        pass

    # ── GSC ─────────────────────────────────────────────────────────────────
    gsc = _load("gsc_data.json", {})
    trend = sorted(gsc.get("daily_trend", []), key=lambda r: r["keys"][0])[-30:]
    clicks30 = sum(r.get("clicks", 0) for r in trend)
    impr30   = sum(r.get("impressions", 0) for r in trend)
    last_row = trend[-1] if trend else {}
    pos_now  = last_row.get("position", 0)
    top_q    = sorted(gsc.get("top_queries", []), key=lambda r: r.get("clicks", 0), reverse=True)[:5]
    if not gsc or not gsc.get("top_queries"):
        problems.append("Google Search Console liefert keine Daten — Google-OAuth/Zugang prüfen (GOOGLE_* in .env).")
    elif gsc.get("date") != TODAY_S:
        notes.append(f"GSC-Daten sind von {gsc.get('date','?')}, nicht von heute (Google-Lag oder Abruf übersprungen).")

    # ── Rankings ────────────────────────────────────────────────────────────
    rh = _load("ranking_history.json", {})
    dates = sorted(rh)
    vis_now = _vis(rh.get(dates[-1], {})) if dates else 0.0
    past = str(TODAY - datetime.timedelta(days=7))
    vis_7d = _vis(rh.get(past, {})) if past in rh else None
    top10 = sum(1 for _, p in rh.get(dates[-1], {}).items() if 0 < p.get("Velluto", 0) <= 10) if dates else 0

    # ── GEO ─────────────────────────────────────────────────────────────────
    geo = _load("geo_performance.json", {})
    geo_rec = (geo.get("history", {}) or {}).get(geo.get("latest", ""), {})

    # ── Insights freshness + quality gate ───────────────────────────────────
    ins = _load("seo_insights.json", {})
    if ins.get("analysis_date") and ins["analysis_date"] != TODAY_S:
        notes.append(f"SEO-Analyse nicht heute aktualisiert (Stand {ins['analysis_date']}) — Claude-Analyse/Token prüfen.")
    qg = _load("output/quality_gate_failures.json", [])
    qg_today = [q for q in qg if isinstance(q, dict) and str(q.get("checked_at", "")).startswith(TODAY_S)] if isinstance(qg, list) else []
    if qg_today:
        # The count alone is not actionable — it said "3 failed" for nine days
        # without ever naming the keyword or the check. The reasons are already in
        # the file; they just were not being read out.
        reasons, kws = [], []
        for q in qg_today:
            kws.append(str(q.get("primary_keyword") or q.get("title") or "?"))
            for h in (q.get("hard_issues") or []):
                if h not in reasons:
                    reasons.append(str(h))
        line = (f"{len(qg_today)} Artikel hat/haben heute das Quality-Gate nicht "
                f"bestanden (nicht veröffentlicht)")
        if kws:
            line += f" — Keyword: {kws[0][:60]}"
        notes.append(line + ".")
        for r in reasons[:4]:
            notes.append(f"    ↳ {r[:150]}")

    # ── Token cost ──────────────────────────────────────────────────────────
    usage = _load("token_usage.json", {})
    cost_today = (usage.get(TODAY_S, {}) or {}).get("cost_usd", 0.0)

    # ── log scan (CURRENT run only) for soft failures not surfaced as steps ──
    # git-auth/push is covered reliably by RUN_PUSH_OK above, so it's not re-scanned.
    log = _current_run_log()
    if "Pinterest error 401" in log or "boards:write" in log:
        problems.append("Pinterest-Posting schlägt fehl (401 / Token-Scope) — Token mit boards:write erneuern.")
    if "Analysis failed" in log and ins.get("analysis_date") != TODAY_S:
        problems.append("Claude-SEO-Analyse bricht ab (JSON/Token) — seo_insights wird nicht aktualisiert.")

    # ── compose ─────────────────────────────────────────────────────────────
    L = []
    if problems:
        L.append("⚠️  AKTION NÖTIG / RISIKEN")
        L += [f"   • {p}" for p in problems]
        L.append("")
    if notes:
        L.append("ℹ️  Hinweise")
        L += [f"   • {n}" for n in notes]
        L.append("")

    # Semi-automatic GEO gap keywords (scripts/geo_gap_keywords.py): show the queued
    # ones so the operator can strike them by replying.
    try:
        gk = _load("data/geo_gap_keywords.json", {}) or {}
        queued = [a for a in gk.get("added", []) if a.get("status") == "queued"]
        try:
            from en_keyword_queue import _load_used
            done_kw = {u.lower() for u in _load_used()}
        except Exception:
            done_kw = set()
        queued = [a for a in queued if a["keyword"].lower() not in done_kw]
        if queued:
            L.append("🧭 NEUE KEYWORDS AUS GEO-LÜCKEN (in der Queue)")
            for a in queued[:6]:
                L.append(f"   • {a['keyword']}  ← „{a.get('question', '')[:70]}“ "
                         f"({', '.join(a.get('surfaces') or [])}, seit {a.get('added')})")
            L.append("   Streichen: auf diese Mail antworten mit  streichen <keyword>")
            L.append("")
    except Exception:
        pass
    L.append("📝 HEUTE VERÖFFENTLICHT")
    if pub_titles:
        L += [f"   • {t}" for t in pub_titles]
    else:
        L.append("   • —")
    L.append("")

    L.append("📊 GOOGLE SEARCH CONSOLE (30 Tage, live)")
    L.append(f"   • Klicks: {clicks30}   |   Impressionen: {impr30:,}")
    L.append(f"   • Ø Position (letzter Tag): {pos_now:.1f}")
    if top_q:
        L.append("   • Top-Suchbegriffe (Klicks):")
        L += [f"       - {r['keys'][0]}: {r.get('clicks',0)} Klicks / {r.get('impressions',0)} Impr." for r in top_q]

    # Home markets — where Velluto actually sells (75 EUR AOV, NL test offer).
    # The global top-queries above are English-dominated; this shows DE/NL/BE/AT.
    bc = gsc.get("by_country") or {}
    if bc:
        L.append("   • Heimatmärkte (DACH/NL, 28 Tage):")
        for label in ("NL", "DE", "BE", "AT"):
            m = bc.get(label)
            if not m:
                continue
            top = sorted(m.get("queries", []), key=lambda r: r.get("clicks", 0), reverse=True)[:3]
            top_s = "; ".join(f"{r['keys'][0]} (P{r.get('position',0):.0f}, {r.get('clicks',0)}cl)"
                              for r in top) or "—"
            L.append(f"       {label}: {m.get('clicks',0)} Klicks / {m.get('impressions',0):,} Impr — {top_s}")
    L.append("")

    L.append("📈 RANKINGS (eigene Messung)")
    delta = f"  ({'▲' if vis_now>=(vis_7d or 0) else '▼'} vs. 7 Tage: {vis_7d})" if vis_7d is not None else ""
    L.append(f"   • Visibility-Score: {vis_now}{delta}")
    L.append(f"   • Keywords in Top-10: {top10}")
    L.append("")

    L.append("🤖 GEO / KI-SICHTBARKEIT (Google AI Overviews)")
    if geo_rec.get("aio_serps"):
        # Honest wording: "0% of N measured AIO SERPs" is a result, not "no data".
        L.append(f"   • Velluto-Citation-Rate: {geo_rec.get('velluto_citation_rate',0)}%  "
                 f"({geo_rec.get('velluto_cited',0)}/{geo_rec.get('aio_serps',0)} AIO-SERPs; "
                 f"Wettbewerber: {geo_rec.get('competitor_citation_rate',0)}%)")
        L.append(f"   • Owned-Citation-Share: {geo_rec.get('owned_citation_share',0)}%")
        if geo_rec.get("stale"):
            reason = {"no_serp_snapshot": "kein SERP-Snapshot",
                      "serps_without_aio": "SERPs ohne AI-Overview-Box"}.get(
                          geo_rec.get("reason", ""), geo_rec.get("reason", "?"))
            L.append(f"   • ⚠️ Heute keine neue Messung ({reason}) — Stand vom "
                     f"{geo_rec.get('carried_from', '?')}")
        trend = _geo_week_trend(geo.get("history", {}) or {})
        if trend:
            L.append(f"   • 7-Tage-Trend: {trend}")
    else:
        L.append("   • Noch keine AI-Overview-Daten erfasst.")
    # One pooled figure per engine instead of last week's raw count: each engine
    # answers the same prompt differently every time, so a single week is chance.
    # Brand questions ("Are Velluto glasses any good?") are excluded — they name the
    # brand, so the answer always does too. See scripts/geo_summary.py.
    gs = _load("data/geo_summary.json", {})
    if gs:
        L.append("   • Sichtbarkeit auf ALLGEMEINE Fragen (4 Wochen gepoolt, ohne Markenfragen):")
        for name in ("Perplexity", "ChatGPT", "Gemini"):
            e = gs.get(name)
            if not e:
                L.append(f"       {name:10} noch keine Messung")
                continue
            n = e["now"]
            lo, hi = n["generic_ci"]
            L.append(f"       {name:10} {n['generic_visible']}/{n['generic_answers']} = "
                     f"{n['generic_rate']}%  (95%: {lo}–{hi}%)  {e['verdict']}")
    else:
        L.append("   • GEO-Auswertung noch nicht erzeugt (scripts/geo_summary.py)")
    L.append("")

    # Search Console alerts — read from Gmail weekly and re-verified against the
    # live site, so a stale alert does not become a task.
    gsc_w = _load("data/gsc_mail_watch.json", [])
    if gsc_w and (gsc_w[-1].get("findings")):
        g = gsc_w[-1]
        L.append(f"🔎 SEARCH CONSOLE ({g.get('date','?')}) — "
                 f"{len(g['findings'])} offene(r) Punkt(e) von {g.get('alerts',0)} Meldungen")
        for f in g["findings"][:4]:
            mark = "✋" if f.get("state") == "MANUAL" else "⚠️"
            L.append(f"   {mark} {f.get('subject','')[:78]}")
            L.append(f"       {f.get('note','')[:150]}")
        L.append("")

    # Legal watchdog — checks PUBLISHED text on every surface in every language.
    # Belongs near the top of the mail: a live legal claim outranks a ranking dip.
    law = _load("data/legal_watchdog.json", [])
    if law:
        w = law[-1]
        if w.get("articles"):
            L.append(f"⚖️  RECHTLICHE PRÜFUNG ({w.get('date','?')}) — "
                     f"{w['articles']} Artikel auffällig")
            for d in (w.get("detail") or [])[:5]:
                L.append(f"   • {d['handle'][:52]}  "
                         f"[{'/'.join(d.get('locales', []))} · {', '.join(d.get('surfaces', []))}]")
                L.append(f"       {d['issue'][:110]}")
            if w["articles"] > 5:
                L.append(f"   … und {w['articles'] - 5} weitere")
            L.append("")
        else:
            L.append(f"⚖️  Rechtliche Prüfung ({w.get('date','?')}): "
                     f"unauffällig über {w.get('locales', 0)} Sprachen")
            L.append("")

    # Reddit worklist — real open threads to answer by hand. Written to disk by
    # scripts/reddit_daily.py so this mail never depends on a network call.
    try:
        _rd = os.path.join(BASE, "output", "reddit_daily.txt")
        if os.path.exists(_rd) and (TODAY - datetime.date.fromtimestamp(
                os.path.getmtime(_rd))).days <= 1:
            with open(_rd, encoding="utf-8") as f:
                txt = f.read().strip()
            if txt and "keine passenden" not in txt:
                L.append("💬 REDDIT — heute beantworten (du postest, nichts automatisch)")
                L += ["   " + x for x in txt.splitlines()[:24]]
                L.append("   … vollständig in output/reddit_daily.txt")
                L.append("")
    except Exception:
        pass

    if ins.get("our_gaps") or ins.get("seo_quick_wins"):
        L.append("🧠 HEUTIGER OPTIMIERUNGS-FOKUS")
        for g in (ins.get("seo_quick_wins") or [])[:2]:
            L.append(f"   • Quick-Win: {g}")
        for g in (ins.get("our_gaps") or [])[:2]:
            L.append(f"   • Lücke: {g}")
        L.append("")

    # What the automation already executed + what past changes achieved —
    # so the focus block above only ever shows genuinely OPEN items.
    ctr_state      = _load("data/ctr_optimizer_state.json", {})
    retrofit_state = _load("data/content_retrofit_state.json", {})
    done, measured = [], []
    for url, e in (ctr_state or {}).items():
        if not isinstance(e, dict):
            continue
        handle = url.rstrip("/").rsplit("/", 1)[-1][:42]
        if e.get("last_optimized") == TODAY_S:
            done.append(f"CTR-Rewrite: {handle} → \"{e.get('seo_title', '')[:48]}\"")
        m = e.get("measured")
        if m and m.get("date") == TODAY_S:
            icon = "🟢" if m.get("outcome") == "improved" else "🔴"
            measured.append(f"{icon} {handle}: CTR {m.get('ctr_before')}% → {m.get('ctr_after')}%")
    for url, e in (retrofit_state.get("articles") or {}).items():
        handle = e.get("handle", url.rstrip("/").rsplit("/", 1)[-1])[:42]
        if e.get("date") == TODAY_S:
            done.append(f"Retrofit [{e.get('action')}]: {handle} (+{e.get('added_words', '?')} Wörter)")
        m = e.get("measured")
        if m and m.get("date") == TODAY_S:
            icon = {"improved": "🟢", "no_lift": "⚪", "regressed": "🔴"}.get(m.get("outcome"), "⚪")
            b, a = m.get("before", {}), m.get("after", {})
            measured.append(f"{icon} {handle} [{e.get('action')}]: Klicks {b.get('clicks')}→{a.get('clicks')}, "
                            f"CTR {b.get('ctr')}%→{a.get('ctr')}%")
    if done or measured:
        L.append("🤖 AUTOMATISIERT UMGESETZT / GEMESSEN")
        for d in done[:4]:
            L.append(f"   ✅ {d}")
        for msr in measured[:4]:
            L.append(f"   📏 {msr}")
        L.append("")

    L.append(f"💶 KI-Kosten heute: ${cost_today:.4f}")
    L.append("")
    L.append("— Velluto SEO/GEO-Bot · Dashboard: https://leopold-cell.github.io/velluto-seo-bot/")

    body = "\n".join(L)
    is_friday = TODAY.weekday() == 4
    kind = "Wochenreport" if is_friday else "Report"
    flag = "⚠️ AKTION NÖTIG" if problems else "✅"
    subject = f"{flag} Velluto SEO/GEO {kind} — {TODAY_S}"
    return subject, body, bool(problems)


def main():
    # Cadence: a weekly SUMMARY every Friday; ALERTS whenever something needs
    # action (any day). On a normal weekday with nothing wrong → no email.
    try:
        subject, body, has_problems = build()
    except Exception as e:
        # Last-resort: even our own report failing is worth an alert.
        subject = f"⚠️ Velluto Report konnte nicht erstellt werden — {TODAY_S}"
        body = f"daily_report.py ist auf einen Fehler gelaufen:\n\n{e!r}\n\nBitte VPS/Logs prüfen."
        has_problems = True

    is_friday = TODAY.weekday() == 4
    if has_problems or is_friday:
        mailer.send_email(subject, body)
    else:
        print("   ✉ report skip — kein Problem & nicht Freitag (Wochenreport kommt Freitag)")


if __name__ == "__main__":
    main()
