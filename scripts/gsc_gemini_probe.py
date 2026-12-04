#!/usr/bin/env python3
"""
Find out how the Search Console API exposes Gemini traffic (operator, 2026-12-04: "Search
Console now shows Gemini traffic"). The public API docs do not name a Gemini value yet, so
this asks the API directly: which `type` values it accepts, and which searchAppearance values
the property has. Read-only, a handful of calls, no LLM. Writes data/gsc_gemini_probe.json.
Runs once per day until it has an answer, then weekly.

Usage:
  python3 scripts/gsc_gemini_probe.py
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "data", "gsc_gemini_probe.json")
TYPES = ["web", "gemini", "geminiApp", "aiMode", "ai_mode", "googleAiMode", "aiOverview", "discover", "news"]


def main() -> None:
    try:
        prev = json.load(open(OUT, encoding="utf-8"))
        if prev.get("found") and (dt.date.today() - dt.date.fromisoformat(prev["date"])).days < 7:
            print("   GSC-Gemini-Test: Ergebnis aktuell, nichts zu tun")
            return
    except Exception:
        pass
    import requests
    from ctr_optimizer import GSC_SITE_URL, _gsc_token
    token = _gsc_token()
    if not token:
        print("   GSC-Gemini-Test: keine GSC-Zugangsdaten — übersprungen")
        return
    url = (f"https://searchconsole.googleapis.com/webmasters/v3/sites/{GSC_SITE_URL}"
           "/searchAnalytics/query")
    end = dt.date.today()
    base = {"startDate": (end - dt.timedelta(days=28)).isoformat(), "endDate": end.isoformat()}
    out = {"date": end.isoformat(), "types": {}, "search_appearance": None, "found": []}
    for t in TYPES:
        r = requests.post(url, headers={"Authorization": f"Bearer {token}"},
                          json={**base, "type": t, "rowLimit": 1}, timeout=30)
        if r.status_code == 200:
            rows = r.json().get("rows") or []
            tot = requests.post(url, headers={"Authorization": f"Bearer {token}"},
                                json={**base, "type": t, "dimensions": ["page"], "rowLimit": 25},
                                timeout=30).json().get("rows") or []
            out["types"][t] = {"ok": True, "clicks": sum(x.get("clicks", 0) for x in tot),
                               "impressions": sum(x.get("impressions", 0) for x in tot),
                               "top_pages": [(x["keys"][0], x.get("clicks", 0), x.get("impressions", 0))
                                             for x in tot[:10]]}
            if t not in ("web", "discover", "news"):
                out["found"].append(t)
        else:
            out["types"][t] = {"ok": False, "status": r.status_code, "error": r.text[:200]}
    r = requests.post(url, headers={"Authorization": f"Bearer {token}"},
                      json={**base, "dimensions": ["searchAppearance"], "rowLimit": 100}, timeout=30)
    if r.status_code == 200:
        out["search_appearance"] = [(x["keys"][0], x.get("clicks", 0), x.get("impressions", 0))
                                    for x in r.json().get("rows") or []]
        out["found"] += [a[0] for a in out["search_appearance"] if "gemini" in a[0].lower()
                         or "ai" in a[0].lower()]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"   GSC-Gemini-Test: akzeptierte Typen {[t for t, v in out['types'].items() if v.get('ok')]}, "
          f"Gemini/KI-Treffer: {out['found'] or 'keine'}")


if __name__ == "__main__":
    main()
