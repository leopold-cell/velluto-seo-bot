#!/usr/bin/env python3
"""
Remove "Related reading" list items that link an article to itself.

The in-place winter rewrite of 2026-12-17 picked the article's own old title as a
related-reading candidate (the title had changed, so the self check missed it).
seo_bot.py no longer does that; this cleans what is live: the English body and every
translation. Only an <li> whose single link points at the article's OWN handle is
removed. Nothing else is touched. Idempotent, no LLM. Dry-run by default.

Usage:
  python3 scripts/strip_self_links.py            # report
  python3 scripts/strip_self_links.py --apply
"""
import os
import re
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from dotenv import load_dotenv  # noqa: E402
load_dotenv(dotenv_path=os.path.join(ROOT, ".env"), override=True)

import seo_bot  # noqa: E402
from content_retrofit import fetch_articles  # noqa: E402

APPLY = "--apply" in sys.argv
LOCALES = list(getattr(seo_bot, "TRANSLATE_LOCALES", ["de", "nl", "fr", "es", "it"]))


def strip_self(body: str, handle: str) -> tuple[str, int]:
    pat = re.compile(r'\s*<li>\s*<a\b[^>]*href="[^"]*/blogs/[^"/]+/' + re.escape(handle)
                     + r'"[^>]*>.*?</a>\s*</li>', re.S | re.I)
    return pat.subn("", body or "")


_Q = """query($id: ID!, $loc: String!) { translatableResource(resourceId: $id) {
  translatableContent { key digest }
  translations(locale: $loc) { key value } } }"""
_M = """mutation($id: ID!, $t: [TranslationInput!]!) {
  translationsRegister(resourceId: $id, translations: $t) { userErrors { field message } } }"""


def main() -> None:
    fixed = 0
    for a in fetch_articles():
        aid, handle = a["id"], a.get("handle", "")
        new_en, n = strip_self(a.get("body_html", ""), handle)
        if n:
            print(f"   {handle}: EN self-link x{n}")
            if APPLY:
                r = requests.put(
                    f"https://{seo_bot.SHOPIFY_STORE}/admin/api/2024-01/blogs/{seo_bot.BLOG_ID}/articles/{aid}.json",
                    headers=seo_bot.SHOPIFY_HEADERS, timeout=20,
                    json={"article": {"id": aid, "body_html": new_en}})
                if r.status_code not in (200, 201):
                    print(f"      ❌ EN update failed {r.status_code}")
                    continue
                fixed += 1
        if not n:
            continue   # translations follow the English body; only check where EN had one
        gid = f"gid://shopify/Article/{aid}"
        for loc in LOCALES:
            try:
                d = seo_bot.graphql_with_vars(_Q, {"id": gid, "loc": loc})
            except Exception as e:
                print(f"      ⚠️  {loc}: {e}")
                continue
            res = d.get("translatableResource") or {}
            digest = {c["key"]: c["digest"] for c in res.get("translatableContent", [])}
            tb = next((t["value"] for t in res.get("translations", []) if t["key"] == "body_html"), "")
            new_t, m = strip_self(tb, handle)
            if not tb:
                continue
            if m:
                print(f"   {handle}: {loc} self-link x{m}")
            if APPLY and digest.get("body_html"):
                # Re-register (also when EN changed, so the translation keeps a current digest).
                out = seo_bot.graphql_with_vars(_M, {"id": gid, "t": [{
                    "locale": loc, "key": "body_html", "value": new_t,
                    "translatableContentDigest": digest["body_html"]}]})
                errs = (out.get("translationsRegister") or {}).get("userErrors")
                if errs:
                    print(f"      ❌ {loc}: {errs}")
    print(f"   ✓ self-link cleanup: {fixed} EN bodies fixed" + ("" if APPLY else " (dry-run)"))


if __name__ == "__main__":
    main()
