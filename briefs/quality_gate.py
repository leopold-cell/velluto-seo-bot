"""
Pre-publish quality gate (spec line 1610-1643).

Two-tier model:
  AUTO-FIX (silent):
    - Strip <a> tags pointing at competitor domains (text kept)
    - Inject mandatory homepage link in CTA if missing
    - Trim oversized meta_title / meta_description

  HARD-FAIL (blocks publish, logs to output/quality_gate_failures.json):
    - Primary keyword missing from title OR H1
    - Article body shorter than 600 words
    - Hard-coded price strings that disagree with current commercial config
    - Mandatory PAA questions (from brief) have no corresponding H2 in the body
    - No internal links at all

When HARD-FAIL occurs, the bot logs the issue and exits cleanly without
publishing (per Phase 4 decision: "Block publish, log, exit").
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
from typing import Any

import config_loader

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILURES_LOG = os.path.join(ROOT, "output", "quality_gate_failures.json")

HOMEPAGE_URL = "https://velluto-shop.com"
MIN_WORD_COUNT = 600


def _strip_html(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", html or "").strip()


def _word_count(html: str) -> int:
    return len(_strip_html(html).split())


# ── Auto-fix step 1: strip competitor outbound links ──────────────────────

def strip_competitor_links(html: str) -> tuple[str, list[str]]:
    """
    Find any <a href="..."> pointing at a forbidden competitor domain.
    Strip the <a> wrapper but keep the inner text.
    Returns (fixed_html, list_of_stripped_domains).
    """
    forbidden = config_loader.forbidden_outbound_domains()
    if not forbidden:
        return html, []
    stripped: list[str] = []

    def _repl(m: re.Match) -> str:
        href = m.group(1).lower()
        for dom in forbidden:
            if dom in href:
                stripped.append(dom)
                # Drop the <a ...> opener AND the matching </a>
                inner = m.group(2)
                return inner
        return m.group(0)

    pattern = re.compile(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                         re.IGNORECASE | re.DOTALL)
    fixed = pattern.sub(_repl, html)
    return fixed, stripped


# ── Auto-fix step 2: inject mandatory homepage link ───────────────────────

def ensure_homepage_link(html: str) -> tuple[str, bool]:
    """
    If https://velluto-shop.com is not linked anywhere in the body, inject a
    natural link near the end (before any FAQ section, falling back to body end).
    Returns (fixed_html, injected_bool).
    """
    if HOMEPAGE_URL in html:
        return html, False

    anchor_options = [
        "Velluto cycling eyewear", "Velluto", "premium cycling glasses by Velluto",
        "Velluto Strada Pro", "Velluto's cycling glasses collection",
    ]
    # Deterministic pick — use first option that's not already an anchor elsewhere
    anchor_text = anchor_options[0]
    injection = f'<p>Discover more about <a href="{HOMEPAGE_URL}">{anchor_text}</a>.</p>'

    # Prefer injection right before FAQ block; else right before </body> equivalent (end of html)
    if re.search(r'<h2[^>]*id=["\']sfaq', html, re.I):
        fixed = re.sub(r'(<h2[^>]*id=["\']sfaq)', injection + r"\1", html, count=1, flags=re.I)
    elif re.search(r'<details', html, re.I):
        fixed = re.sub(r'(<details)', injection + r"\1", html, count=1, flags=re.I)
    else:
        fixed = html + "\n" + injection

    return fixed, True


# ── Auto-fix step 1b: every Chromo link goes to the Chromo page ────────────────

# The operator wants all Chromo articles to point at one landing page, not at the
# product listing. The generation prompt says so, but a prompt is a request; this
# makes it true even if the model (or a product card) links the product URL.
CHROMO_PAGE_URL = "https://velluto-shop.com/pages/chromo"
_CHROMO_PRODUCT_HREF = re.compile(
    r"https?://velluto-shop\.com(?:/[a-z]{2}(?:-[a-z]{2,4})?)?/products/velluto-chromo(?:-(?:nero-fumo|nero-fuoco|bianco-lago|bianco-viola))?(?![\w-])"
    r"(?:\?[^\"'#\s]*)?(?:#[^\"'\s]*)?", re.I)


def normalize_chromo_links(html: str) -> tuple[str, int]:
    """Rewrite hrefs on the Chromo product URL (any locale prefix, any ?variant=)
    to the Chromo page. Returns (html, links_rewritten)."""
    return _CHROMO_PRODUCT_HREF.subn(CHROMO_PAGE_URL, html or "")


# ── Auto-fix step 2b: inject contextual money-page (StradaPro collection) link ──

# The canonical money page (verified 200; see scripts/fix_internal_links.py).
PRIMARY_COLLECTION_URL = "https://velluto-shop.com/collections/velluto-stradapro-cycling-glasses"


def ensure_money_page_link(html: str) -> tuple[str, bool]:
    """
    Funnel hardening: guarantee at least one CONTEXTUAL in-body link to the
    canonical StradaPro collection (the strongest money page). The product card
    links to a single product, and the collection otherwise only appears in the
    nav chrome (boilerplate Google discounts) — so ensure a real body link.
    Returns (fixed_html, injected_bool).
    """
    if "/collections/velluto-stradapro-cycling-glasses" in html:
        return html, False

    injection = ('<p>Compare the full lineup in the '
                 f'<a href="{PRIMARY_COLLECTION_URL}">Velluto StradaPro cycling glasses collection</a>.</p>')

    if re.search(r'<h2[^>]*id=["\']sfaq', html, re.I):
        fixed = re.sub(r'(<h2[^>]*id=["\']sfaq)', injection + r"\1", html, count=1, flags=re.I)
    elif re.search(r'<details', html, re.I):
        fixed = re.sub(r'(<details)', injection + r"\1", html, count=1, flags=re.I)
    else:
        fixed = html + "\n" + injection

    return fixed, True


# ── Auto-fix step 2c: inject contextual related-article internal links ─────────
# GEO audit (MEDIUM): internal linking depth too shallow — deep links between
# related articles improve crawl/retrieval depth for LLMs. Distinctive-token
# overlap keeps links topical (generic domain words are dropped as stopwords).

_REL_STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "with", "your", "you", "best", "top",
    "2024", "2025", "2026", "velluto", "cycling", "glasses", "sunglasses",
    "sportbrille", "sportbrillen", "bike", "bikes", "road", "ride", "riding",
    "how", "what", "why", "guide", "review", "reviews", "vs", "of", "to", "in",
    "on", "is", "are", "pro", "stradapro", "strada", "eyewear", "brille",
    "brillen", "fiets", "wielren", "wielrenbril", "fietsbril", "lens", "lenses",
}


def _rel_tokens(*texts: str) -> set[str]:
    toks: set[str] = set()
    for t in texts:
        for w in re.findall(r"[a-zA-Z]{3,}", (t or "").lower()):
            if w not in _REL_STOPWORDS:
                toks.add(w)
    return toks


def ensure_related_links(html: str, post: dict, related_articles: list | None,
                         max_links: int = 2) -> tuple[str, int]:
    """
    Inject up to `max_links` contextual links to thematically related existing
    articles (distinctive-token overlap). Each candidate must carry a ready-made
    absolute `url` (built by the caller, which knows the blog). Self and already-
    linked articles are skipped. Returns (fixed_html, links_injected).
    """
    if not related_articles:
        return html, 0

    self_handle = (post.get("handle") or "").strip().lower()
    self_title  = (post.get("title") or "").strip().lower()
    src = _rel_tokens(post.get("title", ""), post.get("keyword", ""), post.get("tags", ""))
    if not src:
        return html, 0

    scored: list[tuple[int, str, str, str]] = []
    for a in related_articles:
        title  = (a.get("title") or "").strip()
        url    = (a.get("url") or "").strip()
        handle = (a.get("handle") or "").strip().lower()
        if not title or not url:
            continue
        if self_handle and handle == self_handle:
            continue
        if self_title and title.lower() == self_title:
            continue
        if url in html:           # already linked in-body
            continue
        overlap = src & _rel_tokens(title, a.get("tags", ""))
        if overlap:
            scored.append((len(overlap), a.get("created_at", ""), title, url))

    if not scored:
        return html, 0

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    picks = scored[:max_links]
    items = "".join(f'<li><a href="{u}">{t}</a></li>' for _, _, t, u in picks)
    block = ('<aside class="vmag-related-inline"><p><strong>Related reading:</strong></p>'
             f'<ul>{items}</ul></aside>')

    if re.search(r'<h2[^>]*id=["\']sfaq', html, re.I):
        fixed = re.sub(r'(<h2[^>]*id=["\']sfaq)', block + r"\1", html, count=1, flags=re.I)
    elif re.search(r'<details', html, re.I):
        fixed = re.sub(r'(<details)', block + r"\1", html, count=1, flags=re.I)
    else:
        fixed = html + "\n" + block
    return fixed, len(picks)


# ── Auto-fix step 2d: drop redundant target-brand rows in "alternatives" tables ─
# An "alternatives to <Brand>" article must not fill its comparison table with
# multiple <Brand> models — keep ONE <Brand> row as the reference baseline and
# drop the rest. Rows are only removed, never added; no specs are fabricated.

_ALT_TARGET_BRANDS = [
    "Oakley", "Rudy Project", "POC", "100%", "Smith", "Julbo", "Uvex",
    "Koo", "Tifosi", "Bliz", "Kapvoe", "Evil Eye", "Roka", "Bollé", "Bolle",
    "Magicshine", "Scicon", "Alba Optics", "Goodr", "SunGod",
]


def alternatives_target_brand(title: str) -> str:
    """If the title frames the article as alternatives to a specific competitor,
    return that brand; else "". Only 'alternative(s)' titles qualify."""
    t = title or ""
    if not re.search(r"alternativ", t, re.I):
        return ""
    for b in _ALT_TARGET_BRANDS:
        if re.search(re.escape(b), t, re.I):
            return b
    return ""


def limit_brand_table_rows(html: str, brand: str, max_rows: int = 1) -> tuple[str, int]:
    """Within every <table>, keep at most `max_rows` rows whose FIRST cell names
    `brand`; drop the extras. Returns (fixed_html, rows_removed)."""
    if not brand:
        return html, 0
    pat = re.compile(re.escape(brand), re.I)
    removed = 0

    def fix_table(tm):
        nonlocal removed
        seen = 0

        def fix_row(rm):
            nonlocal seen, removed
            row = rm.group(0)
            cell = re.search(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)
            first = re.sub(r"<[^>]+>", "", cell.group(1)) if cell else ""
            if pat.search(first):
                seen += 1
                if seen > max_rows:
                    removed += 1
                    return ""
            return row

        return re.sub(r"<tr\b.*?</tr>", fix_row, tm.group(0), flags=re.S | re.I)

    fixed = re.sub(r"<table\b.*?</table>", fix_table, html, flags=re.S | re.I)
    return fixed, removed


# ── Auto-fix step 2e: symmetric Yes/No cells in comparison tables ──────────────
# Observed live: the same answer carried opposite spin depending on whose column
# it sat in.
#
#   Interchangeable Lenses | Yes, brand-specific | Yes, Oakley only | Yes, tool-free click-in
#   Trial Period           | Standard return …   | Standard return… | 30-day risk-free trial
#
# Every cell says "Yes", but the rival's qualifier narrows it and Velluto's widens
# it. That is asymmetric framing under § 6 UWG (the L3c rule in the generation
# prompt), and it reads as subtly disparaging even where each single word is true.
#
# The fix is symmetry, not censorship: where a cell answers Yes/No and then
# qualifies it, the qualifier goes — in EVERY column, Velluto's included. A row
# then compares like with like. Detail belongs in the prose, where it can be
# attributed and dated; a one-word table cell cannot carry it fairly.
_CELL_QUALIFIER_RE = re.compile(
    r"\b(Yes|No)\b\s*[,;:–—-]\s*[^<]{1,60}", re.I)


def normalize_comparison_cells(html: str) -> tuple[str, int]:
    """Reduce qualified Yes/No table cells to the bare answer.

    Only inside <table>, only <td> (a <th> is a header, not an answer), and only
    when the cell STARTS with Yes/No — a cell whose whole content is prose
    ("Passive ventilation") is left alone, because shortening it would invent an
    answer that isn't there. Returns (fixed_html, cells_changed).
    """
    changed = 0

    def fix_cell(m):
        nonlocal changed
        open_tag, inner, close_tag = m.group(1), m.group(2), m.group(3)
        # Text content only — the cell may wrap its answer in <strong>/<em>.
        text = re.sub(r"<[^>]+>", "", inner).strip()
        if not re.match(r"^\s*(?:Yes|No)\b\s*[,;:–—-]\s*\S", text, re.I):
            return m.group(0)
        new_inner, n = _CELL_QUALIFIER_RE.subn(lambda mm: mm.group(1), inner)
        if not n:
            return m.group(0)
        changed += 1
        return open_tag + new_inner + close_tag

    def fix_table(tm):
        return re.sub(r"(<td\b[^>]*>)(.*?)(</td>)", fix_cell, tm.group(0),
                      flags=re.S | re.I)

    fixed = re.sub(r"<table\b.*?</table>", fix_table, html, flags=re.S | re.I)
    return fixed, changed


def strip_em_dashes(html: str) -> tuple[str, bool]:
    """
    Phase 4.11: remove the em-dash '—' (and spaced en-dash ' – ') used as a
    sentence pause — the classic AI-writing tell. Replaced with a comma.

    Preserves: hyphens in compound words (anti-fog, UV400-certified, 30-day),
    URL slugs, and number ranges like '10–20' (en-dash WITHOUT surrounding spaces).
    """
    orig = html
    html = re.sub(r'\s*—\s*', ', ', html)   # em-dash (with/without spaces) → comma
    html = re.sub(r'\s+–\s+', ', ', html)   # ONLY spaced en-dash (pause) → comma; "10–20" stays
    # tidy up artifacts
    html = re.sub(r',\s*,', ', ', html)     # double comma
    html = re.sub(r'\s+,', ',', html)       # space before comma
    html = re.sub(r',\s*\.', '.', html)     # comma before period
    html = re.sub(r',\s*(</)', r'\1', html) # trailing comma before closing tag
    return html, (html != orig)


# ── HARD checks ────────────────────────────────────────────────────────────

def check_keyword_in_title_h1(post: dict, primary_keyword: str) -> list[str]:
    issues = []
    title = (post.get("title") or "").lower()
    body  = post.get("body_html") or ""
    kw    = primary_keyword.lower()
    kw_tokens = set(re.findall(r"\w+", kw))

    title_tokens = set(re.findall(r"\w+", title))
    if len(kw_tokens & title_tokens) < max(2, len(kw_tokens) - 2):
        issues.append(f"[KEYWORD] primary_keyword '{primary_keyword}' missing from title: '{title[:60]}'")

    h1_match = re.search(r'<h1[^>]*>(.*?)</h1>', body, re.I | re.S)
    if h1_match:
        h1_text = _strip_html(h1_match.group(1)).lower()
        h1_tokens = set(re.findall(r"\w+", h1_text))
        if len(kw_tokens & h1_tokens) < max(2, len(kw_tokens) - 2):
            issues.append(f"[KEYWORD] primary_keyword missing from H1: '{h1_text[:60]}'")
    else:
        # No H1 might be OK if title rendered separately by template; just warn
        pass
    return issues


def check_word_count(post: dict) -> list[str]:
    wc = _word_count(post.get("body_html", ""))
    if wc < MIN_WORD_COUNT:
        return [f"[WORD_COUNT] only {wc} words (min {MIN_WORD_COUNT})"]
    return []


VELLUTO_CONTEXT_TOKENS = (
    "velluto", "strada", "vellutopuro", "vellutovisione",
)
VELLUTO_CSS_TOKENS = ("product-price",)  # CSS class on product-card price div


def _is_velluto_price_context(body: str, match_start: int, match_end: int,
                              window: int = 80) -> bool:
    """
    Determines whether a price token is being attributed to Velluto.

    Logic: "same sentence wins."
      1. If the price is inside a class="product-price" element → Velluto.
      2. Otherwise find the SENTENCE containing the price.
         - If sentence mentions Velluto AND no competitor → Velluto.
         - If sentence mentions a competitor brand → skip (competitor's price).
         - If sentence has neither → check neighbouring sentence (within ±window).
         - If no brand anywhere nearby → market context, skip.
    """
    # 1. Inside a product-price CSS class → clearly Velluto
    snippet_wide = body[max(0, match_start - 60): match_end + 60].lower()
    if any(css in snippet_wide for css in VELLUTO_CSS_TOKENS):
        return True

    # Build competitor brand tokens
    competitors = config_loader.forbidden_outbound_domains()
    competitor_tokens = set()
    for d in competitors:
        brand = d.split(".")[0].lower()
        if len(brand) >= 3:
            competitor_tokens.add(brand)
    competitor_tokens.update({"oakley", "poc", "uvex", "rudy", "tifosi",
                              "scicon", "alba", "rapha", "evil eye", "100%"})

    body_lower = body.lower()
    s_start, s_end = _sentence_bounds(body_lower, match_start)
    sentence = body_lower[s_start:s_end]

    has_velluto_in_sentence    = any(t in sentence for t in VELLUTO_CONTEXT_TOKENS)
    has_competitor_in_sentence = any(t in sentence for t in competitor_tokens)

    if has_competitor_in_sentence:
        return False  # the sentence is about a competitor — their price
    if has_velluto_in_sentence:
        return True   # same sentence as Velluto and no competitor — Velluto's price

    # Neither brand in this sentence — fall back to small-window check
    snippet = body_lower[max(0, match_start - 40): match_end + 40]
    if any(t in snippet for t in competitor_tokens):
        return False
    if any(t in snippet for t in VELLUTO_CONTEXT_TOKENS):
        return True
    return False  # market context


# Block-level elements end a "sentence" too. The span used to run across several
# headings and boxes ("02: adjustable nose pads ..." through the next section), so a
# photochromic word two elements away was read next to a StradaPro mention.
_BLOCK_TAGS = ("<h3", "</h3>", "<h4", "</h4>", "<div", "</div>", "<ul", "</ul>", "<ol",
               "</ol>", "<table", "</table>", "<details", "</details>", "<summary",
               "</summary>", "<section", "</section>", "<blockquote", "</blockquote>",
               "<figure", "</figure>", "<aside", "</aside>", "<dt", "</dt>", "<dd", "</dd>")


def _sentence_bounds(text: str, pos: int) -> tuple[int, int]:
    """Find the sentence boundaries (period, ?, !, a <p> tag, a table row or a list
    item) around pos. Module-level so check_brand_facts judges the SAME sentence the
    attribution check judged — the negation exemption must not look at different text.

    Table rows and list items are boundaries because a comparison or gift table has
    no full stops: the whole table used to be ONE "sentence", so a row about the
    Chromo and a row about the StradaPro were read as a single claim."""
    start = 0
    for tok in [". ", "? ", "! ", "<p>", "</p>", "<br>", "<h1>", "<h2>",
                "<tr>", "<tr ", "</tr>", "<li>", "<li ", "</li>", *_BLOCK_TAGS]:
        i = text.rfind(tok, 0, pos)
        if i > start:
            start = i + len(tok)
    end = len(text)
    for tok in [". ", "? ", "! ", "</p>", "<br>", "</h1>", "</h2>",
                "</tr>", "<tr>", "<tr ", "</li>", "<li>", "<li ", *_BLOCK_TAGS]:
        i = text.find(tok, pos)
        if i != -1 and i < end:
            end = i
    return start, end


# ── Catalog-aware price tolerance ──────────────────────────────────────────────
_CATALOG_FALLBACK = [
    (69, ("stradapro", "strada pro", "starter vision kit")), (99, ("performance vision kit",)),
    (119, ("chromo", "ultimate vision kit")), (39, ("visione",)), (19, ("puro", "hard case")),
    (8, ("microfiber", "cleaning cloth", "cleaning spray")), (14, ("bidon", "drinking bottle")),
]
_CATALOG_CACHE: list | None = None


def _catalog() -> list[tuple[int, tuple[str, ...]]]:
    global _CATALOG_CACHE
    if _CATALOG_CACHE is None:
        try:
            import yaml
            path = os.path.join(ROOT, "config", "catalog_prices.yml")
            with open(path, encoding="utf-8") as f:
                rows = (yaml.safe_load(f) or {}).get("products") or []
            _CATALOG_CACHE = [(int(r["eur"]), tuple(t.lower() for t in r["tokens"]))
                              for r in rows if r.get("eur") and r.get("tokens")]
        except Exception:
            _CATALOG_CACHE = []
        if not _CATALOG_CACHE:
            _CATALOG_CACHE = list(_CATALOG_FALLBACK)
    return _CATALOG_CACHE


def _price_matches_named_product(body: str, start: int, end: int, amt: int) -> bool:
    """True when the sentence/table row holding this price names a product that
    really costs `amt` EUR."""
    low = body.lower()
    s0, s1 = _sentence_bounds(low, start)
    sentence = low[s0:s1]
    return any(price == amt and any(t in sentence for t in toks)
               for price, toks in _catalog())


def _plain_context(body: str, start: int, end: int, width: int = 80) -> str:
    """Tag-free text around a match, for log lines."""
    txt = re.sub(r"<[^>]+>", " ", body[max(0, start - width): end + width])
    return re.sub(r"\s+", " ", txt).strip()


def check_commercial_config(post: dict, market_code: str, commercial: dict | None) -> list[str]:
    """
    Flag VELLUTO-CONTEXT prices in the body that don't match the current
    commercial config. Prices presented as competitor/market context are
    intentionally NOT flagged — those are legitimate comparison content.
    """
    if not commercial:
        return []
    cfg = commercial.get(market_code) or {}
    expected = cfg.get("current_price")
    expected_curr = cfg.get("currency")
    if not expected or not expected_curr:
        return []

    body = post.get("body_html", "")
    issues: list[str] = []
    money_patterns = [
        (r"€\s*(\d{2,4})(?:[.,]\d{2})?",         "EUR"),
        (r"\$\s*(\d{2,4})(?:[.,]\d{2})?",         "USD"),
        (r"(?<![\d.,])(\d{2,4})(?:[.,]\d{2})?\s*EUR\b",                    "EUR"),
        (r"(?<![\d.,])(\d{2,4})(?:[.,]\d{2})?\s*USD\b",                    "USD"),
        (r"(?<![\d.,])(\d{2,4})(?:[.,]\d{2})?\s*DKK\b",                    "DKK"),
        (r"(?<![\d.,])(\d{2,4})(?:[.,]\d{2})?\s*NOK\b",                    "NOK"),
        (r"(?<![\d.,])(\d{2,4})(?:[.,]\d{2})?\s*PLN\b",                    "PLN"),
        (r"(?<![\d.,])(\d{2,4})(?:[.,]\d{2})?\s*SEK\b",                    "SEK"),
    ]
    for pat, curr in money_patterns:
        for m in re.finditer(pat, body):
            try:
                amt = int(m.group(1))
            except Exception:
                continue
            if not (30 <= amt <= 5000):
                continue
            # ── Only flag if this price is attributed to Velluto ──
            if not _is_velluto_price_context(body, m.start(), m.end()):
                continue
            # Comparison context: a clearly-higher price next to a comparison cue
            # ("rivals brands charging up to 300 EUR") is market/competitor context
            # even when no competitor brand is named in the sentence — not Velluto's
            # own price. Only applies well ABOVE the expected price so a near-miss
            # like 70 vs 69 (a real Velluto typo) is still caught.
            ctx = body[max(0, m.start() - 90): m.end() + 90].lower()
            if amt > expected * 1.4 and any(
                cue in ctx for cue in (
                    " than ", "up to", "as much as", "charg", "competitor",
                    "premium brand", "rival", "compared", "versus", " vs ",
                    "cost more", "more expensive", "elsewhere", "market")):
                continue
            # Free-shipping / shipping-threshold context: "free shipping on orders
            # over €89" is a shipping minimum, NOT the product price — never flag it.
            # (This was the recurring false positive that regenerated whole articles.)
            if any(cue in ctx for cue in (
                    "free shipping", "free delivery", "orders over", "spend over",
                    "shipping over", "shipping on orders", "versandkostenfrei",
                    "gratis versand", "kostenlose lieferung", "gratis verzend",
                    "gratis bezorg", "livraison gratuite", "envío gratis",
                    "envio gratis", "spedizione gratuita", "shipping", "versand",
                    "livraison", "verzend", "bezorg", "delivery")):
                continue
            # A real catalog price next to the product that actually costs it (the
            # Chromo at 119, the VellutoVisione lens at 39): not an error.
            if curr == "EUR" and _price_matches_named_product(body, m.start(), m.end(), amt):
                continue
            # Tolerate exact match + UVP strikethrough
            if curr == expected_curr and amt == expected:
                continue
            if cfg.get("uvp") and curr == expected_curr and amt == cfg["uvp"]:
                continue
            issues.append(
                f"[PRICE] Velluto-context price '{amt} {curr}' but config expects "
                f"'{expected} {expected_curr}' for {market_code}"
                # Without the surrounding text a price flag cannot be diagnosed from
                # the log ('89 EUR' and '50 EUR' recurred and nobody could see where).
                f" — Stelle: „…{_plain_context(body, m.start(), m.end())}…“"
            )
    return list(dict.fromkeys(issues))  # dedupe preserving order


# Phase 4.4: Velluto doesn't offer photochromic, polarized, or prescription lenses.
# Articles may discuss these features in competitor or informational context, but
# must NEVER attribute them to Velluto products. Sentence-based attribution
# (reusing _is_velluto_price_context) distinguishes the two cases.
# Third field: whether an honest DENIAL of the feature is allowed. The
# generation prompt's own rule 7 tells the model to "reframe honestly: explain
# the category, then show how Velluto's actual lenses solve the need" — which
# produces sentences like "Instead of photochromic tech, the StradaPro relies on
# two dedicated lenses". That sentence carries the feature token and Velluto with
# no competitor, so the attribution check read it as a claim, and the model was
# regenerated into the same wall three times a day from 2026-08-13 on: the prompt
# recommended exactly what the gate blocked. A negated feature is not a claim.
#
# over-glasses stays strict (negatable=False): BRAND_FACTS bans that phrasing
# entirely, even negated — "does not fit over your glasses" is still the
# forbidden framing.
#
# Fourth field `chromo_ok`: since the Velluto Chromo launched (2026-10), two of
# these features are REAL on one product. The Chromo IS photochromic and HAS a
# mirrored (REVO) finish; the StradaPro still is neither. So photochromic/mirror
# are allowed when the context is the Chromo, and still blocked when attributed
# to the StradaPro — the boundary that must not blur. Polarized, prescription and
# over-glasses remain false for EVERY Velluto product (chromo_ok=False).
FORBIDDEN_FEATURE_TOKENS = [
    ("photochrom", "claims photochromic lenses", True, True),
    ("polari",     "claims polarized lenses — no Velluto product has these", True, False),
    # 'polari' prefix matches both 'polarized' (US) and 'polarised' (UK)
    # Feature-specific tokens (not bare words) so "mirror finish" / "prescription
    # for" prose doesn't hit; sentence-aware attribution still lets competitor and
    # informational mentions through (see check_brand_facts / _is_velluto_price_context).
    (r"mirror(ed)?\s+(lens|lense|coating|finish|tint)",
                   "claims mirrored lenses", True, True),
    (r"prescription\s+(lens|lenses|insert|inserts|version|option|frame)",
                   "claims prescription lenses — no Velluto product has these", True, False),
    (r"over[\s-]glasses|fits?\s+over\s+(your\s+|normal\s+|prescription\s+)?(glasses|spectacles|prescription)",
                   "claims StradaPro fits over prescription glasses — it does not", False, False),
]

# Products that MUST NOT be described as photochromic / mirrored (they are not).
# The Chromo is the only one that may. "Starter/Performance Vision Kit" is how the
# StradaPro is sold, so those names count as StradaPro too.
# Clause delimiters inside one sentence. A sentence that compares the two products
# ("the StradaPro's anti-fog system and the Chromo's photochromic lens") must be
# judged clause by clause, otherwise any honest comparison trips the check.
_PRONOUNS = {"it", "its", "this", "that", "which", "they", "their", "these", "those",
             "he", "she", "his", "her", "our", "your", "we", "you"}
# NB: "instead" is deliberately NOT a delimiter: "instead of" is itself a negation, and
# splitting it left the negation word in a different clause than the feature it denies.
_CLAUSE_SPLIT = re.compile(
    r"[;:,()]|\s[\u2014\u2013-]\s|\b(?:and|while|whereas|but|unlike|versus|vs\.?)\b")
_STRADAPRO_TOKENS = ("stradapro", "strada pro", "starter vision kit",
                     "performance vision kit", "vellutopuro", "vellutovisione")
_CHROMO_TOKEN = "chromo"

# Negation and contrast markers, per shop language. "not only" is excluded — it
# introduces a POSITIVE claim ("not only photochromic, but also…").
_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|neither|nor|none|without|lacks?|instead of|rather than|"
    r"doesn'?t|does not|isn'?t|aren'?t|can'?t|cannot|won'?t|"
    r"nicht|kein\w*|ohne|statt|anstelle|verzichtet|"
    r"niet|geen|zonder|sans|pas|aucun\w*|senza|niente|sin|ningun\w*)\b", re.I)


def _sentence_has_denial(sentence: str) -> bool:
    if re.search(r"\bnot only\b", sentence, re.I):
        return False
    return bool(_NEGATION_RE.search(sentence))


def _claim_is_denied(sentence: str, offset: int) -> bool:
    """True when the feature word at `offset` is DENIED rather than claimed.

    The negation has to sit in the same clause as the feature. Judging the whole
    sentence let one "not"/"neither" anywhere free every claim in it: "Neither of our
    frames is cheap, but the StradaPro is photochromic" passed as an honest denial.

    One carve-out: a clause that names no product ("... does not offer photochromic
    and polarized lenses", where "polarized lenses" is the second clause) continues
    the negation of the clause before it.
    """
    clauses, last = [], 0
    for sp in _CLAUSE_SPLIT.finditer(sentence):
        clauses.append((last, sp.start()))
        last = sp.end()
    clauses.append((last, len(sentence)))
    idx = next((i for i, (a, b) in enumerate(clauses) if a <= offset <= b), len(clauses) - 1)
    text = sentence[clauses[idx][0]:clauses[idx][1]]
    if _sentence_has_denial(text):
        return True
    # A product named BEFORE the feature is its subject ("the StradaPro is
    # photochromic"): that clause must carry its own negation. A product named only
    # AFTER it is a trailing phrase ("... polarized lenses on the StradaPro") and the
    # clause still continues the negation before it.
    before = text[:max(0, offset - clauses[idx][0])]
    if any(t in before for t in _STRADAPRO_TOKENS) or _CHROMO_TOKEN in before:
        return False
    # The continuation only holds for a bare list item: the clause starts at (or
    # right before) the feature word. Anything longer ahead of it, or a pronoun
    # ("... is not heavy, but ITS photochromic lens adapts"), is a new subject making
    # its own claim and needs its own negation.
    lead = re.findall(r"[a-z']+", before)
    if len(lead) > 2 or any(w in _PRONOUNS for w in lead):
        return False
    for j in range(idx - 1, -1, -1):
        prev = sentence[clauses[j][0]:clauses[j][1]]
        if _sentence_has_denial(prev):
            return True
        if any(t in prev for t in _STRADAPRO_TOKENS) or _CHROMO_TOKEN in prev:
            return False
    return False


def check_image_alt_text(post: dict) -> list[str]:
    """Phase 4.9b: flag <img> tags with missing, empty, or placeholder alt text."""
    body = post.get("body_html", "")
    issues: list[str] = []
    for m in re.finditer(r'<img\b[^>]*>', body, re.IGNORECASE):
        tag = m.group(0)
        alt = re.search(r'\balt\s*=\s*"([^"]*)"', tag, re.IGNORECASE)
        val = (alt.group(1).strip() if alt else "")
        if not alt or not val or val in ("...", "[Product name]") or val.startswith("["):
            issues.append(f"[ALT] <img> missing/placeholder alt text: {tag[:80]}")
    # one issue line is enough to trigger a regen; cap noise
    return issues[:1]


def check_no_markdown_fence(post: dict) -> list[str]:
    """Phase 4.7: catch a leaked ```html / ``` markdown fence in the body."""
    body = post.get("body_html", "")
    if re.search(r'```', body):
        return ["[FENCE] body contains a markdown code fence (```), strip before publish"]
    return []


def check_brand_facts(post: dict) -> list[str]:
    """
    Flag VELLUTO-attributed claims about features Velluto doesn't offer.
    Competitor-attributed and market-context mentions are NOT flagged.

    Examples:
      "Velluto's polarized lenses..."                          → FLAGGED
      "Oakley uses polarized lenses; Velluto chose UV400"      → NOT flagged
      "Photochromic vs interchangeable: which for cycling?"    → NOT flagged
      "Velluto doesn't offer polarized; Oakley does."          → NOT flagged
         (sentence has both brands → competitor wins per the helper logic)
    """
    body = (post.get("body_html") or "").lower()
    has_chromo = _CHROMO_TOKEN in body          # is this a Chromo article at all?
    issues: list[str] = []
    for token, msg, negatable, chromo_ok in FORBIDDEN_FEATURE_TOKENS:
        # one flag per token type is enough — break after first hit
        for m in re.finditer(token, body):
            if not _is_velluto_price_context(body, m.start(), m.end()):
                continue
            s0, s1 = _sentence_bounds(body, m.start())
            sentence = body[s0:s1]
            # An honest denial is not a claim — see FORBIDDEN_FEATURE_TOKENS.
            if negatable and _claim_is_denied(sentence, m.start() - s0):
                continue
            flag_msg = msg
            if chromo_ok:
                # Photochromic / mirrored are real on the Chromo, false on the
                # StradaPro. Decide by the CLAUSE the feature word sits in:
                #   names the Chromo            -> legitimate
                #   names the StradaPro only    -> false claim, flag
                #   names neither               -> inherits the nearest earlier clause
                #                                  that names a product; if none, a
                #                                  Chromo article speaking generally is ok
                off = m.start() - s0
                clauses, last = [], 0
                for sp in _CLAUSE_SPLIT.finditer(sentence):
                    clauses.append((last, sp.start())); last = sp.end()
                clauses.append((last, len(sentence)))
                idx = next((i for i, (a, b) in enumerate(clauses) if a <= off <= b),
                           len(clauses) - 1)

                def _names(txt: str) -> tuple[bool, bool]:
                    return (any(t in txt for t in _STRADAPRO_TOKENS), _CHROMO_TOKEN in txt)

                st, ch = _names(sentence[clauses[idx][0]:clauses[idx][1]])
                if not (st or ch):
                    for j in range(idx - 1, -1, -1):
                        pst, pch = _names(sentence[clauses[j][0]:clauses[j][1]])
                        if pst or pch:
                            st, ch = pst and not pch, pch
                            break
                if ch and not st:
                    continue
                if not st and not ch and has_chromo:
                    continue
                if st and not ch:
                    flag_msg = (msg + " — attributed to the StradaPro, which is not; "
                                      "only the Chromo is")
                # else: a non-Chromo article attributing it to Velluto -> still a claim
            # Quote the sentence: "3 attempts failed" with no text to look at
            # kept publishing stalled for days. The quote flows into the retry
            # feedback (the model sees exactly what to remove), the failure log
            # and the daily mail.
            # Quote the text AROUND the offending word, not the start of the sentence:
            # the start often says nothing about why the match fired.
            lo_q, hi_q = max(s0, m.start() - 90), min(s1, m.end() + 90)
            quote = re.sub(r"<[^>]+>", " ", body[lo_q:hi_q])
            quote = re.sub(r"\s+", " ", quote).strip()
            issues.append(f"[FACT] {flag_msg} — Stelle: „…{quote}…“")
            break
    return issues


def check_paa_coverage(post: dict, brief: dict | None) -> list[str]:
    """If brief has must_answer_questions, ensure at least 50% appear as H2s in the body."""
    if not brief or not brief.get("must_answer_questions"):
        return []
    questions = brief["must_answer_questions"]
    body = post.get("body_html", "")
    h2s = [_strip_html(h).lower() for h in re.findall(r'<h2[^>]*>(.*?)</h2>', body, re.I | re.S)]
    covered = 0
    for q in questions:
        q_tokens = set(re.findall(r"\w+", q.lower())) - {"the", "a", "an", "for", "to", "is", "are"}
        for h in h2s:
            h_tokens = set(re.findall(r"\w+", h))
            if len(q_tokens & h_tokens) >= max(2, len(q_tokens) // 2):
                covered += 1
                break
    if covered < max(1, len(questions) // 2):
        return [f"[PAA] only {covered}/{len(questions)} mandatory PAA questions have an H2 match"]
    return []


def check_internal_links(post: dict) -> list[str]:
    body = post.get("body_html", "")
    links = re.findall(r'<a\s+[^>]*href=["\']([^"\']+)["\']', body, re.I)
    velluto_links = [l for l in links if "velluto-shop.com" in l.lower()]
    if len(velluto_links) < 1:
        return ["[INTERNAL_LINKS] no Velluto-domain internal links present"]
    return []


def check_meta_lengths(post: dict) -> list[str]:
    issues = []
    mt_len = len((post.get("title") or ""))
    md_len = len((post.get("meta_description") or ""))
    if mt_len > 65:
        issues.append(f"[META] title length {mt_len} > 65")
    if md_len > 160:
        issues.append(f"[META] meta_description length {md_len} > 160")
    return issues


# ── Legal compliance (EU/German advertising law) ─────────────────────────────
# Backstop for the prompt's LEGAL COMPLIANCE rules. Not legal advice — a pattern
# guard against the highest-risk phrasings under §§ 5, 5a, 6 UWG + EU Omnibus.

_FAKE_TEST_RE = re.compile(
    r"\b(we|our|i|us)\s+(tested|test|reviewed|measured|rode|road-?tested|field-?tested|trial(?:l)?ed|clocked)\b"
    r"|\bin\s+(our|my)\s+(test|testing|review|lab|hands-on|experience)\b"
    # NOTE: bare "getestet" used to sit in this list, which made the German rule
    # STRICTER than the English one — "nach EN ISO 12312-1 getestet" is a standards
    # statement the English side explicitly allows, yet it was flagged. The German
    # claim forms now live in _FAKE_TEST_I18N, where they require first-person or
    # the "getestet und verglichen" compound, matching the English calibration.
    r"|\b(hands-on|field test|road test|our lab|editorial test|independently tested|"
    r"independent (test|review|lab)|the evidence supports|test winner|testsieger)\b"
    r"|\bafter\s+\d+\s*(hours|hrs|km|kilomet\w*|miles|rides|weeks|months)\s+(of\s+)?(testing|riding|use|wear)\b"
    # Fabricated-test TITLE/headline claims (also in JSON-LD schema): "Tested & Ranked",
    # "Ranked and Tested", "Tested, Compared", "how we tested" — bare, no "we" needed.
    r"|\btested\s*(?:,|&|and)\s*(?:and\s+)?(?:ranked|compared|rated|reviewed)\b"
    r"|\branked\s*(?:,|&|and)\s*(?:and\s+)?tested\b"
    r"|\bhow we tested\b"
    # Bare count + "tested" ("5 Tested", "7 Models Tested") — a CTR-bait title pattern
    # that implies a test nobody ran. Lookbehind excludes standard codes like
    # "EN ISO 12312-1 tested" (digit preceded by '-' or '.').
    r"|(?<![\w.-])\d+\s+(?:models?\s+|pairs?\s+)?tested\b"
    # "tested by cyclists/riders/us/experts/our team" — attributes a test to people
    # who never ran one. Standards bodies stay allowed ("tested to EN ISO 12312-1").
    r"|\btested\s+by\s+(?:cyclists?|riders?|us|our|real|experts?|pros?)\b",
    re.I)

# ── Multilingual patterns ─────────────────────────────────────────────────────
# The shop publishes in 11 languages; every regex above reads English (plus the two
# German tokens "getestet"/"testsieger"). The 10 adapted locales were therefore
# effectively ungated — and DACH, where the gate is blindest, is exactly where UWG
# enforcement and Abmahnung risk are highest.
#
# Calibration matters more than coverage here. A bare past participle ("getest",
# "testet", "testado") is an ordinary word in these languages and matching it would
# flag legitimate prose — the over-blocking that already took 18 articles offline
# once. So these mirror the English logic: they match the CLAIM of having tested
# (first person, or the "tested & ranked" compound), never the word alone.
_FAKE_TEST_I18N = re.compile(
    # first person: "wij hebben getest", "nous avons testé", "wir haben getestet"
    r"\b(?:wij|we|ons|onze)\s+(?:hebben\s+)?(?:zelf\s+)?getest\b"
    r"|\bdoor\s+ons\s+getest\b"
    r"|\b(?:nous\s+avons|on\s+a)\s+test[ée]s?\b|\btest[ée]s?\s+par\s+nos\s+soins\b"
    r"|\b(?:abbiamo|ho)\s+testato\b|\btestato\s+da\s+noi\b"
    r"|\b(?:hemos|he)\s+probado\b|\bprobado\s+por\s+nosotros\b"
    r"|\bvi\s+har\s+testat\b|\btestad[e]?\s+av\s+oss\b"
    r"|\bvi\s+har\s+testet\b|\btestet\s+a[fv]\s+os[s]?\b"
    r"|\bprzetestowali[śs]my\b|\btestowane\s+przez\s+nas\b"
    r"|\b(?:test[áa]mos|testamos)\b|\btestado\s+por\s+n[óo]s\b"
    r"|\bwir\s+haben\s+.{0,20}getestet\b|\bin\s+unserem\s+test\b"
    # "von Radfahrern/uns/Experten getestet" and "12 Brillen getestet" — the German
    # equivalents of the English "tested by cyclists" / "N tested" patterns. The
    # lookbehind keeps standards references legal ("nach EN ISO 12312-1 getestet"),
    # mirroring the English rule.
    r"|\bvon\s+(?:radfahrern|rennradfahrern|uns|expert\w+|profis)\s+getestet\b"
    r"|(?<![\w.-])\d+\s+(?:modelle?\s+|brillen\s+)?getestet\b"
    # "getestet und verglichen" / "testet og rangeret" — the headline compound
    r"|\bgetest(?:et)?\s+(?:en|und|og|och)\s+(?:vergeleken|verglichen|rangeret|rankad)\b"
    r"|\btestsieger\b|\btestvinnare\b|\btestvinder\b",
    re.I)

# Subjective superiority over a NAMED rival, per language. Competitor-gated by the
# caller exactly like _SUPERIORITY_RE — "besser als normale Gläser" compares product
# categories and is perfectly legal; only a named rival triggers § 6 UWG.
_SUPERIORITY_I18N = re.compile(
    r"\bbesser(?:er|es|e)?\s+(?:\w+\s+)?als\b|\büberlegen\b|\bschl[äa]gt\b"
    r"|\bbeter(?:e)?\s+(?:\w+\s+)?dan\b|\bsuperieur\b|\bverslaat\b"
    r"|\bmeilleur(?:e|s)?\s+que\b|\bsup[ée]rieur(?:e|s)?\s+[àa]\b|\bsurpasse\b"
    r"|\bmiglior(?:e|i)\s+d(?:i|el)\b|\bsuperiore\s+a\b|\bbatte\b"
    r"|\bmejor(?:es)?\s+que\b|\bsuperior\s+a\b|\bsupera\s+a\b"
    r"|\bb[äa]ttre\s+[äa]n\b|\bbedre\s+en[nd]\b|\böverl[äa]gsen\b"
    r"|\blepsz(?:y|a|e)\s+ni[żz]\b"
    r"|\bmelhor(?:es)?\s+(?:do\s+)?que\b",
    re.I)

# "(stated)/(claimed)" doubt-casting asymmetry is always risky.
_ASYMMETRY_RE = re.compile(
    r"\(\s*(stated|claimed|self-?reported|allegedly|supposedly|unverified)\s*\)", re.I)
# Disparaging words only matter under § 6 UWG when tied to an IDENTIFIABLE competitor —
# neutral usage ("merely 25 g", "coatings can degrade over time") is NOT a violation.
_DISPARAGE_WORD_RE = re.compile(
    r"\b(degrad\w+|inferior|flimsy|subpar|cheaply made|poorly made|"
    r"only claims?|merely claims?|just claims?)\b", re.I)
_COMPETITOR_TOKENS = {
    "oakley", "sungod", "sun god", "rudy project", "rudy", "poc", "uvex", "alba optics",
    "alba", "scicon", "tifosi", "100%", "koo", "bliz", "julbo", "alpina", "decathlon",
    "rapha", "sigma", "endurasport", "evil eye", "evileye", "roka", "goodr", "smith",
    "sweet protection", "spiuk", "eassun", "salice", "briko", "van rysel",
    "kapvoe", "bolle", "bollé", "magicshine", "sungods", "alibaba",
    # Brands the bot wrote comparison articles about before they were listed here.
    # "girly-vs-velluto-…-better-value" shipped a § 6 claim that nothing flagged,
    # because the gate did not know the name — the article did.
    "girly", "bing",
}


def _competitor_tokens_from_config() -> set[str]:
    """Merge in config/competitors.yml — the registry the rest of the bot uses.

    A hardcoded list drifts: the article generator picks a rival, writes "better
    value than X", and the gate waves it through because X was never added here.
    Reading the same registry that drives competitor research keeps the two in
    step. The literal set above stays as the floor, so a broken or missing YAML
    can only ever widen coverage, never silently remove it.
    """
    try:
        import config_loader
        raw = config_loader._load("competitors") or {}
    except Exception:
        return set()
    out: set[str] = set()
    for group in raw.values():
        if not isinstance(group, list):
            continue
        for entry in group:
            name = (entry or {}).get("name") if isinstance(entry, dict) else entry
            if isinstance(name, str) and len(name.strip()) >= 3:
                out.add(name.strip().lower())
    return out


_COMPETITOR_TOKENS |= _competitor_tokens_from_config()


def _near_competitor(text_lower: str, start: int, end: int, window: int = 130) -> bool:
    ctx = text_lower[max(0, start - window): end + window]
    return any(tok in ctx for tok in _COMPETITOR_TOKENS)

_ORIGIN_RE = re.compile(
    r"velluto[^.?!]{0,40}\b(dutch|nederland\w*|netherland\w*|niederl\w+|hollan\w+)\b"
    r"|\b(dutch|nederland\w*|netherland\w*|niederl\w+|hollan\w+)\b[^.?!]{0,40}velluto",
    re.I)

# Unverifiable superlative/comparative claim ("lighter than anything Oakley makes",
# "better than any Oakley", "cleaner than every rival"). Under § 6 UWG a comparison
# with a competitor must be OBJECTIVE and VERIFIABLE; an open-ended superlative
# ("…than anything/any/every X makes") is neither. Only flagged NEAR a named rival —
# a bounded, factual comparison ("lighter than the 32 g category average") is fine
# because it doesn't match the "than anything/any/every" opener.
_COMPARATIVE_SUPERLATIVE_RE = re.compile(
    r"\b(?:light|cheap|clean|tough|strong|fast|clear|slim|sleek|comfortab|durabl|"
    r"better|superior|nicer|finer|smart)\w*\s+than\s+"
    r"(?:anything|any|everything|every|all|most)\b", re.I)

# Price/value disparagement of a competitor: insinuating a rival overcharges or that
# its price is just marketing markup ("subsidise a marketing department", "paying for
# the logo/name", "brand tax", "overpriced", "rip-off", "what Oakley charges"). This is
# Herabsetzung/Verunglimpfung under § 6 Abs. 2 Nr. 5 UWG (and § 4 UWG). Only actionable
# next to an identifiable competitor, so — like _DISPARAGE_WORD_RE — it's competitor-gated.
_PRICE_DISPARAGE_RE = re.compile(
    r"\bsubsidis(?:e|es|ed|ing)\s+(?:a\s+|the\s+|their\s+|its\s+)?"
    r"(?:marketing|brand|advertis\w+|sponsor\w+|ambassador|pro\s+team)"
    r"|\bsubsidiz(?:e|es|ed|ing)\s+(?:a\s+|the\s+|their\s+|its\s+)?"
    r"(?:marketing|brand|advertis\w+|sponsor\w+|ambassador|pro\s+team)"
    r"|\bpaying\s+(?:for\s+)?(?:the\s+)?"
    r"(?:name|logo|marketing\s+(?:department|budget|machine)|hype|sponsorship|prestige)\b"
    r"|\b(?:marketing|brand|logo|name|prestige)\s+(?:tax|markup|mark-up|premium|surcharge)\b"
    r"|\bover-?(?:priced|charg\w+)\b"
    r"|\brip[\s-]?off\b"
    r"|\bprice\s+gouging\b"
    r"|\bwhat\s+\w+\s+charges\b", re.I)

# Subjective SUPERIORITY claims against a rival — "better value than Evileye", "superior
# to Oakley", "beats POC". Unlike an objective, verifiable spec comparison (weight, UV),
# "value"/"better"/"superior" are holistic judgements that can't be objectively verified,
# so they fail § 6 UWG (and § 5 if unsubstantiated). This catches the title pattern the
# superlative regex missed ("better VALUE than X" has a word between 'better' and 'than').
# Deliberately does NOT flag measurable comparatives ("lighter than X", "cheaper than X") —
# those can be legitimate if the numbers are verifiable. Competitor-gated like the others.
_SUPERIORITY_RE = re.compile(
    r"\bbetter\s+value\b"
    r"|\bbest\s+value\s+(?:than|over|vs\.?|versus)\b"
    r"|\bsuperior\s+(?:to|than)\b"
    r"|\bbetter\s+(?:quality|performance|protection|coverage|clarity|fit)\s+than\b"
    r"|\b(?:beats|out[\s-]?performs|outclasses|out-?does)\b"
    # A counted "better" list — "Oakley Alternatives: 7 Better Cycling Sunglasses".
    # No "than" and no value-word, so every pattern above missed it, yet next to a
    # named rival it is exactly the holistic verdict § 6 UWG rules out. Found live in
    # a ctr_optimizer-generated title_tag, which passes check_compliance before
    # writing — the gate let it through.
    r"|\b\d+\s+better\b"
    # Bare "better than <rival>". _COMPARATIVE_SUPERLATIVE_RE only covers the
    # open-ended form ("better than any/every/anything"); the specific one slipped
    # past. Excluded: idioms that compare to a past state or to Velluto's own
    # earlier product, which name no rival even when one is mentioned nearby.
    # Also excluded: "better than <Velluto/StradaPro>" — a statement AGAINST our own
    # product is the balanced framing § 6 UWG asks for ("where a rival does something
    # better than the StradaPro, that is stated"). Flagging it would push the bot away
    # from honest comparison, which is the opposite of the intent.
    r"|\bbetter\s+than\s+(?!ever\b|before\b|expected\b|nothing\b|the\s+previous\b"
    r"|our\s|my\s|its\s|their\s+(?:own|previous|old)\b"
    r"|(?:the\s+|a\s+)?(?:velluto|stradapro)\b)", re.I)


def check_compliance(post: dict) -> list[str]:
    """EU/German advertising-law guardrails (backstop to the generation prompt):
    no fabricated tests/reviews (§ 5/5a UWG + EU Omnibus fake-review ban), no
    disparaging/asymmetric competitor phrasing incl. unverifiable superlatives and
    price/value disparagement (§ 6 Abs. 2 Nr. 5 UWG), and correct brand origin (no
    Herkunftstäuschung, § 5 UWG). Not legal advice."""
    blob = (f"{post.get('title', '')} {post.get('meta_description', '')} "
            f"{post.get('body_html', '')}")
    issues: list[str] = []
    if _FAKE_TEST_RE.search(blob) or _FAKE_TEST_I18N.search(blob):
        issues.append("[LEGAL] implies a test/review/first-hand experience that wasn't "
                      "performed — no fabricated testing (§ 5/5a UWG, EU fake-review ban); "
                      "reframe as an honest, spec-based buyer's guide")
    low = blob.lower()
    disparage = bool(_ASYMMETRY_RE.search(blob))       # '(stated)' asymmetry always risky
    if not disparage:
        for m in _DISPARAGE_WORD_RE.finditer(blob):    # disparaging word only near a rival
            if _near_competitor(low, m.start(), m.end()):
                disparage = True
                break
    if disparage:
        issues.append("[LEGAL] disparaging or doubt-casting competitor phrasing "
                      "('(stated)', or a negative term next to a named competitor) — "
                      "§ 6 Abs. 2 Nr. 5 UWG; use neutral, verifiable, current facts only")
    # Unverifiable superlative comparison against a named rival (§ 6 UWG: comparisons
    # must be objective + verifiable). "lighter than anything Oakley makes" is neither.
    for m in _COMPARATIVE_SUPERLATIVE_RE.finditer(blob):
        if _near_competitor(low, m.start(), m.end(), window=160):
            issues.append("[LEGAL] unverifiable superlative/comparative claim next to a named "
                          "competitor ('…than anything/any/every X') — § 6 UWG needs objective, "
                          "verifiable comparisons; state Velluto's own measured spec instead")
            break
    # Price/value disparagement of a named rival ("subsidise a marketing department",
    # "what X charges", "overpriced", "rip-off") — Herabsetzung, § 6 Abs. 2 Nr. 5 / § 4 UWG.
    for m in _PRICE_DISPARAGE_RE.finditer(blob):
        if _near_competitor(low, m.start(), m.end(), window=200):
            issues.append("[LEGAL] price/value disparagement of a named competitor "
                          "('subsidise a marketing department', 'what X charges', 'overpriced', "
                          "'rip-off') — § 6 Abs. 2 Nr. 5 UWG; never insinuate a rival overcharges, "
                          "compare only on neutral verifiable facts")
            break
    # Subjective superiority claim vs a named rival ("better value than X", "superior to X",
    # "beats X") — § 6 UWG needs OBJECTIVE, verifiable comparisons; 'value'/'better'/'superior'
    # are not. Catches the title pattern (e.g. "Better Value Than Evileye").
    # Same rule in the other 10 shop languages, but the proximity test has to be
    # TIGHTER. The English patterns name the claim ("better value", "superior to"),
    # whereas the translations of "better than" are bare comparatives that also carry
    # ordinary prose: "een dure bril beter dan een goedkope", "een getal klopt beter
    # dan een vaag statement". Measured on 154 live localized pages, the ±160-char
    # window flagged 8, all of them category comparisons — on a long page some brand
    # is nearly always within 160 chars. In a real § 6 comparison the rival is the
    # OBJECT of the claim, so it follows within a few words: "besser als die Oakley
    # Sutro". Looking forward, narrowly, is what separates the two.
    superiority = any(_near_competitor(low, m.start(), m.end(), window=160)
                      for m in _SUPERIORITY_RE.finditer(blob))
    if not superiority:
        for m in _SUPERIORITY_I18N.finditer(blob):
            # Cut at the sentence boundary: the rival has to be the OBJECT of the
            # comparison, so it sits in the same clause. "beter dan een vaag
            # statement. Oakley gebruikt UV400" is two sentences and no claim about
            # Oakley at all — a plain distance window cannot tell those apart.
            tail = re.split(r"[.!?;:]", low[m.end(): m.end() + 60], 1)[0]
            if any(tok in tail for tok in _COMPETITOR_TOKENS):
                superiority = True
                break
    if superiority:
        issues.append("[LEGAL] subjective superiority claim over a named competitor "
                      "('better value than X', 'superior to X', 'beats X') — § 6 UWG requires "
                      "objective, verifiable comparisons; reframe as a neutral comparison or an "
                      "'alternative to X', or compare only Velluto's own measurable specs")
    if _ORIGIN_RE.search(blob):
        issues.append("[LEGAL] Velluto mis-described by nationality — Velluto is a GERMAN "
                      "brand (Italian design); no false origin (§ 5 UWG)")
    return issues


# ── Top-level gate ────────────────────────────────────────────────────────

def gate(post: dict, brief: dict | None, market_code: str = "US",
         commercial: dict | None = None, related_articles: list | None = None) -> dict:
    """
    Run all checks. Mutates post.body_html in place for auto-fixes.
    Returns:
      {
        passed: bool,
        auto_fixes: ["stripped 2 competitor links", "injected homepage link"],
        hard_issues: [...],
        soft_issues: [],
      }
    """
    primary_keyword = (brief or {}).get("primary_keyword") or post.get("keyword") or ""

    auto_fixes: list[str] = []
    body = post.get("body_html", "")
    # Auto-fix 1: strip competitor links
    fixed_body, stripped = strip_competitor_links(body)
    if stripped:
        auto_fixes.append(f"stripped {len(stripped)} competitor link(s): {sorted(set(stripped))}")
    # Auto-fix 1b: Chromo links point at the Chromo page
    fixed_body, chromo_n = normalize_chromo_links(fixed_body)
    if chromo_n:
        auto_fixes.append(f"pointed {chromo_n} Chromo link(s) at {CHROMO_PAGE_URL}")
    # Auto-fix 2: inject homepage link
    fixed_body, injected = ensure_homepage_link(fixed_body)
    if injected:
        auto_fixes.append("injected mandatory homepage link")
    # Auto-fix 2b: ensure a contextual money-page (StradaPro collection) link.
    # Not for winter apparel articles (balaclava, gloves, socks, …): their money
    # page is the product itself, and a glasses link there is off-topic.
    _topic = f"{primary_keyword} {post.get('title', '')}"
    from briefs.topic import is_apparel_topic as _is_apparel
    if _is_apparel(_topic):
        money_linked = False
    else:
        fixed_body, money_linked = ensure_money_page_link(fixed_body)
    if money_linked:
        auto_fixes.append("injected StradaPro collection (money-page) link")
    # Auto-fix 2c: deepen internal linking with contextual related-article links
    post["body_html"] = fixed_body  # ensure_related_links reads post.title/keyword/tags
    fixed_body, rel_n = ensure_related_links(fixed_body, post, related_articles)
    if rel_n:
        auto_fixes.append(f"injected {rel_n} related-article internal link(s)")
    # Auto-fix 2d: in "alternatives to X" posts, keep only one X row in the table
    _alt_brand = alternatives_target_brand(post.get("title", ""))
    if _alt_brand:
        fixed_body, dropped = limit_brand_table_rows(fixed_body, _alt_brand)
        if dropped:
            auto_fixes.append(f"removed {dropped} redundant {_alt_brand} row(s) from comparison table")
    # Auto-fix 2e: make qualified Yes/No table cells symmetric across all columns
    fixed_body, cells_n = normalize_comparison_cells(fixed_body)
    if cells_n:
        auto_fixes.append(f"removed qualifier from {cells_n} Yes/No comparison-table cell(s)")
    # Auto-fix 3: strip em-dashes (Phase 4.11 — the AI-writing tell)
    fixed_body, dashed = strip_em_dashes(fixed_body)
    if dashed:
        auto_fixes.append("replaced em-dashes with commas")
    post["body_html"] = fixed_body

    # Auto-fix: trim an over-long meta description instead of hard-failing the whole
    # article (and burning a full regeneration) over a couple of characters.
    md = post.get("meta_description") or ""
    if len(md) > 160:
        post["meta_description"] = md[:157].rstrip(" ,;:.—-") + "…"
        auto_fixes.append(f"trimmed meta_description {len(md)}→{len(post['meta_description'])}")

    # Hard checks
    hard: list[str] = []
    hard += check_keyword_in_title_h1(post, primary_keyword) if primary_keyword else []
    hard += check_word_count(post)
    hard += check_internal_links(post)
    hard += check_meta_lengths(post)
    hard += check_paa_coverage(post, brief)
    hard += check_commercial_config(post, market_code, commercial)
    hard += check_brand_facts(post)        # Phase 4.4 sentence-aware FACT check
    hard += check_compliance(post)         # EU/DE advertising-law guardrails (UWG)
    hard += check_no_markdown_fence(post)  # Phase 4.7 leaked ```html fence
    hard += check_image_alt_text(post)     # Phase 4.9b blank/placeholder img alt

    passed = not hard

    result = {
        "passed":      passed,
        "auto_fixes":  auto_fixes,
        "hard_issues": hard,
        "primary_keyword": primary_keyword,
        "market":      market_code,
        "checked_at":  _dt.datetime.utcnow().isoformat() + "Z",
    }
    if not passed:
        _log_failure(post, brief, result)
    return result


def _log_failure(post: dict, brief: dict | None, result: dict) -> None:
    """Append a failure record to output/quality_gate_failures.json."""
    log: list = []
    if os.path.exists(FAILURES_LOG):
        try:
            log = json.load(open(FAILURES_LOG))
            if not isinstance(log, list):
                log = []
        except Exception:
            log = []
    log.append({
        **result,
        "title":          post.get("title"),
        "primary_keyword": result["primary_keyword"],
        "brief_topic":    (brief or {}).get("topic"),
    })
    log = log[-200:]  # keep last 200
    os.makedirs(os.path.dirname(FAILURES_LOG), exist_ok=True)
    with open(FAILURES_LOG, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    # Standalone test
    sample = {
        "title": "Best Cycling Sunglasses for Road Cycling 2026",
        "body_html": (
            "<h1>Best Cycling Sunglasses for Road Cycling</h1>"
            "<p>Lorem ipsum about cycling glasses and UV400 protection. "
            "Premium <a href='https://oakley.com/sutro'>Oakley Sutro</a> is great, "
            "but Velluto offers better value. " + ("Lorem ipsum. " * 200) + "</p>"
            "<h2>What are the best cycling sunglasses?</h2>"
            "<p>Look for UV400 and anti-fog. " + ("Filler. " * 50) + "</p>"
        ),
        "meta_description": "Find the best cycling sunglasses with UV400, anti-fog and Italian design.",
        "keyword": "best cycling sunglasses",
    }
    brief = {
        "primary_keyword": "best cycling sunglasses",
        "must_answer_questions": ["What are the best cycling sunglasses?",
                                   "Are expensive cycling sunglasses worth it?"],
        "topic": "best cycling sunglasses",
    }
    r = gate(sample, brief, market_code="US", commercial=None)
    print(json.dumps(r, indent=2))
    print("--- POST-GATE HTML (snippet) ---")
    print(sample["body_html"][:500])
