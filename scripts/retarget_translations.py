#!/usr/bin/env python3
"""
One-off (operator 2026-12-28: "everything is optimised for revenue"): re-adapt the
GERMAN translation of existing articles to the German buying keyword with real search
volume (DataForSEO, data/keyword_volume_cache.json). The articles were translated
against their English title, so /de/ pages missed the terms Germans actually type.

Only the listed locale of the listed article is rewritten (title, body, meta) via the
normal market adaptation (price rules, legal heal, AI label). English stays untouched.
Done pairs are recorded in data/retarget_translations_state.json. Dry-run by default.

Usage:
  python3 scripts/retarget_translations.py            # plan
  python3 scripts/retarget_translations.py --apply
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
APPLY = "--apply" in sys.argv
STATE = os.path.join(ROOT, "data", "retarget_translations_state.json")

# handle -> {locale: keyword}   (monthly DE volume in the comment)
TARGETS = {
    "womens-cycling-glasses-why-fit-beats-gender-labels": {"de": "damen fahrradbrille"},          # 1900
    "best-gravel-bike-sunglasses-2026-fit-lenses-anti-fog-guide": {"de": "gravel bike brille"},   # 140
    "buy-cycling-glasses-with-interchangeable-lenses-2026-guide": {"de": "fahrradbrille wechselgläser"},  # 90
    "cycling-glasses-for-narrow-faces-2026-the-complete-buyers-guide": {"de": "fahrradbrille schmales gesicht"},  # 70
}


def main() -> None:
    try:
        state = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        state = {}
    todo = [(h, loc, kw) for h, m in TARGETS.items() for loc, kw in m.items()
            if f"{h}|{loc}" not in state]
    if not todo:
        print("   Retarget: nichts offen")
        return
    for h, loc, kw in todo:
        print(f"   offen: [{loc}] {h} → „{kw}“")
    if not APPLY:
        print("   DRY-RUN — nichts geändert")
        return

    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"), override=True)
    import requests
    import seo_bot
    from briefs.quality_gate import strip_em_dashes
    from commercial_config import load_commercial_config
    commercial = load_commercial_config()
    for h, loc, kw in todo:
        r = requests.get(
            f"https://{seo_bot.SHOPIFY_STORE}/admin/api/2024-01/blogs/{seo_bot.BLOG_ID}/articles.json",
            params={"handle": h, "fields": "id,handle,title,body_html,summary_html"},
            headers=seo_bot.SHOPIFY_HEADERS, timeout=20)
        arts = r.json().get("articles", []) if r.status_code == 200 else []
        if not arts:
            print(f"   ✗ {h}: nicht gefunden")
            continue
        a = arts[0]
        post = {"title": a["title"], "body_html": a["body_html"], "keyword": kw,
                "meta_description": (a.get("summary_html") or "")[:155]}
        try:
            digests = seo_bot.get_translatable_digests(a["id"])
            ad = seo_bot.generate_market_adaptation(
                post, loc, {"keyword": kw, "intent": "reader ready to choose or buy"},
                commercial=commercial)
            if ad is None:
                print(f"   ✗ [{loc}] {h}: Rechts-Heilung ohne sauberes Ergebnis, alte Übersetzung bleibt")
                continue
            ok = seo_bot.register_shopify_translation(
                a["id"], loc, strip_em_dashes(ad["title"])[0],
                strip_em_dashes(ad["body_html"])[0],
                strip_em_dashes(ad.get("meta_desc", ""))[0], digests)
        except Exception as e:
            print(f"   ❌ [{loc}] {h}: {e}")
            continue
        if ok:
            state[f"{h}|{loc}"] = {"keyword": kw, "title": ad["title"], "done": dt.date.today().isoformat()}
            json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print(f"   ✅ [{loc}] {h} → {ad['title']}")


if __name__ == "__main__":
    main()
