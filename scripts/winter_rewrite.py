#!/usr/bin/env python3
"""
One-off (operator, 2026-12-16): rewrite the four winter articles published before
the apparel fix IN PLACE (same URL/handle). They carried a StradaPro product card,
the 4-colour glasses strip, "from 69 EUR", a glasses hero and the "cycling glasses"
tag although each is about a winter product.

Runs the normal generation pipeline (quality gate, legal heal, AI label) with
replace_id, so the new body links, shows and prices the product from the title,
then re-registers the translations (de, nl, fr, es, it) from the new English text.

Idempotent: a done article is recorded in data/winter_rewrite_state.json and never
rewritten again. At most MAX_PER_RUN per run (cost). Dry-run by default.

Usage:
  python3 scripts/winter_rewrite.py            # list what would be rewritten
  python3 scripts/winter_rewrite.py --apply
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APPLY = "--apply" in sys.argv
STATE = os.path.join(ROOT, "data", "winter_rewrite_state.json")
MAX_PER_RUN = 4

# article id -> keyword it was written for
TARGETS = {
    621338788181: "buy cycling balaclava",
    621386662229: "winter cycling gifts under 50 euro",
    621444858197: "buy thermal cycling gloves",
    621510000981: "best winter cycling gloves with touchscreen",
}


def _load() -> dict:
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {}


def _save(state: dict) -> None:
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def main() -> None:
    state = _load()
    todo = [(aid, kw) for aid, kw in TARGETS.items() if str(aid) not in state]
    if not todo:
        print("   ✓ winter rewrite: all done")
        return
    print(f"   winter rewrite: {len(todo)} open: " + ", ".join(kw for _, kw in todo))
    if not APPLY:
        print("   DRY-RUN — nothing changed")
        return

    from dotenv import load_dotenv
    load_dotenv(dotenv_path=os.path.join(ROOT, ".env"), override=True)
    import datetime
    import seo_bot
    from commercial_config import load_commercial_config

    products = seo_bot.get_products()
    commercial = load_commercial_config()
    for aid, kw in todo[:MAX_PER_RUN]:
        print(f"\n── Rewriting {aid}: {kw} ──")
        try:
            seo_bot.publish_de_primary(
                {"keyword": kw, "keyword_en": kw, "phase": "rewrite", "art_num": None},
                products, commercial=commercial, replace_id=aid)
        except Exception as e:
            print(f"   ❌ rewrite failed: {e}")
            continue
        state[str(aid)] = {"keyword": kw, "done": datetime.date.today().isoformat()}
        _save(state)
        print("   ✅ rewritten in place")


if __name__ == "__main__":
    main()
