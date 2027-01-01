#!/usr/bin/env python3
"""
Content pruning audit (operator 2027-01-01): which blog articles earn nothing and drag
the site down?

Google rates a site partly as a whole. Many thin, overlapping or dead pages dilute the
signals of the good ones and split clicks between near-duplicates (we merged 12 on
29.12.). Pruning = for every weak page decide: improve it, merge it into a stronger page
(301), or take it out of the index. Never deleted blindly: a page with links, AI
citations, orders or seasonal demand stays.

REPORT ONLY. Nothing is changed; the operator decides per page. Writes
data/content_pruning.json and docs/content_pruning.md. Weekly (7-day gate).

Rules (90-day Search Console window, all locales of a page added up):
  too_young  published < 120 days ago: no verdict yet (SEO needs months)
  keep       >= 10 clicks, or cited by Perplexity/Gemini/ChatGPT, or a merge winner
  improve    >= 200 impressions but < 10 clicks: demand exists, the page does not convert
             it into clicks (title, direct answer, freshness)
  merge      < 3 clicks and < 200 impressions, and another live article covers the same
             topic (word overlap): 301 into that article
  prune      < 3 clicks and < 200 impressions, no overlapping article: noindex or 301 to
             the closest collection, after a human look
  watch      everything else

Usage:
  python3 scripts/content_pruning.py           # weekly, gated
  python3 scripts/content_pruning.py --force
"""
import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
OUT = os.path.join(ROOT, "data", "content_pruning.json")
MD = os.path.join(ROOT, "docs", "content_pruning.md")
BLOG = "/blogs/velluto-the-magazine/"
MIN_AGE = 120
_STOP = {"the", "a", "an", "for", "of", "in", "on", "to", "and", "with", "best", "buy", "vs",
         "2025", "2026", "2027", "cycling", "road", "glasses", "guide", "complete", "what",
         "how", "your", "you", "velluto", "full", "know", "why"}


def _tokens(s: str) -> set:
    out = set()
    for w in re.findall(r"[a-z0-9]+", (s or "").lower()):
        if w in _STOP or w.isdigit():
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "ses")):
            w = w[:-1]
        out.add(w)
    return out


def _gsc_pages() -> dict:
    """{handle: {clicks, impressions, position}} over 90 days, all locales summed."""
    from ctr_optimizer import _gsc_query, _gsc_token
    tok = _gsc_token()
    if not tok:
        raise RuntimeError("no GSC token")
    today = dt.date.today()
    rows = _gsc_query(tok, {
        "startDate": (today - dt.timedelta(days=90)).isoformat(),
        "endDate": today.isoformat(), "dimensions": ["page"], "rowLimit": 5000,
        "dimensionFilterGroups": [{"filters": [
            {"dimension": "page", "operator": "contains", "expression": BLOG}]}]})
    out: dict = {}
    for r in rows:
        h = r["keys"][0].split(BLOG)[-1].strip("/").split("?")[0]
        s = out.setdefault(h, {"clicks": 0, "impressions": 0, "_pos": 0.0})
        s["clicks"] += int(r.get("clicks", 0))
        s["impressions"] += int(r.get("impressions", 0))
        s["_pos"] += float(r.get("position", 0)) * int(r.get("impressions", 0))
    for s in out.values():
        s["position"] = round(s.pop("_pos") / s["impressions"], 1) if s["impressions"] else None
    return out


def _ai_cited() -> set:
    cited = set()
    for f in ("perplexity_geo.json", "gemini_geo.json", "chatgpt_geo.json"):
        try:
            hist = json.load(open(os.path.join(ROOT, "data", f), encoding="utf-8"))
        except Exception:
            continue
        for e in hist[-8:]:
            for url in (e.get("velluto_pages") or {}):
                if BLOG in url:
                    cited.add(url.split(BLOG)[-1].strip("/"))
    return cited


def _merge_winners() -> set:
    try:
        log = json.load(open(os.path.join(ROOT, "data", "merge_duplicates_log.json"), encoding="utf-8"))
    except Exception:
        return set()
    return {m["winner"] for e in log for m in e.get("merged", [])}


