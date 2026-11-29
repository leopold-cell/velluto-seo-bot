#!/usr/bin/env python3
"""
Night Glow is no longer part of the SEO automation (operator, 2026-11-30).

1. Strips the paragraph scripts/link_night_glow.py (now deleted) had inserted into the gift
   articles, in the English body and every translation. Only elements with the class
   velluto-night-glow-gift are removed; nothing else is touched.
2. Lists the published articles whose English text still mentions Night Glow (the two
   articles written for "cycling gifts under 25 euro" and "stocking fillers" before the
   decision) in data/night_glow_mentions.json, for a human to decide on. It never edits those.

Idempotent, no LLM. Dry-run by default; run.sh passes --apply.

Usage:
  python3 scripts/remove_night_glow.py            # dry-run
  python3 scripts/remove_night_glow.py --apply
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APPLY = "--apply" in sys.argv
OUT = os.path.join(ROOT, "data", "night_glow_mentions.json")
_GIFT_HANDLE = re.compile(r"gift|stocking|geschenk", re.I)
_PARA = re.compile(r'\s*<p\b[^>]*\bvelluto-night-glow-gift\b[^>]*>.*?</p>\s*', re.S | re.I)
_MENTION = re.compile(r"night[- ]glow|valve[- ]cap|ventilkappen", re.I)


def strip_paragraph(body: str) -> tuple[str, bool]:
    new = _PARA.sub("\n\n", body or "")
    return new.strip() if new != body else body, new != body


def main() -> None:
    import requests
    from seo_bot import (BLOG_ID, SHOP_LOCALES, SHOPIFY_HEADERS, SHOPIFY_STORE,
                         get_translatable_digests, graphql_with_vars,
                         register_shopify_translation)

    api = f"https://{SHOPIFY_STORE}/admin/api/2024-01"
    url = (f"{api}/blogs/{BLOG_ID}/articles.json"
           "?fields=id,handle,body_html&limit=250&published_status=published")
    arts = []
    while url:
        r = requests.get(url, headers=SHOPIFY_HEADERS, timeout=30)
        r.raise_for_status()
        arts.extend(r.json().get("articles", []))
        url = next((p.split(";")[0].strip(" <>")
                    for p in r.headers.get("Link", "").split(",")
                    if 'rel="next"' in p), None)

    removed, mentions = 0, []
    for a in arts:
        body = a.get("body_html") or ""
        new_body, changed = strip_paragraph(body)
        if changed:
            print(f"  [en] {a['handle']}: Night-Glow-Absatz entfernen")
            if APPLY:
                resp = requests.put(f"{api}/blogs/{BLOG_ID}/articles/{a['id']}.json",
                                    headers=SHOPIFY_HEADERS, timeout=30,
                                    json={"article": {"id": a["id"], "body_html": new_body}})
                removed += 1 if resp.status_code == 200 else 0
        if _GIFT_HANDLE.search(a.get("handle", "")):
            gid = f"gid://shopify/Article/{a['id']}"
            digests = None
            for loc in SHOP_LOCALES:
                res = graphql_with_vars(
                    "query($id: ID!, $l: String!){ translatableResource(resourceId: $id)"
                    "{ translations(locale: $l){ key value } } }", {"id": gid, "l": loc})
                tx = {t["key"]: t["value"] for t in
                      ((res.get("translatableResource") or {}).get("translations") or [])}
                t_new, t_changed = strip_paragraph(tx.get("body_html", ""))
                if not t_changed:
                    continue
                print(f"  [{loc}] {a['handle']}: Night-Glow-Absatz entfernen")
                if APPLY:
                    digests = digests or get_translatable_digests(a["id"])
                    ok = register_shopify_translation(
                        a["id"], loc, title=tx.get("title", ""), body_html=t_new,
                        meta_desc=tx.get("meta_description", tx.get("summary_html", "")),
                        digests=digests)
                    removed += 1 if ok else 0
        if _MENTION.search(re.sub(r"<[^>]+>", " ", new_body)):
            mentions.append(a["handle"])
    if APPLY:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        json.dump({"mentions": mentions}, open(OUT, "w", encoding="utf-8"), indent=1)
    print(f"\n{removed} Absatz/Absätze entfernt. Artikel, die Night Glow noch erwähnen: "
          f"{len(mentions)} {mentions}" if APPLY else "\nDRY-RUN — mit --apply schreiben.")


if __name__ == "__main__":
    main()
