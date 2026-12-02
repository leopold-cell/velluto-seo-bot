#!/usr/bin/env python3
"""
Long conversational queries from Search Console: the questions people type like prompts.

Tip from an Instagram reel (sergejgerber.marketing, 2026-11-17): in GSC use a custom regex
filter on the query, ^(?:\\S+\\s+){7,}\\S+$ , over 3 months. It lists queries of 8 or more
words, which are the ones that look like what people ask ChatGPT, Gemini or Claude. Our daily
export (gsc_data.json) keeps only the top 25 queries, so the long tail never showed up there.

This pulls those queries (read-only, one API call), keeps the useful columns and writes
data/gsc_long_queries.json. Use: (1) buyer questions to answer on the page that already ranks
for them, (2) keyword candidates for the queue, (3) wording for the GEO question bank.
It changes nothing by itself. Weekly gate, --force to rerun.

Usage:
  python3 scripts/gsc_long_queries.py
"""
import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

OUT = os.path.join(ROOT, "data", "gsc_long_queries.json")
MIN_WORDS = 8
DAYS = 90
REGEX = r"^(?:\S+\s+){%d,}\S+$" % (MIN_WORDS - 1)
_BRAND = re.compile(r"velluto", re.I)


def main() -> None:
    try:
        prev = json.load(open(OUT, encoding="utf-8"))
        last = prev.get("date")
        has_pages = any("page" in q for q in prev.get("queries", [])[:5])
        if last and has_pages and (dt.date.today() - dt.date.fromisoformat(last)).days < 7 \
                and "--force" not in sys.argv:
            print("   GSC lange Suchanfragen: noch aktuell, nichts zu tun")
            return
    except Exception:
        pass
    try:
        from ctr_optimizer import _gsc_query, _gsc_token
    except Exception as e:
        print(f"   GSC lange Suchanfragen: ctr_optimizer nicht ladbar ({e}) — übersprungen")
        return
    token = _gsc_token()
    if not token:
        print("   GSC lange Suchanfragen: keine GSC-Zugangsdaten — übersprungen")
        return
    today = dt.date.today()
    try:
        rows = _gsc_query(token, {
            "startDate": (today - dt.timedelta(days=DAYS)).isoformat(),
            "endDate": today.isoformat(),
            "dimensions": ["query", "page"],
            "dimensionFilterGroups": [{"filters": [
                {"dimension": "query", "operator": "includingRegex", "expression": REGEX}]}],
            "rowLimit": 1000,
        })
    except Exception as e:
        print(f"   GSC lange Suchanfragen: Abfrage fehlgeschlagen ({str(e)[:80]}) — übersprungen")
        return
    out = []
    for r in rows:
        keys = r.get("keys") or [""]
        q, page = keys[0], (keys[1] if len(keys) > 1 else "")
        if not q or _BRAND.search(q):
            continue
        out.append({"query": q, "page": page, "words": len(q.split()),
                    "impressions": int(r.get("impressions", 0)),
                    "clicks": int(r.get("clicks", 0)), "position": round(float(r.get("position", 0)), 1)})
    # One row per query and ranking page; keep the page that shows most for each query.
    best: dict[str, dict] = {}
    for x in out:
        if x["query"] not in best or x["impressions"] > best[x["query"]]["impressions"]:
            best[x["query"]] = x
    out = sorted(best.values(), key=lambda x: (-x["impressions"], x["position"]))
    json.dump({"date": today.isoformat(), "window_days": DAYS, "min_words": MIN_WORDS,
               "count": len(out), "queries": out[:300]},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"   GSC lange Suchanfragen: {len(out)} Anfragen mit ≥{MIN_WORDS} Wörtern ({DAYS} Tage). Top:")
    for x in out[:8]:
        print(f"     {x['impressions']:>4} Impr · Pos {x['position']:>5} · {x['query'][:60]} → {x.get('page','')[-60:]}")


if __name__ == "__main__":
    main()
