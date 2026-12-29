#!/usr/bin/env python3
"""
After an operator-approved merge (merge_duplicates.MANUAL_GROUPS, 2026-12-28): rewrite
each group's WINNER once, in place (same URL), so the one page left covers what the
merged variants covered. Then all languages are re-adapted from the new English text.

Reads the winners from data/merge_duplicates_log.json (entries with a "group"); a winner
is rewritten once, recorded in data/consolidate_rewrite_state.json. No-op until the merge
has run. Dry-run by default.

Usage:
  python3 scripts/consolidate_rewrite.py            # plan
  python3 scripts/consolidate_rewrite.py --apply
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
APPLY = "--apply" in sys.argv
LOG = os.path.join(ROOT, "data", "merge_duplicates_log.json")
STATE = os.path.join(ROOT, "data", "consolidate_rewrite_state.json")
MAX_TRIES = 3


def _updated_at(seo_bot, article_id):
    import requests
    try:
        r = requests.get(
            f"https://{seo_bot.SHOPIFY_STORE}/admin/api/2024-01/blogs/{seo_bot.BLOG_ID}/articles/{article_id}.json",
            params={"fields": "updated_at"}, headers=seo_bot.SHOPIFY_HEADERS, timeout=20)
        return r.json().get("article", {}).get("updated_at")
    except Exception:
        return None

# Market keywords for the translations: the buying guide is the blog page closest to
# the category head terms, so its translations target them (DataForSEO volumes,
# data/keyword_volume_cache.json): radsportbrille 6600 / fahrradbrille 8100 (DE),
# lunettes cyclisme 2900 (FR), occhiali ciclismo 3600 (IT), fietsbril kopen 50 (NL).
MARKET_KEYWORDS = {
    "cycling glasses buying guide": {"de": "radsportbrille kaufen", "nl": "fietsbril kopen",
                                     "fr": "lunettes cyclisme", "it": "occhiali ciclismo",
                                     "es": "gafas de ciclismo"},
}

# The quality gate rejected both rewrites on 29.12. three times each for: competitor
# prices written as amounts next to Velluto, the Chromo price in a table row without
# the word Chromo, the Chromo and the StradaPro in one sentence with "photochromic",
# and naming prescription/polarised lenses even as "not for you". These rules keep
# the rewrite inside the gate.
_GATE_RULES = (
    " HARD RULES FOR THIS PAGE: (1) The only prices you write are 'from 69 EUR' for the "
    "StradaPro and '119 EUR' in a sentence that names the Chromo; never write a "
    "competitor price or a price range as a number, describe it in words (premium, "
    "mid-range). (2) Never put the Chromo and the StradaPro in the same sentence; give "
    "the Chromo its own paragraph. (3) Do not mention prescription, polarised or "
    "mirrored lenses at all. (4) No table row may contain a price.")

# keyword + what the single page must now cover (from the merged variants)
BRIEFS = {
    "oakley alternatives for cyclists": (
        "The one Velluto page for 'Oakley alternatives for cyclists' (eight variants were "
        "merged into it). Cover, in this order: a direct 40-70 word answer; a comparison "
        "table of 7 alternatives by weight, lens system, UV protection and price RANGE "
        "(no invented competitor prices, competitors neutral or positive, no outbound "
        "competitor links); why riders look for an alternative (weight, price, lens "
        "flexibility); where the Velluto StradaPro fits (25 g, UV400, interchangeable "
        "lenses, anti-fog, adjustable nose pads, from 69 EUR, 30-day trial); who should "
        "still buy Oakley; FAQ." + _GATE_RULES),
    "cycling glasses buying guide": (
        "The one Velluto buying guide for cycling glasses (four variants were merged into "
        "it). Cover: a direct 40-70 word answer; lens tint and light conditions; fit and "
        "nose pads; weight; UV protection; anti-fog and ventilation; interchangeable vs "
        "photochromic lenses (photochromic = Velluto Chromo, never the StradaPro); what a "
        "fair price is (ranges); a short checklist; where Velluto fits (StradaPro from "
        "69 EUR, Chromo 119 EUR, 30-day trial on the StradaPro); FAQ." + _GATE_RULES),
}


def _load(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def main() -> None:
    log = _load(LOG, [])
    state = _load(STATE, {})
    winners = {}
    for e in log:
        for m in e.get("merged", []):
            if m.get("group") in BRIEFS:
                winners[m["group"]] = m["winner"]
    todo = {g: h for g, h in winners.items() if h not in state}
    if not todo:
        print("   Konsolidierung: nichts offen" + ("" if winners else " (Merge noch nicht gelaufen)"))
        return
    for g, h in todo.items():
        print(f"   offen: {h}  ← Gruppe '{g}'")
    if not APPLY:
        print("   DRY-RUN — nichts geändert")
        return

    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"), override=True)
    import requests
    import seo_bot
    from commercial_config import load_commercial_config
    products = seo_bot.get_products()
    commercial = load_commercial_config()
    for g, h in todo.items():
        r = requests.get(
            f"https://{seo_bot.SHOPIFY_STORE}/admin/api/2024-01/blogs/{seo_bot.BLOG_ID}/articles.json",
            params={"handle": h, "fields": "id,handle"}, headers=seo_bot.SHOPIFY_HEADERS, timeout=20)
        arts = r.json().get("articles", []) if r.status_code == 200 else []
        if not arts:
            print(f"   ✗ {h}: Artikel nicht gefunden")
            continue
        print(f"\n── Neufassung {h} ({g}) ──")
        before = _updated_at(seo_bot, arts[0]["id"])
        try:
            seo_bot.publish_de_primary(
                {"keyword": g, "keyword_en": g, "phase": "consolidate", "art_num": None,
                 "angle": BRIEFS[g], "market_keywords": MARKET_KEYWORDS.get(g)},
                products, commercial=commercial, replace_id=arts[0]["id"])
        except Exception as e:
            print(f"   ❌ Neufassung fehlgeschlagen: {e}")
            continue
        if _updated_at(seo_bot, arts[0]["id"]) == before:
            # publish_de_primary returns quietly when the gate or the legal check blocks
            # the article: nothing was replaced, so this is not done. Retry on later
            # runs, at most MAX_TRIES days, then stop and report.
            tries = state.setdefault("_tries", {})
            tries[h] = tries.get(h, 0) + 1
            print(f"   ⚠️  nicht ersetzt (Quality-Gate/Legal blockiert), Versuch {tries[h]}/{MAX_TRIES}")
            if tries[h] >= MAX_TRIES:
                state[h] = {"group": g, "failed": dt.date.today().isoformat()}
            json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            continue
        state[h] = {"group": g, "done": dt.date.today().isoformat()}
        json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("   ✅ neu gefasst (gleiche URL), Übersetzungen neu")


if __name__ == "__main__":
    main()