def main() -> None:
    force = "--force" in sys.argv
    try:
        prev = json.load(open(OUT, encoding="utf-8"))
        if not force and (dt.date.today() - dt.date.fromisoformat(prev["date"])).days < 7:
            print("   Pruning-Audit: diese Woche schon gelaufen")
            return
    except Exception:
        pass
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"), override=True)
    from content_retrofit import fetch_articles
    import requests
    import seo_bot

    arts = fetch_articles()
    # published_at for the age rule
    meta = {}
    url = (f"https://{seo_bot.SHOPIFY_STORE}/admin/api/2024-01/blogs/{seo_bot.BLOG_ID}/articles.json"
           "?fields=id,handle,published_at&limit=250&published_status=published")
    r = requests.get(url, headers=seo_bot.SHOPIFY_HEADERS, timeout=30)
    for a in r.json().get("articles", []):
        meta[a["handle"]] = a.get("published_at") or ""
    try:
        gsc = _gsc_pages()
    except Exception as e:
        print(f"   Pruning-Audit: keine GSC-Daten ({e}) — übersprungen")
        return
    cited, winners = _ai_cited(), _merge_winners()
    today = dt.date.today()
    toks = {a["handle"]: _tokens(a["handle"] + " " + a.get("title", "")) for a in arts}
    rows = []
    for a in arts:
        h = a["handle"]
        s = gsc.get(h, {"clicks": 0, "impressions": 0, "position": None})
        try:
            age = (today - dt.date.fromisoformat(meta.get(h, "")[:10])).days
        except Exception:
            age = 999
        words = len(re.sub(r"<[^>]+>", " ", a.get("body_html") or "").split())
        row = {"handle": h, "title": a.get("title", ""), "age_days": age, "words": words, **s}
        if age < MIN_AGE:
            row["verdict"] = "too_young"
        elif s["clicks"] >= 10 or h in cited or h in winners:
            row["verdict"] = "keep"
            row["why"] = "AI-zitiert" if h in cited else ("Merge-Gewinner" if h in winners else "")
        elif s["impressions"] >= 200:
            row["verdict"] = "improve"
        elif s["clicks"] < 3:
            best, score = None, 0.0
            for o in arts:
                if o["handle"] == h:
                    continue
                a_t, b_t = toks[h], toks[o["handle"]]
                if a_t and b_t:
                    j = len(a_t & b_t) / len(a_t | b_t)
                    if j > score:
                        best, score = o["handle"], j
            if best and score >= 0.5:
                row.update(verdict="merge", into=best, overlap=round(score, 2),
                           into_clicks=gsc.get(best, {}).get("clicks", 0))
            else:
                row["verdict"] = "prune"
        else:
            row["verdict"] = "watch"
        rows.append(row)
    order = {"prune": 0, "merge": 1, "improve": 2, "watch": 3, "keep": 4, "too_young": 5}
    rows.sort(key=lambda x: (order[x["verdict"]], -x["impressions"]))
    counts = {v: sum(1 for x in rows if x["verdict"] == v) for v in order}
    json.dump({"date": today.isoformat(), "window_days": 90, "counts": counts, "articles": rows},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    L = [f"# Content-Pruning-Audit ({today.isoformat()}, 90 Tage GSC)", "",
         "Nur Bericht, nichts geändert. " + ", ".join(f"{k}: {v}" for k, v in counts.items()), ""]
    for v, head in (("prune", "Aus dem Index nehmen oder auf Kollektion umleiten (von Hand prüfen)"),
                    ("merge", "In stärkeren Artikel zusammenführen (301)"),
                    ("improve", "Nachfrage da, Klicks fehlen: Titel, direkte Antwort, Aktualität")):
        L += [f"## {head}", "", "| Artikel | Klicks | Impr. | Pos. | Alter | Wörter | Ziel |", "|---|---|---|---|---|---|---|"]
        for x in [x for x in rows if x["verdict"] == v]:
            L.append(f"| {x['handle']} | {x['clicks']} | {x['impressions']} | {x['position'] or '-'} | "
                     f"{x['age_days']} d | {x['words']} | {x.get('into', '')} |")
        L.append("")
    open(MD, "w", encoding="utf-8").write("\n".join(L))
    print(f"   Pruning-Audit: {counts}")


if __name__ == "__main__":
    main()
