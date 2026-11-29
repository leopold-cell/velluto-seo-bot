#!/usr/bin/env python3
"""
Delivery notice at the top of the translations for countries Velluto does not serve.

Velluto delivers only to Germany, Austria, Switzerland and the Netherlands (operator,
2026-11-29). The Spanish, Italian, French, Danish, Norwegian, Polish, Portuguese and Swedish
translations are still live and bring visitors who add to cart and cannot check out; a line
such as "free shipping over 89 EUR" could also mislead them (§ 5 UWG). This puts one short
sentence at the top of those translations. German and Dutch (delivery countries) and the
English original are not touched.

Idempotent (marker class velluto-delivery-notice), at most MAX_PER_RUN articles per run,
no LLM, only REST + GraphQL. Dry-run by default; run.sh passes --apply.

Usage:
  python3 scripts/delivery_notice_retrofit.py            # dry-run
  python3 scripts/delivery_notice_retrofit.py --apply
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APPLY = "--apply" in sys.argv
MAX_PER_RUN = 25
STATE = os.path.join(ROOT, "data", "delivery_notice_state.json")
MARK = "velluto-delivery-notice"

TEXT = {
    "es": "Aviso: Velluto solo entrega actualmente en Alemania, Austria, Suiza y los Países Bajos.",
    "it": "Nota: Velluto consegna attualmente solo in Germania, Austria, Svizzera e Paesi Bassi.",
    "fr": "Remarque : Velluto ne livre actuellement qu'en Allemagne, en Autriche, en Suisse et aux Pays-Bas.",
    "da": "Bemærk: Velluto leverer i øjeblikket kun til Tyskland, Østrig, Schweiz og Holland.",
    "nb": "Merk: Velluto leverer for øyeblikket bare til Tyskland, Østerrike, Sveits og Nederland.",
    "pl": "Uwaga: Velluto dostarcza obecnie tylko do Niemiec, Austrii, Szwajcarii i Holandii.",
    "pt-PT": "Aviso: a Velluto entrega atualmente apenas na Alemanha, Áustria, Suíça e Países Baixos.",
    "sv": "Observera: Velluto levererar för närvarande bara till Tyskland, Österrike, Schweiz och Nederländerna.",
}


def notice_html(lang: str) -> str:
    return (f'<p class="{MARK}" style="margin:0 0 1.5em;padding:.7em 1em;border:1px solid #ddd;'
            f'font-size:.9em"><strong>{TEXT[lang]}</strong></p>')


def add_notice(body: str, lang: str) -> tuple[str, bool]:
    """Put the notice at the very top. Unchanged when it is already there."""
    if not body or MARK in body:
        return body, False
    return notice_html(lang) + "\n\n" + body, True


def _state() -> set:
    try:
        return set(json.load(open(STATE, encoding="utf-8")))
    except Exception:
        return set()


def main() -> None:
    import requests
    from seo_bot import (BLOG_ID, SHOPIFY_HEADERS, SHOPIFY_STORE, get_translatable_digests,
                         graphql_with_vars, register_shopify_translation)

    api = f"https://{SHOPIFY_STORE}/admin/api/2024-01"
    url = (f"{api}/blogs/{BLOG_ID}/articles.json"
           "?fields=id,handle&limit=250&published_status=published")
    arts = []
    while url:
        r = requests.get(url, headers=SHOPIFY_HEADERS, timeout=30)
        r.raise_for_status()
        arts.extend(r.json().get("articles", []))
        url = next((p.split(";")[0].strip(" <>")
                    for p in r.headers.get("Link", "").split(",")
                    if 'rel="next"' in p), None)

    done = _state()
    todo = [a for a in arts if a["id"] not in done]
    print(f"=== delivery_notice_retrofit [{'APPLY' if APPLY else 'DRY-RUN'}] — "
          f"{len(todo)} von {len(arts)} Artikeln offen ===")
    changed = 0
    for a in todo[:MAX_PER_RUN]:
        gid = f"gid://shopify/Article/{a['id']}"
        digests = None
        ok_all = True
        for loc in TEXT:
            res = graphql_with_vars(
                "query($id: ID!, $l: String!){ translatableResource(resourceId: $id)"
                "{ translations(locale: $l){ key value } } }", {"id": gid, "l": loc})
            tx = {t["key"]: t["value"] for t in
                  ((res.get("translatableResource") or {}).get("translations") or [])}
            new_body, ok = add_notice(tx.get("body_html", ""), loc)
            if not ok:
                continue
            print(f"  [{loc}] {a['handle']}")
            if APPLY:
                digests = digests or get_translatable_digests(a["id"])
                reg = register_shopify_translation(
                    a["id"], loc, title=tx.get("title", ""), body_html=new_body,
                    meta_desc=tx.get("meta_description", tx.get("summary_html", "")),
                    digests=digests)
                ok_all &= bool(reg)
                changed += 1 if reg else 0
        if APPLY and ok_all:
            done.add(a["id"])
    if APPLY:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump(sorted(done), open(STATE, "w", encoding="utf-8"))
        left = len([a for a in arts if a["id"] not in done])
        print(f"\n{changed} Fassung(en) gekennzeichnet, {left} Artikel offen." if left
              else f"\n{changed} Fassung(en) gekennzeichnet, alle Artikel erledigt.")
    else:
        print("\nDRY-RUN — mit --apply schreiben.")


if __name__ == "__main__":
    main()
