#!/usr/bin/env python3
"""
Velluto SEO Bot — Daily blog automation
Quality-first: validates images, links, and language consistency before publishing.
"""

import os, json, datetime, random, re, requests, time, traceback
from anthropic import Anthropic
from dotenv import load_dotenv

# Phase 1: dynamic commercial config (prices, UVP, offers per market).
# See ~/velluto-seo-bot/commercial_config.py — pulls live data from Shopify and
# overrides per market (NL is currently testing 69 EUR).
from commercial_config import load_commercial_config, for_market, safe_price_str  # noqa: E402


def retry(max_attempts=3, delay=8, label=""):
    """Exponential-backoff retry decorator for flaky API calls."""
    def decorator(fn):
        def wrapper(*args, **kwargs):
            name = label or fn.__name__
            for attempt in range(1, max_attempts + 1):
                try:
                    return fn(*args, **kwargs)
                except Exception as e:
                    if attempt == max_attempts:
                        raise
                    wait = delay * (2 ** (attempt - 1))
                    print(f"   ⚠️  {name} failed (attempt {attempt}/{max_attempts}): {e} — retrying in {wait}s")
                    time.sleep(wait)
        return wrapper
    return decorator

load_dotenv(dotenv_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=True)

SHOPIFY_TOKEN = os.getenv("SHOPIFY_TOKEN")
if not SHOPIFY_TOKEN:
    # Shopify issues ~24h tokens from client credentials; there is no static one.
    # run.sh mints one and exports it, so anything it starts inherits a valid
    # token — but fifteen scripts import this module for SHOPIFY_HEADERS and are
    # meant to be run BY HAND (content_retrofit, fix_slugs, backfill_*, …). Those
    # inherited nothing, sent the header as None, and died on an unexplained 401.
    # Minting here fixes all of them at once instead of fifteen times over.
    from mint_shopify_token import mint
    SHOPIFY_TOKEN = mint()
    if SHOPIFY_TOKEN:
        os.environ["SHOPIFY_TOKEN"] = SHOPIFY_TOKEN   # subprocesses inherit it too
        print(f"   ✓ Shopify-Token geprägt ({SHOPIFY_TOKEN[:6]}…)")
    else:
        print("   ⚠️  Kein Shopify-Token — SHOPIFY_CLIENT_ID / SHOPIFY_CLIENT_SECRET "
              "in der .env prüfen")
SHOPIFY_STORE = os.getenv("SHOPIFY_STORE", "velluto-brand.myshopify.com")
BLOG_ID       = os.getenv("BLOG_ID", "127785959765")
API_KEY       = os.getenv("ANTHROPIC_API_KEY")

client = Anthropic(api_key=API_KEY)
USAGE_LOG      = os.path.join(os.path.dirname(os.path.abspath(__file__)), "token_usage.json")
TOPIC_LOG      = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topics_used.json")
IMAGES_LOG     = os.path.join(os.path.dirname(os.path.abspath(__file__)), "images_used.json")
DYNAMIC_LOG    = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topics_dynamic.json")
INSIGHTS_LOG   = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seo_insights.json")
PUBLISHED_LOG  = os.path.join(os.path.dirname(os.path.abspath(__file__)), "published_today.json")
QUALITY_LOG    = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quality_level.json")
NL_KW_LOG      = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nl_keywords_used.json")
ARTICLE_NUM_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "article_num.json")

# All shop locales that receive T&A market adaptations.
# EN is the Shopify primary locale — the primary article is published in English directly.
# DE and all other markets get locale-specific adaptations via Shopify Translate & Adapt.
SHOP_LOCALES = ["de", "nl", "fr", "es", "it", "da", "nb", "pl", "pt-PT", "sv"]


def _translate_locales() -> list[str]:
    """Locales a NEW article is translated into (config content.translate_locales).
    SHOP_LOCALES stays the full list, because existing translations in all of them still need
    maintenance (AI label, offer expiry, link fixes); only generation is narrowed.
    Operator decision 2026-11-29: Velluto delivers to DE/AT/CH/NL only, so German and the
    English original are enough."""
    try:
        import yaml
        rules = yaml.safe_load(open(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "config", "publishing_rules.yml"),
            encoding="utf-8")) or {}
        loc = (rules.get("content") or {}).get("translate_locales")
        if isinstance(loc, list) and loc:
            return [l for l in loc if l in SHOP_LOCALES]
    except Exception:
        pass
    return list(SHOP_LOCALES)


TRANSLATE_LOCALES = _translate_locales()

# Human-readable language name per locale (for Haiku prompts)
LOCALE_LANG_NAMES = {
    "de":    "German",
    "nl":    "Dutch",
    "en":    "English",
    "fr":    "French",
    "es":    "Spanish",
    "it":    "Italian",
    "da":    "Danish",
    "nb":    "Norwegian",
    "pl":    "Polish",
    "pt-PT": "Portuguese",
    "sv":    "Swedish",
}

# Local cycling context hints per locale (improves adaptation quality)
# Includes verified local competitor brands for "alternative to X" content angles
LOCALE_CYCLING_CONTEXT = {
    "de":    "German cycling culture, Rennradszene, Alpenpass-Touren, Radklassiker, ISPO-Neuheiten; "
             "local competitors: Uvex (DE market leader, sportstyle.de), Alpina (mid-range DE brand); "
             "retailers: Bike24 (Leipzig), Rose Bikes, Fahrrad.de; media: Rennrad-News.de, Tour-Magazin.de",
    "nl":    "Dutch cycling culture, polderroutes, wielrennen; local brands: AGU, Shimano NL; "
             "retailers: Cyclingworld, Fietsportaal",
    "en":    "UK/international cycling context, sportives, British cycling; "
             "local brands: Oakley, Endura; retailers: Wiggle, Chain Reaction",
    "fr":    "French cycling culture, vélo de route, Tour de France, cols alpins; "
             "local competitors: Julbo (premium FR brand), Ekoï (direct-to-consumer FR), "
             "Van Rysel/Decathlon (budget dominance); retailer: Alltricks.fr",
    "es":    "Spanish cycling culture, ciclismo en carretera, Vuelta, Sierra Nevada, Pyreneos; "
             "local competitors: Spiuk (ES market leader, calidad-precio), "
             "Eassun (photochromic specialist); retailer: Lordgun, Decathlon.es",
    "it":    "Italian cycling culture, ciclismo su strada, Giro d'Italia, Dolomiti, Lago di Garda, "
             "Strade Bianche; local competitors: Rudy Project (Italian premium, da vista specialist), "
             "Salice (photochromic mid-market), Briko; retailer: Gambacicli.com",
    "da":    "Danish cycling culture, landevejscykling, Bornholm, danske cykelruter; "
             "local competitors: KOO (growing), Oakley stockists (Heino Cykler); "
             "retailers: Cykelexperten.dk, Cykelgear.dk; opticians: Synoptik, Profil Optik",
    "nb":    "Norwegian cycling culture, landeveissykling, fjordroutes, Birkebeinerrittet; "
             "local competitors: Sweet Protection (strong NO brand, Falline model), "
             "POC (Swedish, massive in Scandinavia); retailers: Bikable.no; media: Landevei.no",
    "pl":    "Polish cycling culture, kolarstwo szosowe, Bieszczady, Tatry, Wisła; "
             "local competitors: GOG Eyewear / Goggle (Polish brand from Poznań, Prostaf — "
             "market leader in domestic sporting eyewear); retailers: CentrumRowerowe.pl, Bikeworld.pl",
    "pt-PT": "Portuguese cycling culture, ciclismo de estrada, Algarve, Serra da Estrela, "
             "Volta a Portugal; local competitors: Spiuk (via spiuk-portugal.com), "
             "Bertoni (Italian brand with PT e-commerce); opticians: MaisOptica.pt, MultiOpticas",
    "sv":    "Swedish cycling culture, landsvägscykling, Vätternrundan, Göta Kanal, fjällvägar; "
             "local competitors: Bliz Active Eyewear (Swedish, affordable market leader, 2.5M/year), "
             "POC (Swedish premium, Clarity/Zeiss lenses); retailers: Cykelkraft.se; media: Happyride.se",
}


def load_seo_insights(topic: str = "") -> str:
    """Load SEO optimizer output as a prompt injection. Adds comparison guidelines if topic is a vs-post."""
    if not os.path.exists(INSIGHTS_LOG):
        return ""
    try:
        ins = json.load(open(INSIGHTS_LOG))
        parts = []
        if ins.get("next_post_guidelines"):
            parts.append("WRITING GUIDELINES FROM SEO ANALYSIS:\n" +
                         "\n".join(f"• {g}" for g in ins["next_post_guidelines"]))
        if ins.get("keyword_opportunities"):
            parts.append("KEYWORD OPPORTUNITIES TO COVER:\n" +
                         "\n".join(f"• {k}" for k in ins["keyword_opportunities"]))
        if ins.get("seo_quick_wins"):
            parts.append("SEO QUICK WINS TO APPLY:\n" +
                         "\n".join(f"• {w}" for w in ins["seo_quick_wins"]))
        if ins.get("meta_title_fixes"):
            parts.append("META TITLE IMPROVEMENTS (real Google CTR data — apply these patterns):\n" +
                         "\n".join(f"• {f}" for f in ins["meta_title_fixes"]))
        if ins.get("content_quick_wins"):
            parts.append("CONTENT DEPTH TARGETS (real Google impression data — topics needing richer posts):\n" +
                         "\n".join(f"• {w}" for w in ins["content_quick_wins"]))
        if ins.get("geo_angles"):
            parts.append("GEO/AI VISIBILITY ANGLES:\n" +
                         "\n".join(f"• {a}" for a in ins["geo_angles"]))
        # Inject comparison-specific guidance if this is a vs-post
        if "vs" in topic.lower() and ins.get("comparison_post_angles"):
            competitor = topic.split("vs")[0].strip().split()[-1]  # e.g. "Oakley"
            angle = next((a for a in ins["comparison_post_angles"]
                          if competitor.lower() in a.lower()), None)
            if angle:
                parts.append(
                    f"COMPARISON POST STRATEGY (from competitor analysis):\n• {angle}\n"
                    "• Frame as 'why cyclists switch to Velluto' — not an attack on the competitor\n"
                    "• Lead with Velluto's concrete specs: 25g, UV400, 30-day trial, interchangeable lenses\n"
                    "• Target search intent: people comparing before buying\n"
                    "• Include a side-by-side section highlighting key differentiators\n"
                    "• CTA: '30-day risk-free trial — try it on your next ride'"
                )
        return "\n\n".join(parts)
    except Exception:
        return ""

SHOPIFY_HEADERS   = {"X-Shopify-Access-Token": SHOPIFY_TOKEN, "Content-Type": "application/json"}


def notify(msg: str):
    """Send a notification email (all bot communication is email-only).
    Silently skips if EMAIL_FROM/EMAIL_APP_PASS are missing."""
    try:
        import mailer
        mailer.send_email("🚴 Velluto SEO-Bot", msg)
    except Exception:
        pass


# ── Verified brand facts (updated from Shopify product data) ─────────────────
# NEVER write anything that contradicts these facts.
BRAND_FACTS = """
VELLUTO — VERIFIED PRODUCT FACTS (do not deviate from these):

BRAND ORIGIN: Velluto is a GERMAN brand with Italian design, delivering to every EU country and to Switzerland.
NEVER describe Velluto as Dutch, Nederlands, Netherlands-based, or any other
nationality — a false origin claim is misleading advertising (§ 5 UWG).

STRADAPRO GLASSES (available in 4 colours: Arancia/orange, Espresso/brown, Nero/black, Viola/purple):
- Italian design, high-performance functionality
- UV400 protection — certified eye safety, blocks 100% UVA and UVB
- Ultra-lightweight: 25 grams
- Adjustable nose pads — secure fit, zero pressure on long rides
- Built-in anti-fog system — clear vision on climbs and in variable weather
- Compatible with VellutoPuro and VellutoVisione interchangeable lenses (click-in, tool-free)
- 30-day risk-free trial — test on real rides
- Free shipping on orders over €89 (this is the SHIPPING threshold, NOT the product price)

VellutoPuro TRANSPARENT LENS:
- Optimised for road cyclists: ideal protection against wind and insects
- UV400 certified — 100% UVA and UVB protection
- Anti-fog performance
- Click-in system: fast, secure, tool-free lens swap
- 100% compatible with Velluto StradaPro

VellutoVisione™ HIGH CONTRAST LENS:
- VellutoVisione™ technology: instantly sharpens contrast and visual definition
- UV400 certified protection
- Click-in system: lens swap in seconds
- 100% compatible with Velluto StradaPro

VELLUTO CHROMO (photochromic model, launched Oct 2026 — 119 EUR, 4 colourways):
- ALWAYS link the Chromo to https://velluto-shop.com/pages/chromo (its page).
  NEVER link /products/velluto-chromo, and never build a Chromo product card.
- This is the ONLY Velluto product that is photochromic. The Chromo lens is
  self-tinting: it adapts to the light as you ride, clear in low light, darkening
  (and mirrored) in bright sun. This is why it suits autumn/winter's changing light.
- Colourways (the product's variant names): Nero Fumo, Nero Fuoco, Bianco Lago,
  Bianco Viola. Do NOT state which tint each one darkens to unless that is given.
- Price is 119 EUR. Never write 99 EUR (that was the pre-order price).
- So the Chromo — and ONLY the Chromo — may be described as photochromic AND as
  having a mirrored finish in sun.
- NOT supplied, so NEVER state or imply: transition speed in seconds, light
  transmission percentages, temperature behaviour, durability or lifespan of the
  photochromic coating, or any test result. If the article needs a number the
  facts above do not contain, leave it out.
- UV400 protection.
- The StradaPro is still a two-lens interchangeable system and is NEITHER
  photochromic NOR mirrored. Never blur the two: photochromic/mirrored belong to
  the Chromo, the tool-free lens swap belongs to the StradaPro.

STANDING OFFER (permanent, confirmed by the operator 2026-11-29): the 30-day trial on the
StradaPro glasses: riders can try them for 30 days. State it ONCE per article, in the
first half, in plain words ("30-day trial", "test them on real rides"). Add NO condition
that is not given here (who pays return shipping, refund timing, wear state): say the
conditions are on the product page. It is not a discount and not time-limited. It does
not cover accessories: they only carry the statutory 14-day withdrawal right, so never
promise a trial for them. Whether the Chromo is covered is NOT
confirmed: do not extend the trial to the Chromo.

DELIVERY AND NEW PRODUCTS (operator, 2026-11-29):
- Velluto delivers to every EU country and to Switzerland (since 2026-12-03). Not to the
  United Kingdom, Norway or outside Europe: never promise or imply delivery there. Do not
  quote shipping costs or delivery times; say they are shown at checkout.
- A new product is described ONLY with the facts in its product brief. No safety, visibility
  or road-legality claims (no "makes you visible in traffic", no "StVZO-compliant") unless
  the brief states them explicitly. No invented reviews or testimonials, no artificial
  scarcity ("only a few left", countdowns). Link only products that are active. Each price
  appears only beside its own product, never added together.

ACCESSORIES:
- Hard Case: anti-crash guarantee, fits all road cycling glasses, luxurious velvet finish
- Microfiber Cleaning Cloth: 25×25cm, 80% polyester / 20% polyamide
- Cleaning Spray: 50ml, apple fragrance, refillable, made in Germany
- TACX Bidon (Limited Edition): 500ml, dishwasher safe up to 40°C, made in Netherlands

VELLUTO FLEECE BALACLAVA (launched 2026-12-08; https://velluto-shop.com/products/velluto-fleece-balaclava):
- Fleece-lined balaclava for cold rides: covers head, ears, face and neck; thin enough to
  wear under a cycling helmet; eye opening that leaves room for cycling glasses; long neck
  guard that tucks into the jacket collar. Pull the face part down and it becomes a head
  cover with a neck warmer.
- Soft fleece lining inside, smooth stretch velvet outside. One size (head circumference
  55-65 cm), approx. 88 g, 90 % polyester / 10 % elastane. Colours: black, navy, pink,
  light grey, dark grey. 1 piece 19.90 EUR, pack of 2 34.90 EUR (each price only beside its
  pack, never added up). Delivery within 4 to 7 days.
- NEVER: temperature ratings ("down to -20 °C"), "windproof", "wind-blocking", "waterproof",
  anti-fog claims, certificates or test seals, reviews or testimonials, "according to the
  manufacturer" (Velluto is the manufacturer). The three small reflective strips are a
  design detail only: no visibility or safety claim.
- It pairs naturally with Velluto glasses (the eye opening leaves room for glasses); do not
  claim it prevents fogging of the glasses.

VELLUTO WINTER COLLECTION (collection https://velluto-shop.com/collections/velluto-cycling-apparel;
operator focus until end of March 2026/27: push it, call to action "Discover the winter collection"):
- Velluto Thermal Socks (https://velluto-shop.com/products/velluto-thermal-socks): crew-length
  cycling socks, reinforced heel and toe, ribbed cuff, black with grey logo, sizes M (EU 42-44)
  and L (EU 44.5-46.5), 76 % acrylic / 12 % wool / 11 % polyamide / 1 % elastane.
  1 pair 24.90 EUR, pack of 3 pairs 49.90 EUR.
- Velluto Winter Thermal Jersey, long sleeve (https://velluto-shop.com/products/velluto-winter-thermal-jersey):
  thermal fleece, 240 g/m2, four-way stretch, described as breathable and quick-drying,
  anti-pilling, 85 % nylon / 15 % elastane, purple/grey/brown/yellow, XS-XXL. 149.90 EUR.
- Velluto Winter Thermal Bib Tights (https://velluto-shop.com/products/velluto-winter-thermal-bib-tights):
  thermal fleece, long legs, seat pad, 85 % nylon / 15 % elastane, black/grey/brown, XS-3XL. 169.90 EUR.
- Velluto Winter Kit: Thermal Jersey + Bib Tights (https://velluto-shop.com/products/velluto-winter-kit-jersey-bib-tights):
  both pieces, colour and size chosen separately. 299.90 EUR. Never compute or state a saving
  against buying them separately.
- Velluto Thermal Cycling Gloves (https://velluto-shop.com/products/velluto-thermal-cycling-gloves):
  full-finger, soft fleece lining, three-layer fabric, smooth stretch outer, touchscreen fingertips
  on thumb and index finger, silicone grip on palm and fingers, elastic cuff, black, XS-XL.
  1 pair 39.90 EUR, 2 pairs 49.90 EUR. Never call them "Italian design". The only allowed
  comparison is with simple knitted gloves without a fleece lining.
- Delivery within 4 to 7 days. The Fleece Balaclava (above) is the hero product of the collection.
- NEVER: temperature ranges or ratings (not even ranges shown on a product page), "windproof",
  "waterproof", "thermal protection down to", certificates or seals, reviews or testimonials,
  "water-repellent", safety or visibility claims, "according to the manufacturer". Anti-fog tips for glasses are
  general advice, never a product claim.

WHAT THE STRADAPRO DOES NOT OFFER — NEVER ATTRIBUTE THESE TO THE STRADAPRO:
✗ Photochromic / self-tinting lenses  → that is the CHROMO, a separate product
✗ Mirrored lenses                     → that is the CHROMO, a separate product
✗ Multiple lens tints beyond Puro (clear) and Visione (high contrast)
The StradaPro solves changing light with its two interchangeable lenses, not with
one adapting lens. If the topic is photochromic or mirrored, write about the
CHROMO; never say the StradaPro is either.

WHAT NO VELLUTO PRODUCT OFFERS — NEVER WRITE THESE:
✗ Polarized lenses
✗ Prescription lenses / optical inserts

CRITICAL — NEVER CLAIM THIS:
✗ The StradaPro is NOT suitable to wear over normal prescription glasses (Over-Glasses use).
  Do NOT write: "fits over", "passt über", "over your glasses", "über der Brille",
  "Brillenträger können", "for glasses wearers", or any similar phrasing.
  The StradaPro is designed to be worn on its own, not as an over-glasses frame.

✗ Do NOT discuss prescription glasses as an alternative or mention that Velluto lacks a
  prescription option. Avoid the topic entirely — do not reference it even negatively.
  If glasses-wearers come up naturally, redirect to fit and lens versatility:
  "The StradaPro fits a wide range of face shapes and comes with interchangeable
   clear and high-contrast lenses for varying light conditions."
"""

# ── Ogilvy & Schwartz copywriting principles ─────────────────────────────────
COPY_PRINCIPLES = """
COPYWRITING PRINCIPLES (David Ogilvy + Eugene Schwartz):

OGILVY:
1. The headline must promise a specific, desirable benefit — not cleverness.
2. Be concrete and specific. "25 grams" beats "ultra-light". Specificity builds trust.
3. Write to one real person, not a crowd.
4. Never use superlatives without proof ("best", "number one" — back it up or cut it).
5. Testimonials and social proof convert. Weave in cyclist scenarios, not abstract claims.
6. The opening paragraph must pull the reader in. If it's boring, they're gone.

SCHWARTZ:
1. You don't create desire — you channel mass desire that already exists.
   Cyclists already want: to go faster, suffer less, see better, look good on the bike.
2. Match awareness level: these readers KNOW cycling glasses exist. They're deciding WHICH and WHY.
3. Build desire progressively — each paragraph deepens the want before the sell.
4. The product must feel inevitable by the time the CTA arrives.
5. Stack specific proof: weight, UV rating, anti-fog tech — specifics create belief.

RESULT: Every post must feel like advice from a faster, more experienced cycling friend
— not a sales pitch. The product mention should feel like a natural recommendation,
not an interruption.
"""


# ── White-hat SEO strategy (people-first; also what keeps us legally safe) ─────
# https://www.semrush.com/blog/white-hat-seo/ — honest, verifiable, genuinely useful
# content is simultaneously the best long-term SEO play AND the safest under EU/German
# advertising law. The two goals reinforce each other: no faked authority, no
# manipulation, no unverifiable claims.
WHITE_HAT_SEO = """
WHITE-HAT SEO STRATEGY (people-first, Google Search Essentials compliant). This is the
SAME discipline that keeps us legally safe: honest, verifiable, genuinely useful content.
Rank by being the best answer, never by tricking the reader or the crawler.

WRITE FOR THE READER FIRST:
- Fully satisfy the search intent behind the keyword. Answer what the cyclist actually
  typed, directly and early, before any sell.
- Original, specific, genuinely helpful content: real buying criteria, honest trade-offs,
  concrete specs (grams, UV rating, lens types). No generic filler, no padding for length.
- E-E-A-T through AUTHENTIC brand expertise: Velluto designs road cycling eyewear, so
  write with real product knowledge. NEVER manufacture experience you don't have — no
  invented tests, ride reports, lab results, ratings or awards (black-hat AND illegal).

ON-PAGE (do it naturally, never forced):
- Use the primary keyword and natural variants where they genuinely fit — title, one H2,
  the opening. NO keyword stuffing: no unnatural repetition, no keyword lists, no filler.
- Clear structure: one topic per H2, skimmable paragraphs, descriptive subheads.
- Accurate, descriptive alt text on every image (describe what is actually shown).
- Helpful internal links to relevant Velluto pages with natural, descriptive anchor text
  (never "click here", never exact-match keyword-stuffed anchors).
- Title + meta description that honestly describe the page and earn the click — no
  clickbait the body doesn't deliver.

NEVER (black-hat — this hurts rankings AND legal standing):
- Keyword stuffing, hidden/invisible text, cloaking (content written only for crawlers).
- Doorway pages, spun/duplicated/templated content, substance-free AI filler.
- Misleading titles or claims, fake reviews, fake ratings, fabricated tests or awards.
- Disparaging, superlative, or unverifiable claims about competitors (see LEGAL COMPLIANCE).
"""


# ── Token tracking ───────────────────────────────────────────────────────────

_MODEL_COSTS = {
    "claude-opus-4-7":           (5.0,  25.0),
    "claude-sonnet-4-6":         (3.0,  15.0),
    "claude-haiku-4-5-20251001": (1.0,   5.0),   # was 0.80/4.0 — undercounted Haiku 20%
}

def log_usage(inp: int, out: int, model: str = "claude-sonnet-4-6",
              rate: float = 1.0) -> float:
    """rate: price multiplier — 0.5 for Batch-API calls (50% discount on all tokens)."""
    today = str(datetime.date.today())
    log = json.load(open(USAGE_LOG)) if os.path.exists(USAGE_LOG) else {}
    e = log.setdefault(today, {"runs": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
    e["runs"] += 1; e["input_tokens"] += inp; e["output_tokens"] += out
    ip, op = _MODEL_COSTS.get(model, (3.0, 15.0))
    cost = (inp * ip + out * op) / 1_000_000 * rate
    e["cost_usd"] = round(e["cost_usd"] + cost, 6)
    json.dump(log, open(USAGE_LOG, "w"), indent=2)
    return cost


def print_usage():
    if not os.path.exists(USAGE_LOG): return
    log = json.load(open(USAGE_LOG))
    total = sum(v["cost_usd"] for v in log.values())
    today = log.get(str(datetime.date.today()), {}).get("cost_usd", 0)
    days = sorted(log.keys())[-7:]
    avg = sum(log[d]["cost_usd"] for d in days) / len(days)
    print(f"\n💰 Cost — Today: ${today:.4f} | 7-day avg: ${avg:.4f} | Total: ${total:.4f}")


# ── Shopify data ─────────────────────────────────────────────────────────────

def graphql(query: str) -> dict:
    r = requests.post(f"https://{SHOPIFY_STORE}/admin/api/2024-01/graphql.json",
                      headers=SHOPIFY_HEADERS, json={"query": query}, timeout=15)
    return r.json().get("data", {})


# ── AI image generation ──────────────────────────────────────────────────────

# ── Approved image whitelist ─────────────────────────────────────────────────
# Keyed by filename (without extension) for Claude to match against topic.
WHITELIST = {
    "brown1":                    "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/brown1.webp?v=1776868549",
    "002":                       "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/002.webp?v=1776868548",
    "004":                       "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/004_1462e923-4e9b-497f-a0a0-0f58cb98b84a.webp?v=1776868548",
    "003":                       "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/003.webp?v=1776868548",
    "Rick_Arancia":              "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Rick_Arancia.webp?v=1776855699",
    "Review_19":                 "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_19.webp?v=1776854998",
    "Review_18":                 "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_18.jpg?v=1776852440",
    "visioneexplained":          "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/visioneexplained.webp?v=1776851525",
    "purplestats":               "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/purplestats.webp?v=1776851523",
    "offerpurple":               "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/offerpurple.webp?v=1776851522",
    "Review_16":                 "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_16.webp?v=1776851056",
    "Review_17":                 "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_17.webp?v=1776851053",
    "Review_12":                 "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_12.webp?v=1776851049",
    "Review_6":                  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_6.webp?v=1776851050",
    "Review_7":                  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_7.webp?v=1776851050",
    "Review_10":                 "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_10.webp?v=1776851050",
    "Review_5":                  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_5.webp?v=1776851050",
    "Review_3":                  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_3.webp?v=1776851050",
    "Review_9":                  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_9.webp?v=1776851049",
    "Review_13":                 "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_13.webp?v=1776851048",
    "Review_4":                  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_4.webp?v=1776851048",
    "Review_1":                  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_1.webp?v=1776851050",
    "Review_2":                  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_2.webp?v=1776851048",
    "Review_14":                 "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Review_14.webp?v=1776851049",
    "testimonialmob7":           "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/testimonialmob7.webp?v=1776794573",
    "image00012":                "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/image00012.jpg?v=1776695290",
    "Hero-mobile-v2":            "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Hero-mobile-v2.webp?v=1776419818",
    "Hero-mobile":               "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Hero-mobile.webp?v=1776355362",
    "Lifestyle_1x1":             "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Lifestyle_1x1_fe573806-27fe-4b9d-8be3-be91c2f1aadb.webp?v=1775581088",
    "TransparentMale":           "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/TransparentMale.webp?v=1775574512",
    "productbrown":              "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/productbrown.webp?v=1776792355",
    "productorange":             "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/productorange.webp?v=1776792409",
    "productblack":              "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/productblack.webp?v=1776792135",
    "productblackmale":          "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/productblackmale.webp?v=1776792135",
    "productorangemale":         "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/productorangemale.webp?v=1776792409",
    "productbrownfemale":        "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/productbrownfemale.webp?v=1776792355",
    "VellutoModelMale002":       "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/VellutoModelMale002.webp?v=1775213817",
    "FooterExportsPeople":       "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/FooterExportsPeople.webp?v=1775212054",
    "Lifestylestudiomobile":     "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Lifestylestudiomobile.webp?v=1775138516",
    "Lifestyle_mobileUGC":       "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Lifestyle_mobileUGC.webp?v=1775138102",
    "FooterExports_Female":      "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/FooterExports_Female.webp?v=1775138042",
    "BuildtoPerform":            "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/BuildtoPerformEditedv2Mobile.webp?v=1775081368",
    "VellutoAboutUs":            "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/VellutoAboutUs.webp?v=1775037042",
    "AllGlasses":                "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/AllGlasses.webp?v=1774979597",
    "LifestyleSection_Transparent": "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/LifestyleSection_Transparent.webp?v=1774975640",
    "LifestyleSection_Orange":   "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/LifestyleSection_Orange.webp?v=1774975205",
    "Velluto_BuilttoPerform_Violet": "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Velluto_BuilttoPerform_Mobile_Violet.webp?v=1774970814",
    # Phase 4.6 — "May 2026 outdoor shoot" (_5 intentionally omitted). The name is
    # misleading and was believed until scanned: 6 of these 10 are NOT photographs.
    # _3, _6, _7, _8, _9 and _11 carry a C2PA manifest naming OpenAI gpt-image 2.0
    # with IPTC digitalSourceType = trainedAlgorithmicMedia — AI-generated, and
    # publicly verifiable by anyone at contentcredentials.org/verify since the
    # manifest ships with the file on our CDN. Only _1 and _4 have camera EXIF.
    # See data/ai_media_inventory.json and scripts/ai_image_scan.py.
    "Shooting_Outdoors_May_2026_1":  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Shooting_Outdoors_May_2026_1.png?v=1779885436",
    "Shooting_Outdoors_May_2026_4":  "https://cdn.shopify.com/s/files/1/0621/5607/9275/files/Shooting_Outdoors_May_2026_4.png?v=1779885436",
    # Only _1 and _4 of the "May 2026 outdoor shoot" are photographs. _3, _6, _7,
    # _8, _9 and _11 were removed 2026-08-17 on their own C2PA evidence; _2 and
    # _10 followed the same day, confirmed by hand — their metadata was stripped,
    # so the file could not testify either way. Do not restore any of them; the
    # inventory guard below drops them again regardless.
}

# ── AI-generated media may not enter the pool ────────────────────────────────
# Removing keys by hand is not enough on its own: the pool is edited by hand, and
# an image whose origin is discovered later would otherwise have to be chased
# through two separate lists. This reads the verdicts in
# data/ai_media_inventory.json (written by scripts/ai_image_scan.py) and drops
# anything classified "ai", wherever it appears.
#
# Art. 50(4) AI Act requires disclosure for AI image content that appears
# authentic, and § 5a UWG independently makes a photorealistic AI image
# suggesting a real riding situation misleading by omission. Not publishing them
# settles both without a label under every hero image.
def _ai_generated_keys() -> set:
    try:
        import json as _json
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "data", "ai_media_inventory.json"), encoding="utf-8") as f:
            return {k for k, v in (_json.load(f) or {}).items()
                    if isinstance(v, dict) and v.get("verdict") == "ai"}
    except Exception:
        return set()


_AI_KEYS = _ai_generated_keys()
_still_listed = sorted(_AI_KEYS & set(WHITELIST))
if _still_listed:
    print(f"   ⚠️  KI-Bilder aus dem Pool entfernt: {', '.join(_still_listed)}")
    for _k in _still_listed:
        WHITELIST.pop(_k, None)

# Images that should NOT be used as blog hero (stats, offers, UI graphics)
_EXCLUDE_AS_HERO = {"purplestats", "offerpurple", "visioneexplained"}

# Images confirmed too small for a 1200×800 cover (would be upscaled → blurry/oversized)
# Dimensions from scan: Rick_Arancia=534×626, Review_2=1024×1365, Review_14=670×803
_TOO_SMALL_FOR_HERO = {"Rick_Arancia", "Review_2", "Review_14"}

HERO_WHITELIST = {k: v for k, v in WHITELIST.items()
                  if k not in _EXCLUDE_AS_HERO and k not in _TOO_SMALL_FOR_HERO}

# Categorise so 3 daily posts always rotate across visually distinct image types
IMAGE_CATEGORIES = {
    "review":    ["Review_1","Review_3","Review_4","Review_5","Review_6",
                  "Review_7","Review_9","Review_10","Review_12","Review_13",
                  "Review_16","Review_17","Review_18","Review_19","testimonialmob7","image00012"],
    "lifestyle": ["TransparentMale","VellutoModelMale002","FooterExportsPeople",
                  "FooterExports_Female","Lifestylestudiomobile","Lifestyle_mobileUGC",
                  "Lifestyle_1x1","LifestyleSection_Transparent","LifestyleSection_Orange",
                  "Velluto_BuilttoPerform_Violet","Hero-mobile-v2","Hero-mobile","brown1",
                  # Phase 4.6 — the two camera frames from the May 2026 set; the
                  # other eight are AI and gone (see WHITELIST).
                  "Shooting_Outdoors_May_2026_1","Shooting_Outdoors_May_2026_4"],
    "product":   ["productblack","productblackmale","productorange","productorangemale",
                  "productbrown","productbrownfemale","AllGlasses","BuildtoPerform",
                  "VellutoAboutUs","002","003","004"],
}
# Cycle: review → lifestyle → product → review → …
_CAT_ORDER = ["review", "lifestyle", "product"]


def pick_image() -> str:
    """
    Rotate through categories (review/lifestyle/product) so consecutive posts
    never look similar. Within each category, shuffle without repeating.
    State is persisted in images_used.json.
    """
    state = json.load(open(IMAGES_LOG)) if os.path.exists(IMAGES_LOG) else {"used": [], "cat_index": 0}
    if isinstance(state, list):          # migrate old format
        state = {"used": state, "cat_index": 0}

    cat_index = state.get("cat_index", 0) % len(_CAT_ORDER)
    category  = _CAT_ORDER[cat_index]
    pool      = [k for k in IMAGE_CATEGORIES[category] if k in HERO_WHITELIST]
    used      = state.get("used", [])
    avail     = [k for k in pool if k not in used]
    if not avail:                         # all used in this category — reset just this category
        used  = [k for k in used if k not in pool]
        avail = pool[:]

    key = random.choice(avail)
    used.append(key)
    state = {"used": used, "cat_index": (cat_index + 1) % len(_CAT_ORDER)}
    json.dump(state, open(IMAGES_LOG, "w"), indent=2)
    print(f"   Cover image: {key} [{category}]")
    return HERO_WHITELIST[key]


def pick_cover(topic: str, keyword: str | None = None) -> str:
    """Cover image for a post. Try a fresh AI-generated, topic-specific image
    (hosted on Shopify Files); fall back to the curated rotation pool so the
    bot never fails on image issues."""
    try:
        import image_generator
        url = image_generator.generate_cover(topic, keyword or topic)
        if url:
            return url
    except Exception as e:
        print(f"   ⚠️  AI cover gen failed ({e}); using curated pool")
    return pick_image()


# Only active products, only cycling glasses + relevant accessories
ALLOWED_HANDLES = {
    "velluto-stradapro-cycling-glasses-arancia",
    "velluto-stradapro-cycling-glasses-espresso",
    "velluto-stradapro-cycling-glasses-nero",
    "velluto-stradapro-cycling-glasses-viola",
    "vellutopuro-interchangeable-lenses",
    "velluto-visione-interchangeable-lenses",
    "velluto-hard-case",
    "velluto-microfiber-cleaning-cloth",
    "velluto-drinking-bottle-limited-edition",
    "velluto-cleaning-spray",
    # The Chromo is deliberately NOT in this list. Articles link it to its page,
    # https://velluto-shop.com/pages/chromo, not to the product listing, and a product
    # here would give the model a /products/velluto-chromo URL to build a card from.
    # (Launch stock was 4 units; the operator confirmed ~100 by early November.)
}

# Winter collection. Articles about these products must link, show and price THE
# product from their title, not the glasses (before 16.12. a balaclava article
# got a StradaPro product card, a glasses hero and "from 69 EUR").
# match: regex on keyword/title (EN/DE/NL/FR/ES/IT); price: the "from" price.
WINTER_PRODUCTS = [
    {"handle": "velluto-fleece-balaclava",
     "match": r"balaclava|sturmhaube|bivakmuts|cagoule|passamontagna|pasamonta",
     "price": "from 19.90 EUR"},
    {"handle": "velluto-thermal-cycling-gloves",
     "match": r"glove|handschuh|handschoen|gants|guante|guanti",
     "price": "from 39.90 EUR"},
    {"handle": "velluto-thermal-socks",
     "match": r"sock|socken|sokken|chaussette|calcet|calze",
     "price": "from 24.90 EUR"},
    {"handle": "velluto-winter-thermal-jersey",
     "match": r"jersey|trikot|shirt|maillot|maglia|camiseta",
     "price": "149.90 EUR"},
    {"handle": "velluto-winter-thermal-bib-tights",
     "match": r"\bbib|tights|trägerhose|broek|cuissard|culotte|salopette",
     "price": "169.90 EUR"},
    {"handle": "velluto-winter-kit-jersey-bib-tights",
     "match": r"clothing|kleidung|kleding|outfit|winter kit|winterset|v[eê]tement|ropa|abbigliamento",
     "price": "299.90 EUR"},
]
WINTER_HANDLES = {w["handle"] for w in WINTER_PRODUCTS}
# Gift / accessory round-ups without a single product: the small winter items.
_WINTER_ROUNDUP = ["velluto-fleece-balaclava", "velluto-thermal-cycling-gloves",
                   "velluto-thermal-socks"]


def winter_match(text: str) -> list[dict]:
    """WINTER_PRODUCTS entries named in text, in order of first appearance."""
    t = (text or "").lower()
    hits = []
    for w in WINTER_PRODUCTS:
        m = re.search(w["match"], t, re.I)
        if m:
            hits.append((m.start(), w))
    return [w for _, w in sorted(hits, key=lambda x: x[0])]


def featured_for_topic(text: str, products: list[dict]) -> tuple[list[dict], str | None]:
    """(product cards, price string) for an apparel topic; ([], None) otherwise.
    Glasses topics keep the existing StradaPro rotation."""
    if not is_apparel_topic(text):
        return [], None
    by_handle = {p["handle"]: p for p in products}
    hits = winter_match(text)
    handles = [w["handle"] for w in hits] or _WINTER_ROUNDUP
    cards = [by_handle[h] for h in handles if h in by_handle][:2]
    price = hits[0]["price"] if hits else "from 19.90 EUR"
    return cards, (price if cards else None)


def winter_cover(text: str, products: list[dict]) -> str | None:
    """Hero image for an apparel topic: the featured image of the product in the
    title (AI-made product images are labelled via data/ai_media_inventory.json)."""
    cards, _ = featured_for_topic(text, products)
    return next((c["image"] for c in cards if c.get("image")), None)


@retry(max_attempts=3, delay=5, label="get_products")
def get_products() -> list[dict]:
    r = requests.get(
        f"https://{SHOPIFY_STORE}/admin/api/2024-01/products.json"
        "?limit=50&published_status=published&fields=id,title,handle,status,image",
        headers=SHOPIFY_HEADERS, timeout=15)
    products = []
    for p in r.json().get("products", []):
        if p.get("status") != "active": continue
        if p["handle"] not in ALLOWED_HANDLES and p["handle"] not in WINTER_HANDLES: continue
        img = p.get("image", {}).get("src", "") if p.get("image") else ""
        products.append({
            "title":  p["title"],
            "handle": p["handle"],
            "url":    f"https://velluto-shop.com/products/{p['handle']}",
            "image":  img,
        })
    return products


def verify_product_url(url: str) -> bool:
    """Check that a product URL returns 200."""
    try:
        r = requests.get(url, timeout=8, allow_redirects=True)
        return r.status_code == 200
    except Exception:
        return False


def get_cdn_images() -> list[dict]:
    """Return only lifestyle/glasses DSC shoot images from CDN."""
    data = graphql('{ files(first: 100, query: "media_type:IMAGE") { edges { node { ... on MediaImage { image { url } } } } } }')
    results = []
    for e in data.get("files", {}).get("edges", []):
        url = e.get("node", {}).get("image", {}).get("url", "")
        if not url: continue
        fname = url.split("/")[-1].split("?")[0].lower()
        # Only DSC lifestyle photos from photo shoots
        if fname.startswith("dsc"):
            results.append({"url": url, "filename": fname})
    return results


def pick_lifestyle_images(cdn_images: list[dict], n: int = 2) -> list[str]:
    """Pick n random DSC lifestyle images — these are always contextually appropriate."""
    pool = [img["url"] for img in cdn_images]
    if not pool:
        return []
    return random.sample(pool, min(n, len(pool)))


# ── Cycling context ──────────────────────────────────────────────────────────

def get_cycling_context() -> str:
    return {
        1:  "Winter training, Mallorca cycling camps, Zwift indoor season",
        2:  "Omloop Het Nieuwsblad, Kuurne-Brussel-Kuurne approaching",
        3:  "Milan-Sanremo, E3 Saxo Bank Classic, spring classics",
        4:  "Ronde van Vlaanderen, Paris-Roubaix, Amstel Gold Race, Liège-Bastogne-Liège",
        5:  "Giro d'Italia, gravel season, Alpe d'HuZes NL",
        6:  "Tour de Suisse, Critérium du Dauphiné, summer gravel rides",
        7:  "Tour de France, Dutch cycling camps in Alps & Pyrenees",
        8:  "Vuelta a España, late summer sportives",
        9:  "Vuelta, gravel season peak, autumn sportives NL",
        10: "Il Lombardia, autumn cycling NL, end-of-season rides",
        11: "Cyclocross season, winter preparation",
        12: "Cyclocross peak, holiday gifts for cyclists"
    }[datetime.date.today().month]


TOPIC_POOL = [
    # UV & lens technology
    "why UV400 protection matters for road cyclists",
    "lens categories 0-3 explained for road cyclists",
    "high contrast lenses for cycling — when you need them",
    "clear lens cycling glasses — when and why to use them",
    "how anti-fog coating works on cycling glasses",
    "VellutoVisione high contrast lens review for road cyclists",
    "transparent cycling lens vs tinted lens — complete guide",
    "UV400 vs UV380 cycling glasses — what is the difference",
    # Anti-fog & weather
    "how anti-fog cycling glasses work — what to look for",
    "how to prevent cycling glasses from fogging on cold climbs",
    "cycling glasses for wind and rain — what to look for",
    "cycling glasses for low light and overcast Dutch weather",
    "best cycling glasses for autumn rides in the Netherlands",
    "winter cycling glasses guide — what to look for",
    "cycling glasses for early morning rides — low light tips",
    # Fit & comfort
    "cycling glasses fit guide — adjustable nose pads and frame sizing",
    "how to choose cycling glasses for your face shape",
    "why lightweight cycling glasses matter on long rides",
    "cycling glasses that don't slip — what to look for",
    "cycling glasses for small faces — fit guide 2026",
    "best cycling glasses for long distance sportives",
    "cycling glasses for narrow faces — a buyers guide",
    # Interchangeable lenses
    "interchangeable lens cycling glasses — are they worth it",
    "how to swap cycling glass lenses in under 10 seconds",
    "best interchangeable lens cycling glasses 2026",
    "click-in lens system cycling glasses — what to look for",
    "cycling glasses with two lenses — complete buying guide",
    # Road cycling specific
    "gravel cycling glasses vs road cycling glasses — key differences",
    "how cycling glasses protect against insects, debris and UV",
    "best cycling glasses for long climbs with changing light",
    "cycling glasses for the Giro d'Italia — what the pros use",
    "best cycling glasses for the Tour de France stage conditions",
    "cycling glasses for criteriums — speed and clarity",
    "cycling glasses for gran fondos — the complete guide",
    "road cycling glasses for beginners — what you need to know",
    # Buying guides & comparisons
    "the best cycling glasses under €150 in 2026",
    "cycling glasses under €100 — worth it or not",
    "what makes road cycling glasses different from regular sunglasses",
    "cycling eye protection — why glasses are non-negotiable equipment",
    "how to clean cycling glasses properly without scratching lenses",
    "best cycling glasses for wide heads 2026",
    "cycling glasses buying guide — 10 things to check",
    "cycling glasses vs ski goggles — key differences explained",
    # Dutch & NL market
    "de beste wielrenbril van 2026 — koopgids",
    "wielrenbril met verwisselbare glazen — wat je moet weten",
    "anti-condens wielrenbril — hoe werkt het",
    "wielrenbril voor brede gezichten — pasgids",
    "sportbril voor wielrennen — UV bescherming uitgelegd",
    "wielrenbril voor slechte weersomstandigheden — Nederland",
    "beste wielrenbril onder 150 euro in 2026",
    "wielrenbril voor de Amstel Gold Race — wat te kiezen",
    # Competitor comparison (educational angle)
    "POC cycling glasses vs budget alternatives — honest comparison",
    "Oakley cycling glasses — are premium brands worth the price",
    "cycling glasses brands compared — what to look for in 2026",
    "why expensive cycling glasses are not always better",
    # Seasonal & event-driven
    "cycling glasses for spring classics — Ronde van Vlaanderen tips",
    "best cycling glasses for summer heat and bright sun",
    "cycling glasses gift guide for road cyclists 2026",
    "new cycling glasses for the new season — what changed in 2026",
]


GLASSES_ROTATION = [
    "velluto-stradapro-cycling-glasses-nero",
    "velluto-stradapro-cycling-glasses-viola",
    "velluto-stradapro-cycling-glasses-espresso",
    "velluto-stradapro-cycling-glasses-arancia",
]

def research_new_topics() -> list[str]:
    """Use DuckDuckGo trends + Claude Haiku to discover 3 fresh blog topics daily."""
    existing_dynamic = json.load(open(DYNAMIC_LOG)) if os.path.exists(DYNAMIC_LOG) else []
    all_known = TOPIC_POOL + existing_dynamic
    try:
        from ddgs import DDGS
        snippets = []
        with DDGS() as ddgs:
            for q in ["cycling glasses trend 2026", "wielrenbril review 2026", "best sports glasses cyclists"]:
                for h in list(ddgs.text(q, max_results=3)):
                    snippets.append(f"{h.get('title','')}: {h.get('body','')[:100]}")
        context = "\n".join(snippets[:8])
    except Exception:
        context = "cycling glasses, road cycling eyewear, UV protection, anti-fog lenses"

    r = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=300,
        messages=[{"role": "user", "content":
            f"Trending cycling search context:\n{context}\n\n"
            f"Already covered topics (DO NOT repeat):\n{all_known[-20:]}\n\n"
            "Suggest 3 NEW blog post topics for a cycling glasses brand targeting Dutch road cyclists. "
            "Focus on what people are actively searching for: buyer intent, comparisons, how-tos, seasonal. "
            "Return ONLY a JSON array of 3 strings."}]
    )
    log_usage(r.usage.input_tokens, r.usage.output_tokens, model="claude-haiku-4-5-20251001")
    try:
        raw = r.content[0].text.strip()
        if raw.startswith("```"): raw = raw.split("```")[1].lstrip("json").strip()
        new_topics = json.loads(raw)
        merged = list(dict.fromkeys(existing_dynamic + new_topics))  # dedup, preserve order
        json.dump(merged, open(DYNAMIC_LOG, "w"), indent=2)
        print(f"   Discovered {len(new_topics)} new topics: {new_topics}")
        return new_topics
    except Exception as e:
        print(f"   ⚠️  Topic research parse failed: {e}")
        return []


def get_unused_topic() -> str:
    """Pick an unused topic from static pool + dynamically discovered topics."""
    used = json.load(open(TOPIC_LOG)) if os.path.exists(TOPIC_LOG) else []
    dynamic = json.load(open(DYNAMIC_LOG)) if os.path.exists(DYNAMIC_LOG) else []
    full_pool = list(dict.fromkeys(TOPIC_POOL + dynamic))  # static first, then dynamic
    available = [t for t in full_pool if t not in used]
    if not available:
        used, available = [], full_pool[:]
    topic = random.choice(available)
    used.append(topic)
    json.dump(used, open(TOPIC_LOG, "w"), indent=2)
    return topic


def get_featured_glasses(products: list[dict]) -> dict | None:
    """Rotate through the 4 StradaPro colours day by day."""
    day_index = datetime.date.today().toordinal() % len(GLASSES_ROTATION)
    target_handle = GLASSES_ROTATION[day_index]
    for p in products:
        if p["handle"] == target_handle:
            return p
    return next((p for p in products if "stradapro" in p["handle"]), None)


# ── Trend search ─────────────────────────────────────────────────────────────

def search_trends() -> str:
    try:
        from ddgs import DDGS
        results = []
        with DDGS() as ddgs:
            for q in ["wielrenbril 2026 nieuws", "road cycling glasses 2026"]:
                for h in list(ddgs.text(q, max_results=3)):
                    results.append(f"- {h.get('title','')}: {h.get('body','')[:100]}")
        return "\n".join(results[:5])
    except Exception as e:
        return f"(unavailable: {e})"


# ── Language switcher HTML ───────────────────────────────────────────────────

def build_article_html(en: str, nl: str, de: str) -> str:
    """Wrap 3 language blocks in a tab switcher. Each block must start with its own H1."""
    style = """<style>
.vl-tabs{display:flex;gap:8px;margin:0 0 32px 0}
.vl-tabs button{padding:8px 20px;border:2px solid #1a1a1a;background:none;cursor:pointer;
  font-weight:700;border-radius:4px;font-size:13px;letter-spacing:.3px;transition:all .15s}
.vl-tabs button.on{background:#1a1a1a;color:#fff}
.vl-block{display:none}
.vl-block.on{display:block}
.vl-block h1{font-size:1.9em;font-weight:800;line-height:1.25;margin:0 0 20px}
</style>"""
    js = """<script>
function vl(l){
  ['en','nl','de'].forEach(function(x){
    document.getElementById('vl-'+x).className='vl-block'+(x===l?' on':'');
    document.getElementById('vl-b'+x).className=(x===l?'on':'');
  });
}
</script>"""
    return f"""{style}{js}
<div class="vl-tabs">
  <button id="vl-ben" class="on" onclick="vl('en')">EN</button>
  <button id="vl-bnl" onclick="vl('nl')">NL</button>
  <button id="vl-bde" onclick="vl('de')">DE</button>
</div>
<div id="vl-en" class="vl-block on">{en}</div>
<div id="vl-nl" class="vl-block">{nl}</div>
<div id="vl-de" class="vl-block">{de}</div>"""


ARTICLE_CSS = """
  /* ── Velluto Magazine Article — self-contained, scoped under .vl ── */
  /* Full-viewport breakout from any Shopify article container        */
  .vl{
    width:100vw;
    position:relative;
    left:50%;
    transform:translateX(-50%);
    overflow-x:hidden;
    background:#f5f4f1;
    color:#0a0a0a;
    font-family:'Manrope','Helvetica Neue',Helvetica,Arial,sans-serif;
    font-size:16px;line-height:1.55;
    -webkit-font-smoothing:antialiased;
    text-rendering:optimizeLegibility;
    --bg:#f5f4f1;--bg-2:#ebeae5;--ink:#0a0a0a;--ink-2:#1b1b1b;--mute:#8b8a85;
    --hair:#0a0a0a14;--hair-strong:#0a0a0a26;--paper:#ffffff;
    --sans:'Manrope','Helvetica Neue',Helvetica,Arial,sans-serif;
  }
  .vl *,.vl *::before,.vl *::after{box-sizing:border-box;margin:0;padding:0}
  .vl img{max-width:100%;display:block}
  .vl a{color:inherit}
  /* ── Shell ── */
  .vl .wrap{max-width:1400px;margin:0 auto;padding:0 32px}
  @media(max-width:1080px){.vl .wrap{padding:0 24px}}
  @media(max-width:720px){.vl .wrap{padding:0 18px}}
  @media(max-width:480px){.vl .wrap{padding:0 16px}}
  /* ── Hero ── */
  .vl .hero{padding:64px 0 0}
  .vl .hero-eyebrow{font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);font-weight:600;margin-bottom:24px;display:inline-flex;gap:10px;align-items:center;}
  .vl .hero-eyebrow::before{content:"";width:24px;height:1px;background:var(--ink);display:inline-block;}
  .vl .hero-title{font-family:var(--sans);font-weight:600;font-size:clamp(40px,6.4vw,92px);line-height:1.0;letter-spacing:-0.035em;color:var(--ink);max-width:18ch;text-wrap:balance;}
  .vl .hero-title em{font-style:italic;font-weight:500;font-family:Georgia,'Times New Roman',serif;letter-spacing:-0.02em;}
  .vl .hero-sub{margin-top:28px;font-size:18px;line-height:1.5;color:var(--ink-2);max-width:50ch;font-weight:400;}
  .vl .hero-meta-bottom{margin-top:64px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:24px;padding:24px 0;border-top:1px solid var(--hair-strong);border-bottom:1px solid var(--hair-strong);}
  .vl .hero-meta-bottom div{display:flex;flex-direction:column;gap:6px}
  .vl .hero-meta-bottom dt{font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);font-weight:600;}
  .vl .hero-meta-bottom dd{font-size:14px;color:var(--ink);font-weight:500}
  /* Hero figure — full bleed inside .vl .wrap (negative margins cancel the 32px padding) */
  .vl .hero-figure{margin:48px -32px 0;aspect-ratio:16/9;background:var(--bg-2);overflow:hidden;position:relative;}
  .vl .hero-figure img{width:100%;height:100%;object-fit:cover;filter:grayscale(1) contrast(1.02);}
  .vl .hero-figure .credit{position:absolute;left:24px;bottom:18px;font-size:10.5px;letter-spacing:.18em;text-transform:uppercase;color:#fff;font-weight:500;mix-blend-mode:difference;}
  /* ── Mobile TOC (replaces sidebar on phones) ── */
  .vl .toc-mobile{display:none}
  /* ── Article grid ── */
  .vl .article{display:grid;grid-template-columns:220px 1fr 220px;gap:48px;padding:80px 0 48px;align-items:start;}
  @media(max-width:1080px){.vl .article{grid-template-columns:180px 1fr;gap:32px}.vl .article aside.right{display:none}}
  @media(max-width:760px){.vl .article{grid-template-columns:1fr;gap:0;padding:48px 0}.vl .article aside.left,.vl .article aside.right{display:none}}
  /* ── TOC sidebar ── */
  .vl aside.left{position:sticky;top:120px}
  .vl .toc-head{font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);margin-bottom:18px;font-weight:600;}
  .vl .toc{list-style:none;display:flex;flex-direction:column;gap:0;border-top:1px solid var(--hair)}
  .vl .toc li{border-bottom:1px solid var(--hair)}
  .vl .toc a{display:flex;gap:12px;padding:11px 0;font-size:13px;color:var(--ink-2);text-decoration:none;line-height:1.35;align-items:flex-start;transition:padding-left .2s;}
  .vl .toc a span.num{font-size:10px;color:var(--mute);font-weight:600;flex-shrink:0;width:20px;padding-top:2px;letter-spacing:.08em;}
  .vl .toc a:hover,.vl .toc a.active{padding-left:4px;color:var(--ink)}
  .vl .toc a.active span.num{color:var(--ink)}
  .vl .toc a.active{font-weight:600}
  /* ── Article body ── */
  .vl article{max-width:680px;margin:0 auto}
  .vl article > * + *{margin-top:20px}
  .vl article p{font-size:17px;line-height:1.6;color:var(--ink-2);font-weight:400;text-wrap:pretty;}
  .vl article p.lede{font-size:clamp(20px,1.8vw,24px);line-height:1.45;color:var(--ink);font-weight:400;margin-bottom:36px;}
  .vl article h2{font-family:var(--sans);font-weight:600;font-size:clamp(26px,2.8vw,34px);line-height:1.1;letter-spacing:-0.025em;color:var(--ink);margin-top:64px;margin-bottom:8px;padding-top:28px;border-top:1px solid var(--hair-strong);scroll-margin-top:140px;text-wrap:balance;}
  .vl article h2 .sec-num{display:block;font-size:11px;color:var(--mute);letter-spacing:.22em;font-weight:600;margin-bottom:14px;text-transform:uppercase;}
  .vl article h2 em{font-style:italic;font-weight:500;font-family:Georgia,'Times New Roman',serif;}
  .vl article h3{font-family:var(--sans);font-weight:600;font-size:18px;letter-spacing:-0.01em;color:var(--ink);margin-top:20px;}
  .vl article a.inline{color:var(--ink);font-weight:600;text-decoration:none;background-image:linear-gradient(var(--ink),var(--ink));background-size:100% 1px;background-position:0 100%;background-repeat:no-repeat;padding-bottom:1px;transition:background-size .25s;}
  .vl article a.inline:hover{background-size:0% 1px;background-position:100% 100%}
  .vl article strong{color:var(--ink);font-weight:700}
  .vl article ul,.vl article ol{padding-left:0;list-style:none;border-top:1px solid var(--hair);margin-top:12px}
  .vl article ul li,.vl article ol li{position:relative;padding:16px 0 16px 56px;border-bottom:1px solid var(--hair);font-size:16px;color:var(--ink-2);line-height:1.55;}
  .vl article ul li::before{content:"";position:absolute;left:18px;top:25px;width:18px;height:1px;background:var(--ink);}
  .vl article ol{counter-reset:listcount}
  .vl article ol li{counter-increment:listcount}
  .vl article ol li::before{content:counter(listcount,decimal-leading-zero);position:absolute;left:0;top:16px;font-size:11px;letter-spacing:.12em;color:var(--ink);font-weight:700;}
  .vl article ul li strong,.vl article ol li strong{color:var(--ink);font-weight:700;display:inline;}
  /* ── Inline figure ── */
  .vl .inline-figure{margin:48px -80px;border:1px solid var(--hair);background:var(--bg-2);overflow:hidden;}
  .vl .inline-figure img{width:100%;aspect-ratio:16/9;object-fit:cover;filter:grayscale(1) contrast(1.03);}
  .vl .inline-figure .cap{padding:14px 20px;display:flex;justify-content:space-between;gap:16px;font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:var(--mute);font-weight:500;background:var(--paper);border-top:1px solid var(--hair);}
  .vl .inline-figure .cap span:last-child{text-transform:none;letter-spacing:0;font-style:italic;color:var(--ink-2);font-family:Georgia,serif;font-weight:400;font-size:13px}
  @media(max-width:1080px){.vl .inline-figure{margin:40px 0}}
  /* ── Pull quote ── */
  .vl .pullquote{margin:56px 0;padding:48px 0;border-top:1px solid var(--hair-strong);border-bottom:1px solid var(--hair-strong);text-align:center;}
  .vl .pullquote q{font-family:Georgia,'Times New Roman',serif;font-style:italic;font-weight:400;font-size:clamp(24px,2.8vw,36px);line-height:1.25;color:var(--ink);text-wrap:balance;display:block;letter-spacing:-0.01em;quotes:"\\201C" "\\201D";max-width:24ch;margin:0 auto;}
  .vl .pullquote cite{font-family:var(--sans);font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);font-style:normal;font-weight:600;display:block;margin-top:24px;}
  /* ── Criteria grid ── */
  .vl .criteria{display:grid;grid-template-columns:repeat(2,1fr);gap:1px;background:var(--hair-strong);border:1px solid var(--hair-strong);margin:32px 0;}
  .vl .crit{background:var(--paper);padding:28px 24px;display:flex;flex-direction:column;gap:10px;min-height:180px;}
  .vl .crit .num{font-size:10.5px;color:var(--mute);letter-spacing:.22em;font-weight:700;text-transform:uppercase;}
  .vl .crit h4{font-weight:600;font-size:19px;line-height:1.2;letter-spacing:-0.015em;color:var(--ink);}
  .vl .crit p{font-size:14px;color:var(--ink-2);line-height:1.5;margin-top:auto;}
  @media(max-width:520px){.vl .criteria{grid-template-columns:1fr}}
  /* ── Product card ── */
  .vl .product{margin:64px 0;background:var(--paper);display:grid;grid-template-columns:1fr 1fr;overflow:hidden;border:1px solid var(--hair-strong);box-shadow:0 2px 12px rgba(0,0,0,0.07);}
  .vl .product-media{background:var(--paper);position:relative;aspect-ratio:4/3;overflow:hidden;border-right:1px solid var(--hair-strong);}
  .vl .product-media img{width:100%;height:100%;object-fit:cover;transition:transform .8s ease;}
  .vl .product:hover .product-media img{transform:scale(1.03)}
  .vl .product-tag{position:absolute;top:14px;left:14px;font-size:10px;letter-spacing:.2em;text-transform:uppercase;background:var(--ink);color:#fff;padding:6px 10px;font-weight:600;}
  .vl .product-info{padding:36px 32px;display:flex;flex-direction:column;gap:18px}
  .vl .product-eyebrow{font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);font-weight:600;}
  .vl .product-name{font-weight:600;font-size:28px;line-height:1.1;letter-spacing:-0.025em;color:var(--ink);}
  .vl .product-name em{font-family:Georgia,serif;font-style:italic;font-weight:500;}
  .vl .product-specs{display:grid;grid-template-columns:1fr 1fr;gap:16px;padding:18px 0;border-top:1px solid var(--hair);border-bottom:1px solid var(--hair);}
  .vl .spec dt{font-size:10px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);margin-bottom:4px;font-weight:600;}
  .vl .spec dd{font-size:14.5px;color:var(--ink);font-weight:600}
  .vl .product-price{font-size:22px;color:var(--ink);font-weight:600;letter-spacing:-0.015em;}
  .vl .product-price small{font-size:11px;color:var(--mute);letter-spacing:.18em;margin-left:8px;text-transform:uppercase;font-weight:600}
  .vl .product-cta-row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
  .vl .product-cta{display:inline-flex;align-items:center;justify-content:space-between;gap:14px;background:var(--ink);color:#fff;padding:14px 20px;font-weight:600;font-size:13px;text-decoration:none;letter-spacing:.06em;text-transform:uppercase;transition:background .2s,transform .2s;flex:1;min-width:200px;}
  .vl .product-cta:hover{background:#2a2a2a;transform:translateY(-1px)}
  .vl .product-cta svg{width:14px;height:14px;transition:transform .25s}
  .vl .product-cta:hover svg{transform:translateX(3px)}
  .vl .product-cta.secondary{background:transparent;color:var(--ink);border:1px solid var(--ink);flex:0 0 auto}
  .vl .product-cta.secondary:hover{background:var(--ink);color:#fff}
  @media(max-width:680px){.vl .product{grid-template-columns:1fr}.vl .product-media{border-right:none;border-bottom:1px solid var(--hair-strong);aspect-ratio:1/1}.vl .product-info{padding:28px 22px}}
  .vl .product.compact .product-name{font-size:24px}
  .vl .product.compact .product-media{aspect-ratio:1/1}
  /* ── Spec strip ── */
  .vl .spec-strip{display:grid;grid-template-columns:repeat(4,1fr);border-top:1px solid var(--hair-strong);border-bottom:1px solid var(--hair-strong);margin:48px 0;}
  .vl .spec-strip > div{padding:28px 20px;border-left:1px solid var(--hair);display:flex;flex-direction:column;gap:6px;}
  .vl .spec-strip > div:first-child{border-left:none}
  .vl .spec-strip .big{font-size:46px;line-height:1;letter-spacing:-0.04em;color:var(--ink);display:flex;align-items:baseline;gap:3px;font-weight:600;}
  .vl .spec-strip .big sup{font-size:16px;color:var(--ink);font-weight:500;letter-spacing:0;opacity:.6}
  .vl .spec-strip .lbl{font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);margin-top:8px;font-weight:600;}
  @media(max-width:680px){.vl .spec-strip{grid-template-columns:repeat(2,1fr)}.vl .spec-strip > div:nth-child(3){border-left:none}.vl .spec-strip > div{border-top:1px solid var(--hair)}.vl .spec-strip > div:nth-child(-n+2){border-top:none}}
  /* ── Variants ── */
  .vl .variants{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:var(--hair-strong);margin:40px 0;border:1px solid var(--hair-strong);}
  .vl .variants a{background:var(--paper);display:flex;flex-direction:column;gap:0;text-decoration:none;color:var(--ink);transition:background .2s;}
  .vl .variants a:hover{background:var(--bg)}
  .vl .variants img{aspect-ratio:1/1;width:100%;object-fit:cover;background:#f7f5f0}
  .vl .variants .v-info{padding:14px 16px;display:flex;justify-content:space-between;align-items:baseline;gap:8px}
  .vl .variants .v-name{font-weight:600;font-size:13px;letter-spacing:-0.01em}
  .vl .variants .v-price{font-size:12px;color:var(--mute);font-weight:500}
  @media(max-width:600px){.vl .variants{grid-template-columns:repeat(2,1fr)}}
  /* ── FAQ ── */
  .vl .faq{margin:24px 0 0;border-top:1px solid var(--hair-strong)}
  .vl .faq details{border-bottom:1px solid var(--hair)}
  .vl .faq summary{list-style:none;cursor:pointer;padding:24px 0;display:flex;justify-content:space-between;align-items:flex-start;gap:24px;font-weight:600;font-size:18px;line-height:1.3;color:var(--ink);letter-spacing:-0.015em;transition:color .15s;}
  .vl .faq summary::-webkit-details-marker{display:none}
  .vl .faq summary::after{content:"";display:inline-block;width:14px;height:14px;flex-shrink:0;margin-top:6px;background-image:linear-gradient(var(--ink),var(--ink)),linear-gradient(var(--ink),var(--ink));background-size:14px 1.4px,1.4px 14px;background-position:center;background-repeat:no-repeat;transition:transform .25s;}
  .vl .faq details[open] summary::after{background-size:14px 1.4px,0 0;transform:rotate(180deg);}
  .vl .faq .answer{padding:0 36px 28px 0;font-size:15.5px;line-height:1.6;color:var(--ink-2);animation:vl-fadein .25s ease;}
  @keyframes vl-fadein{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}
  /* ── Mobile share strip (visible only ≤760px, below article) ── */
  .vl .mobile-share{display:none}
  /* ── Right sidebar ── */
  .vl aside.right{position:sticky;top:120px;font-size:13px;color:var(--mute)}
  .vl .author-card{padding:0 0 24px;}
  .vl .author-card .avatar{width:48px;height:48px;border-radius:50%;background:#e0dfd9;background-size:cover;background-position:center;margin-bottom:14px;filter:grayscale(1) contrast(1.02);}
  .vl .author-card .role{font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);margin-bottom:6px;font-weight:600;}
  .vl .author-card .name{font-size:16px;color:var(--ink);font-weight:600;letter-spacing:-0.01em}
  .vl .author-card .bio{font-size:12.5px;color:var(--mute);margin-top:8px;line-height:1.5}
  .vl .share{margin-top:28px;padding-top:24px;border-top:1px solid var(--hair)}
  .vl .share-head{font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);margin-bottom:10px;font-weight:600}
  .vl .share-list{display:flex;flex-direction:column;gap:0}
  .vl .share-list a{text-decoration:none;color:var(--ink);font-size:13px;font-weight:500;padding:10px 0;border-bottom:1px solid var(--hair);display:flex;justify-content:space-between;transition:padding .2s;}
  .vl .share-list a:hover{padding-left:4px}
  .vl .share-list a span:last-child{opacity:.4}
  .vl .italian-note{margin-top:28px;padding-top:24px;border-top:1px solid var(--hair);font-family:Georgia,serif;font-style:italic;font-size:14px;line-height:1.5;color:var(--ink-2);}
  .vl .italian-note small{display:block;font-family:var(--sans);font-style:normal;font-weight:600;font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);margin-bottom:8px;}
  /* ── Ride Fast CTA ── */
  .vl .ride{margin:80px 0 0;background:var(--ink);color:#fff;padding:96px 32px;position:relative;overflow:hidden;}
  .vl .ride-inner{max-width:1340px;margin:0 auto;display:grid;grid-template-columns:1fr 1fr;gap:48px;align-items:end;}
  .vl .ride h2{font-family:var(--sans);font-weight:600;font-size:clamp(48px,8vw,120px);line-height:.95;letter-spacing:-0.045em;color:#fff;}
  .vl .ride h2 em{font-family:Georgia,serif;font-style:italic;font-weight:500;color:#fff;opacity:.6;}
  .vl .ride p{font-size:15.5px;line-height:1.55;color:#ffffffaa;max-width:42ch;font-weight:300;}
  .vl .ride-cta{display:inline-flex;align-items:center;gap:10px;background:#fff;color:var(--ink);padding:18px 28px;text-decoration:none;font-weight:700;font-size:12.5px;letter-spacing:.1em;text-transform:uppercase;margin-top:24px;transition:background .2s,transform .2s;}
  .vl .ride-cta:hover{background:var(--bg);transform:translateY(-2px)}
  .vl .ride-cta svg{width:14px;height:14px}
  /* ── Reveal animation ── */
  .vl .reveal{opacity:0;transform:translateY(12px);transition:opacity .7s ease,transform .7s ease}
  .vl .reveal.in{opacity:1;transform:none}
  /* ── Responsive — 1080px ── */
  @media(max-width:1080px){
    .vl .hero{padding-top:48px}
    .vl .hero-figure{margin-left:-24px;margin-right:-24px}
    .vl .ride{padding-left:24px;padding-right:24px}
  }
  /* ── Responsive — 720px ── */
  @media(max-width:720px){
    .vl .hero{padding-top:40px}
    .vl .hero-eyebrow{margin-bottom:18px;font-size:10.5px}
    .vl .hero-title{font-size:clamp(34px,9vw,52px);max-width:none}
    .vl .hero-sub{margin-top:20px;font-size:16.5px}
    .vl .hero-meta-bottom{margin-top:36px;padding:18px 0;grid-template-columns:repeat(2,1fr);gap:16px 18px;}
    .vl .hero-meta-bottom dd{font-size:13px}
    .vl .hero-figure{margin:36px -18px 0}
    .vl .hero-figure .credit{left:14px;bottom:12px;font-size:9.5px}
    /* show mobile TOC */
    .vl .toc-mobile{
      display:block;margin:36px -18px 0;background:var(--paper);
      border-top:2px solid var(--ink);border-bottom:1px solid var(--hair-strong);
    }
    .vl .toc-mobile summary{
      list-style:none;cursor:pointer;padding:18px 20px;display:flex;justify-content:space-between;
      align-items:center;font-size:11px;letter-spacing:.22em;text-transform:uppercase;
      color:var(--ink);font-weight:700;min-height:52px;
    }
    .vl .toc-mobile summary::-webkit-details-marker{display:none}
    .vl .toc-mobile summary .count{font-weight:500;color:var(--mute);letter-spacing:.18em;font-size:10.5px;display:flex;align-items:center;gap:10px;}
    .vl .toc-mobile summary .count::after{content:"+";font-size:18px;color:var(--ink);font-weight:300;line-height:1;transition:transform .25s}
    .vl .toc-mobile[open] summary .count::after{transform:rotate(45deg)}
    .vl .toc-mobile ol{list-style:none;border-top:1px solid var(--hair);}
    .vl .toc-mobile li{border-bottom:1px solid var(--hair)}
    .vl .toc-mobile li:last-child{border-bottom:0}
    .vl .toc-mobile a{display:flex;gap:14px;padding:16px 20px;font-size:15px;color:var(--ink);text-decoration:none;line-height:1.35;min-height:52px;align-items:center;}
    .vl .toc-mobile a .n{font-size:11px;color:var(--mute);font-weight:700;letter-spacing:.08em;flex-shrink:0;width:24px;}
    /* article */
    .vl .article{padding:56px 0 32px}
    .vl article > * + *{margin-top:18px}
    .vl article p{font-size:16.5px}
    .vl article p.lede{font-size:19px;margin-bottom:28px}
    .vl article h2{font-size:clamp(24px,6.4vw,30px);margin-top:48px;padding-top:24px;scroll-margin-top:80px;}
    .vl article h2 .sec-num{font-size:10.5px;margin-bottom:10px}
    .vl article ul li,.vl article ol li{padding:14px 0 14px 48px;font-size:16px;min-height:52px;}
    .vl article ul li::before{top:23px;left:16px;width:16px}
    .vl article ol li::before{font-size:10.5px}
    .vl .inline-figure{margin:32px -18px;border-left:0;border-right:0}
    .vl .inline-figure .cap{padding:12px 18px;font-size:10.5px;flex-direction:column;gap:4px;align-items:flex-start}
    .vl .pullquote{margin:36px 0;padding:32px 0}
    .vl .pullquote q{font-size:clamp(22px,6vw,28px);max-width:18ch}
    .vl .pullquote cite{margin-top:18px;font-size:10px}
    .vl .criteria{margin:24px 0;grid-template-columns:1fr}
    .vl .crit{min-height:0;padding:22px 20px}
    .vl .spec-strip{margin:32px 0}
    .vl .spec-strip > div{padding:22px 16px}
    .vl .spec-strip .big{font-size:34px}
    .vl .product{margin:44px 0}
    .vl .product-media{aspect-ratio:4/3}
    .vl .product-info{padding:24px 20px;gap:16px}
    .vl .product-name{font-size:24px}
    .vl .product-specs{padding:14px 0;gap:14px}
    .vl .product-cta-row{flex-direction:column;align-items:stretch}
    .vl .product-cta{flex:0 0 auto;min-width:0;min-height:52px;width:100%;justify-content:space-between;}
    .vl .product-cta.secondary{text-align:center;justify-content:center}
    .vl .variants{margin:28px 0}
    .vl .variants .v-info{padding:12px 14px}
    .vl .faq summary{font-size:16.5px;padding:20px 0;gap:16px;min-height:56px;}
    .vl .faq .answer{padding:0 0 22px;font-size:15.5px}
    /* mobile share strip */
    .vl .mobile-share{
      display:flex;align-items:center;gap:0;margin:40px 0 0;
      border-top:1px solid var(--hair-strong);border-bottom:1px solid var(--hair-strong);
      padding:0;overflow:hidden;
    }
    .vl .mobile-share span{font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--mute);font-weight:600;padding:16px 18px;flex-shrink:0;border-right:1px solid var(--hair);}
    .vl .mobile-share a{flex:1;display:flex;align-items:center;justify-content:center;padding:16px 12px;font-size:12.5px;font-weight:600;text-decoration:none;color:var(--ink);letter-spacing:.06em;text-transform:uppercase;border-right:1px solid var(--hair);min-height:52px;transition:background .2s;}
    .vl .mobile-share a:last-child{border-right:none}
    .vl .mobile-share a:active{background:var(--bg-2)}
    .vl .ride{margin:64px 0 0;padding:64px 18px}
    .vl .ride-inner{grid-template-columns:1fr;gap:20px}
    .vl .ride h2{font-size:clamp(40px,11vw,64px)}
    .vl .ride p{font-size:15px;max-width:none}
    .vl .ride-cta{width:100%;justify-content:space-between;padding:16px 20px;min-height:52px;}
  }
  /* ── Responsive — 480px ── */
  @media(max-width:480px){
    .vl .wrap{padding:0 16px}
    .vl .hero-title{font-size:clamp(30px,10vw,46px);letter-spacing:-0.03em;line-height:1.02}
    .vl .hero-meta-bottom div:nth-child(n+3){display:none}
    .vl .toc-mobile{margin-left:-16px;margin-right:-16px}
    .vl .toc-mobile summary{padding:16px 18px}
    .vl .toc-mobile a{padding:14px 16px;font-size:14.5px}
    .vl .inline-figure{margin-left:-16px;margin-right:-16px}
    .vl article p{font-size:16px}
    .vl article p.lede{font-size:18px}
    .vl .product-info{padding:22px 18px}
    .vl .product-name{font-size:22px}
    .vl .crit{padding:20px 18px}
    .vl .spec-strip > div{padding:18px 14px}
    .vl .spec-strip .big{font-size:32px}
    .vl .mobile-share span{padding:14px 14px}
    .vl .mobile-share a{padding:14px 10px;font-size:12px}
    .vl .ride{padding:48px 20px}
    .vl .ride h2{font-size:clamp(38px,13vw,56px)}
  }
  /* hover only on real hover devices */
  @media(hover:none){
    .vl .product:hover .product-media img{transform:none}
  }
"""

ARTICLE_JS = """
<script>
  // toc active — desktop sidebar + mobile accordion
  const tocLinks = document.querySelectorAll('#toc a, #tocMobile a');
  const sections = [...document.querySelectorAll('article h2')];
  const setActive = () => {
    const y = window.scrollY + 180;
    let active = sections[0]?.id;
    for (const s of sections) { if (s.offsetTop <= y) active = s.id; }
    tocLinks.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + active));
  };
  document.addEventListener('scroll', setActive, {passive:true});
  setActive();
  // close mobile TOC after tapping a link
  document.querySelectorAll('#tocMobile a').forEach(a => {
    a.addEventListener('click', () => {
      const t = document.getElementById('tocMobile');
      if (t) t.open = false;
    });
  });
  // animated counters
  const animateCount = (el) => {
    const target = parseInt(el.dataset.count, 10);
    const dur = 1100, start = performance.now();
    const step = (t) => {
      const p = Math.min(1, (t - start) / dur);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(target * eased).toString();
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };
  // reveal + counter trigger
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (e.isIntersecting) {
        e.target.classList.add('in');
        e.target.querySelectorAll?.('[data-count]').forEach(animateCount);
        io.unobserve(e.target);
      }
    }
  }, {threshold:0.2});
  document.querySelectorAll('.spec-strip, .criteria, .product, .pullquote, .inline-figure, .variants, .hero-figure, .related-grid').forEach(el => {
    el.classList.add('reveal'); io.observe(el);
  });
  // FAQ accordion — one open at a time
  document.querySelectorAll('.faq details').forEach(d => {
    d.addEventListener('toggle', () => {
      if (d.open) document.querySelectorAll('.faq details').forEach(o => { if (o !== d) o.open = false; });
    });
  });
</script>
"""


def get_season_year() -> str:
    m = datetime.date.today().month
    y = datetime.date.today().year
    if m in (12, 1, 2): return f"Winter {y}"
    if m in (3, 4, 5):  return f"Frühjahr {y}"
    if m in (6, 7, 8):  return f"Sommer {y}"
    return f"Herbst {y}"


# ── Content generation ───────────────────────────────────────────────────────

@retry(max_attempts=3, delay=10, label="generate")
def generate(topic: str, trends: str, cover_url: str, products: list[dict]) -> tuple[dict, str]:

    # Featured glasses: rotate daily through 4 colours
    featured_glasses = get_featured_glasses(products)
    accessories = [p for p in products if "stradapro" not in p["handle"]
                   and p["handle"] not in WINTER_HANDLES][:1]
    featured_products = [p for p in [featured_glasses] + accessories if p][:2]
    _winter_cards, _ = featured_for_topic(topic, products)
    if _winter_cards:
        featured_products = _winter_cards

    product_json = json.dumps([{
        "title": p["title"], "url": p["url"], "image": p["image"]
    } for p in featured_products], indent=2)

    seo_insights = load_seo_insights(topic=topic)

    system = f"""You are the SEO content manager and lead copywriter for Velluto (velluto-shop.com), \
a premium GERMAN road cycling eyewear brand with Italian design, delivering to every EU country and to Switzerland.

{BRAND_FACTS}

{COPY_PRINCIPLES}

{WHITE_HAT_SEO}
{(chr(10) + seo_insights + chr(10)) if seo_insights else ""}
WRITING RULES:
1. Every language version must be 100% in that language — no mixed words (brand names Velluto/StradaPro are OK).
2. Each language block starts with a full H1 in that language.
3. Only link to products using the EXACT URLs provided — never invent URLs.
4. Use ONLY the image URLs provided — never invent image URLs.
5. Before writing a single claim about Velluto products, verify it against BRAND_FACTS above.
6. Photochromic and mirrored lenses belong to the Velluto CHROMO (a real product).
   The StradaPro is NEITHER — it is a two-lens interchangeable system. Polarized and
   prescription lenses exist in NO Velluto product.
   ✓ "The Velluto Chromo is photochromic, clear to grey as the light changes."
   ✓ "Oakley's Prizm lenses are polarized; the Velluto StradaPro gives you two click-in lenses instead."
   ✗ "The Velluto StradaPro's photochromic lenses adapt..."  (false — that is the Chromo)
   ✗ "The Velluto Chromo's polarized lenses..."  (false — no Velluto lens is polarized)
7. If the topic is photochromic or mirrored, write about the CHROMO. If it implies a
   feature NO Velluto product has (polarized, prescription), reframe honestly: explain
   the category, then show how Velluto's actual lenses solve the need.
8. NEVER use the em-dash "—" or a spaced en-dash " – " anywhere. Use commas, periods or colons instead. (Normal hyphens in compound words are fine.)"""

    user = f"""Date: {datetime.date.today().strftime('%d %B %Y')} | {get_cycling_context()}
Topic: {topic}
Trends: {trends}

KEYWORD STRATEGY — pick ONE long-tail keyword (3-5 words, low-medium competition, buyer intent).
Use it naturally in: H1, opening paragraph, one H2, meta description. Max 4 uses total. No stuffing.

NO IMAGES in the body. The cover image is set separately. Do not write any <img> tags.
Use hyperlinks and product cards only for visual product integration.

PRODUCTS (EXACT URLs only — never invent):
{product_json}

Write 3 language versions (1400-1800 words each — go deep, comprehensive coverage beats thin content):

<h2>[Contains long-tail keyword naturally — do NOT use <h1>, the theme renders the article title as the page H1]</h2>
<p>[Intro — {get_cycling_context()} hook, keyword appears here]</p>
<h2>[Core cyclist problem]</h2>
<p>[2-3 expert paragraphs]</p>
<h2>[What to look for — practical checklist]</h2>
<h2>[Why Velluto]</h2>
[Product card:
<div style="border:2px solid #111;border-radius:8px;padding:20px;margin:24px 0;max-width:340px;">
  <img src="PRODUCT_IMAGE_URL" alt="PRODUCT_TITLE" style="max-width:160px;border-radius:6px;margin-bottom:12px;display:block;">
  <strong style="font-size:15px;">PRODUCT_TITLE</strong><br>
  <a href="PRODUCT_URL" style="display:inline-block;margin-top:12px;padding:9px 20px;background:#111;color:#fff;text-decoration:none;border-radius:4px;font-weight:700;">CTA</a>
</div>]
<h2>[FAQ — 3 questions]</h2>
<p>[CTA → https://velluto-shop.com]</p>

Use EXACTLY this output format — delimiters on their own lines, no extra text outside them:

===META===
keyword: <chosen long-tail keyword>
title_en: <max 60 chars, contains keyword>
meta_description: <max 155 chars English, contains keyword>
tags: <ENGLISH ONLY, choose ONLY from: cycling glasses,road cycling,velluto,StradaPro — never invent new tags>
===EN===
<complete English HTML here>
===NL===
<complete Dutch HTML here — 100% Dutch>
===DE===
<complete German HTML here — 100% German>
===END==="""

    GENERATE_MODEL = "claude-sonnet-4-6"
    # Cached system prefix: BRAND_FACTS + rules are byte-stable within a run, so gate
    # retries and extra peak-season articles read them at ~0.1x input price.
    response = client.messages.create(
        model=GENERATE_MODEL,
        max_tokens=16000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}]
    )
    cost = log_usage(response.usage.input_tokens, response.usage.output_tokens, model=GENERATE_MODEL)
    print(f"   Tokens in:{response.usage.input_tokens} out:{response.usage.output_tokens} | ${cost:.4f}")

    raw = response.content[0].text
    post = _parse_response(raw)
    print(f"   Keyword: {post.get('keyword', '—')}")
    return post


def _parse_response(raw: str) -> dict:
    """Parse delimiter-based response — robust against HTML containing quotes or braces."""
    def extract(tag_start, tag_end):
        m = re.search(rf'{re.escape(tag_start)}\n(.*?)\n{re.escape(tag_end)}', raw, re.DOTALL)
        return m.group(1).strip() if m else ""

    meta_block = extract("===META===", "===EN===")
    en_html    = extract("===EN===",   "===NL===")
    nl_html    = extract("===NL===",   "===DE===")
    de_html    = extract("===DE===",   "===END===")

    post = {"en_html": en_html, "nl_html": nl_html, "de_html": de_html}
    for line in meta_block.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            post[k.strip()] = v.strip()

    required = {"keyword", "title_en", "meta_description", "tags", "en_html", "nl_html", "de_html"}
    missing = required - set(post.keys())
    if missing or not post.get("en_html"):
        raise ValueError(f"Response missing fields: {missing}. Raw snippet: {raw[:300]}")
    return post


# ── Quality validation ───────────────────────────────────────────────────────

FORBIDDEN_CLAIMS = [
    # All brand-feature fact checks (mirrored / photochromic / polarized /
    # prescription / over-glasses) now live in briefs.quality_gate.check_brand_facts,
    # which is SENTENCE-AWARE: it only flags a claim ATTRIBUTED to Velluto, and lets
    # competitor comparisons ("Oakley's mirrored lenses") and informational/FAQ
    # mentions through. The old regexes here matched those tokens ANYWHERE, so on
    # premium comparison articles (which naturally discuss competitor lens features)
    # they hard-blocked every publish — the cause of the 2026-07-15+ publish outage.
    # NB: "tinted lens" was dropped entirely — Velluto DOES offer tinted lenses
    # (Puro/Visione), so it was never a valid brand-fact violation.
]

def validate(post: dict, products: list[dict]) -> list[str]:
    """Return list of quality issues found."""
    issues = []
    allowed_urls = {p["url"] for p in products} | {"https://velluto-shop.com"}
    all_html = " ".join(post.get(f"{l}_html", "") for l in ["en", "nl", "de"])

    # ── Brand fact-check ──────────────────────────────────────────────────────
    for pattern, msg in FORBIDDEN_CLAIMS:
        if re.search(pattern, all_html, re.IGNORECASE):
            issues.append(f"[FACT] Post {msg}")

    for lang in ["en", "nl", "de"]:
        html = post.get(f"{lang}_html", "")

        # Check language consistency (rough heuristic — brand names are OK)
        if lang == "nl" and re.search(r'\b(the|and|for|with|your)\b', html):
            issues.append(f"[{lang}] May contain English words in Dutch version")
        if lang == "de" and re.search(r'\b(the|and|for|with)\b', html):
            issues.append(f"[{lang}] May contain English words in German version")

        # Check all hrefs are in allowed list
        hrefs = re.findall(r'href="(https?://[^"]+)"', html)
        for href in hrefs:
            if not any(href.startswith(base) for base in allowed_urls):
                issues.append(f"[{lang}] Unrecognised link: {href}")

        # No inline images allowed in body — cover only
        if re.search(r'<img\b', html):
            issues.append(f"[{lang}] Inline <img> tag found — body must be text/links only")

        # Body must NOT contain an H1 — the theme already renders the article
        # title as <h1 class="hero-title">, so a body H1 produces two H1s per
        # page (Ahrefs: "Multiple H1 tags").
        if "<h1" in html.lower():
            issues.append(f"[{lang}] <h1> found in body — theme renders the H1; use <h2> instead")

    return issues


# ── Publish ──────────────────────────────────────────────────────────────────

# Fixed tag vocabulary. The per-article keyword used to be added as a tag, which
# made Shopify spawn a thin /blogs/…/tagged/<keyword> page (×11 locales) for
# EVERY article — indexable, self-canonical, no meta description and not in the
# sitemap (Ahrefs: "Meta description missing", "Indexable page not in sitemap").
# Tags are now clamped to this stable set so no new tag pages ever appear.
ALLOWED_TAGS = ["cycling glasses", "road cycling", "velluto", "StradaPro"]


# Winter apparel / accessory topics are not about glasses. The theme shows the
# first tag (alphabetical) as the article's category, so a balaclava or glove
# article tagged "cycling glasses" was listed as CYCLING GLASSES on the blog.
# Those articles keep only "road cycling" + "velluto" (existing tag pages, so no
# new thin tag pages appear).
from briefs.topic import is_apparel_topic  # noqa: E402


def _safe_tags(raw: str, topic: str = "") -> str:
    """Clamp generated tags to ALLOWED_TAGS (case-insensitive, order-stable).
    Falls back to the base set if nothing matches, so tag pages stay stable.
    Apparel topics never get the glasses tags (see is_apparel_topic)."""
    if is_apparel_topic(topic):
        return "road cycling,velluto"
    allowed = {t.lower(): t for t in ALLOWED_TAGS}
    kept = [allowed[t.strip().lower()] for t in (raw or "").split(",")
            if t.strip().lower() in allowed]
    return ",".join(dict.fromkeys(kept)) if kept else ",".join(ALLOWED_TAGS[:3])


@retry(max_attempts=3, delay=5, label="publish")
def _featured_alt(title: str, keyword: str = "") -> str:
    """Alt text for the article's hero image.

    The theme renders `alt="{{ article.image.alt }}"` — with no alt on the
    Shopify Article resource that came out as alt="", i.e. the single most
    prominent image on every article page was invisible to screen readers and
    to any crawler (including the AI crawlers) reading the page.
    """
    subject = (keyword or title or "cycling glasses").strip()
    if is_apparel_topic(f"{keyword} {title}"):
        return f"Velluto winter collection: {subject}"[:120]
    return f"Velluto StradaPro cycling glasses — {subject}"[:120]


def publish(title: str, body_html: str, meta_desc: str, tags: str, featured_url: str,
            keyword: str = "") -> int | None:
    payload = {"article": {
        "title":           title,
        "body_html":       body_html,
        "published":       True,
        # Brand voice, NOT an editorial/independent byline — avoids the disguised-
        # advertising / Trennungsgebot problem (§ 5a UWG, Anhang Nr. 11).
        "author":          "Velluto",
        "tags":            _safe_tags(tags, f"{keyword} {title}"),
        "template_suffix": "velluto-magazine",
        "metafields": [{"key": "description_tag", "value": meta_desc[:155],
                        "type": "single_line_text_field", "namespace": "global"}]
    }}
    if featured_url:
        sep = "&" if "?" in featured_url else "?"
        payload["article"]["image"] = {
            "src": f"{featured_url}{sep}width=1200&height=800&crop=center",
            "alt": _featured_alt(title, keyword),
        }

    r = requests.post(
        f"https://{SHOPIFY_STORE}/admin/api/2024-01/blogs/{BLOG_ID}/articles.json",
        headers=SHOPIFY_HEADERS, json=payload, timeout=20)
    if r.status_code == 201:
        art = r.json()["article"]
        aid, handle = art["id"], art.get("handle", "")
        print(f"   ✓ Published: {title} (ID: {aid})")
        return aid, handle
    raise RuntimeError(f"Shopify publish failed {r.status_code}: {r.text[:300]}")


@retry(max_attempts=3, delay=5, label="replace-article")
def replace_article(article_id: int, title: str, body_html: str, meta_desc: str,
                    tags: str, featured_url: str | None = None, keyword: str = "") -> bool:
    """Replace an existing article's title/body/meta IN PLACE and re-publish it —
    same handle/URL (Shopify keeps the handle when only the title changes). Used by
    the legal compliance rewrite to bring a drafted article back clean without
    losing its URL/rankings."""
    payload = {"article": {
        "id":              article_id,
        "title":           title,
        "body_html":       body_html,
        "published":       True,
        "author":          "Velluto",
        "tags":            _safe_tags(tags, f"{keyword} {title}"),
        "metafields": [{"key": "description_tag", "value": meta_desc[:155],
                        "type": "single_line_text_field", "namespace": "global"}],
    }}
    if featured_url:
        sep = "&" if "?" in featured_url else "?"
        payload["article"]["image"] = {
            "src": f"{featured_url}{sep}width=1200&height=800&crop=center",
            "alt": _featured_alt(title, keyword),
        }
    r = requests.put(
        f"https://{SHOPIFY_STORE}/admin/api/2024-01/blogs/{BLOG_ID}/articles/{article_id}.json",
        headers=SHOPIFY_HEADERS, json=payload, timeout=20)
    if r.status_code in (200, 201):
        print(f"   ♻️  Replaced article {article_id} in place (compliant rewrite)")
        return True
    raise RuntimeError(f"Shopify replace failed {r.status_code}: {r.text[:300]}")


_BLOG_HANDLE_CACHE: dict = {}


def _blog_handle() -> str:
    """Resolve (and cache) the blog handle for BLOG_ID so we can build article URLs."""
    if "handle" not in _BLOG_HANDLE_CACHE:
        handle = "velluto-the-magazine"  # known default; refreshed below if reachable
        try:
            r = requests.get(
                f"https://{SHOPIFY_STORE}/admin/api/2024-01/blogs/{BLOG_ID}.json",
                headers=SHOPIFY_HEADERS, timeout=15)
            if r.status_code == 200:
                handle = r.json().get("blog", {}).get("handle") or handle
        except Exception:
            pass
        _BLOG_HANDLE_CACHE["handle"] = handle
    return _BLOG_HANDLE_CACHE["handle"]


def fetch_recent_articles(limit: int = 50) -> list[dict]:
    """
    Fetch recent published blog articles as related-link candidates for the
    quality gate. Each item carries a ready-made absolute `url`. Best-effort —
    returns [] on any failure so the pipeline never breaks.
    """
    try:
        handle = _blog_handle()
        r = requests.get(
            f"https://{SHOPIFY_STORE}/admin/api/2024-01/blogs/{BLOG_ID}/articles.json",
            params={"limit": limit, "published_status": "published",
                    "fields": "id,title,handle,tags,created_at"},
            headers=SHOPIFY_HEADERS, timeout=20)
        if r.status_code != 200:
            return []
        out = []
        for a in r.json().get("articles", []):
            h = a.get("handle") or ""
            if not h:
                continue
            out.append({
                "id":         a.get("id"),
                "title":      a.get("title", ""),
                "handle":     h,
                "tags":       a.get("tags", ""),
                "created_at": a.get("created_at", ""),
                "url":        f"https://velluto-shop.com/blogs/{handle}/{h}",
            })
        return out
    except Exception as e:
        print(f"   ⚠️  fetch_recent_articles failed: {e}")
        return []


# ── NL GEO Agent — Quality Compounding ──────────────────────────────────────

def get_quality_targets() -> dict:
    """
    Read quality_level.json (day counter) and return writing targets.
    Targets compound +10%/day from Day 1 baseline, capped at Day 30.
    """
    state = json.load(open(QUALITY_LOG)) if os.path.exists(QUALITY_LOG) else {"day": 1}
    day = max(1, min(int(state.get("day", 1)), 30))
    factor = 1.0 + 0.10 * (day - 1)          # Day 1 = 1.0×, Day 7 = 1.6×, Day 14 = 2.3×, Day 30 = 3.9×
    return {
        "day":                day,
        "word_count":         int(900 * factor),         # 900 → 1800+ words
        "faq_count":          min(3 + (day - 1), 9),     # 3 → 9 FAQ questions
        "include_comparison": day >= 5,
        "include_stats":      day >= 3,
        "include_product_table": day >= 7,
    }


def increment_quality_day():
    """Advance the quality day counter by 1."""
    state = json.load(open(QUALITY_LOG)) if os.path.exists(QUALITY_LOG) else {"day": 1}
    state["day"] = state.get("day", 1) + 1
    json.dump(state, open(QUALITY_LOG, "w"), indent=2)


def get_article_number() -> str:
    """Return zero-padded article number (e.g. '001') and increment the counter."""
    state = json.load(open(ARTICLE_NUM_LOG)) if os.path.exists(ARTICLE_NUM_LOG) else {"num": 1}
    n = max(1, int(state.get("num", 1)))
    padded = f"{n:03d}"
    state["num"] = n + 1
    json.dump(state, open(ARTICLE_NUM_LOG, "w"), indent=2)
    return padded


# TODO: replace Claude lookup with Google Keyword Planner API for real volume data
@retry(max_attempts=2, delay=5, label="research_market_keywords")
def research_market_keywords(en_keyword: str, skip_volumes: bool = False,
                             forced: dict | None = None) -> dict:
    """
    Given the primary EN keyword, return the best keyword + search intent + volume
    for ALL shop markets (DE + SHOP_LOCALES).

    Flow:
    1. Claude Haiku — picks the best local keyword per market + writes search intent.
       (Language-native selection: Haiku knows what cyclists actually search per country.)
    2. DataForSEO search_volume/live — validates exact monthly volume for each
       Haiku-selected keyword in one batch HTTP call.
    3. Volume attached to each locale entry in the return dict.

    Returns: {"de": {"keyword": ..., "intent": ..., "volume": int}, "nl": {...}, ...}
    Graceful fallback: if DataForSEO is unavailable, falls back to Haiku-only (volume=0).
    """
    # Always include "en" for the primary article keyword, regardless of SHOP_LOCALES
    research_locales = ["en"] + [loc for loc in TRANSLATE_LOCALES if loc != "en"]
    all_locales = ["de"] + research_locales

    # ── Step 1: Claude Haiku — locale-native keyword selection + intent ────────
    locale_list = "\n".join(
        f'  "{loc}": {{"keyword": "...", "intent": "..."}}'
        for loc in all_locales
    )
    HAIKU = "claude-haiku-4-5-20251001"
    r = client.messages.create(
        model=HAIKU,
        max_tokens=1000,
        system="You are an SEO keyword researcher for cycling eyewear. Return ONLY valid JSON, no extra text.",
        messages=[{"role": "user", "content":
            f"Primary EN keyword: {en_keyword}\n\n"
            "For EACH market locale below, find the BEST local search keyword a cyclist would "
            "actually type (NOT a literal translation — use natural local search behaviour and "
            "terminology for that country) and describe the search intent in one sentence.\n"
            "The keyword must show BUYING or CHOOSING intent: the wording a rider uses when "
            "ready to buy or compare (the local equivalents of 'buy', 'best', 'price', "
            "'cheap', 'alternative', 'vs', 'gift'). Never an informational how/what/why "
            "phrase. Avoid keywords built on 'test' or 'review': the shop does not run "
            "product tests, so such a keyword would promise content it cannot honestly "
            "deliver.\n\n"
            "Return exactly this JSON structure:\n"
            "{{\n"
            f"{locale_list}\n"
            "}}"
        }]
    )
    log_usage(r.usage.input_tokens, r.usage.output_tokens, model=HAIKU)
    raw = r.content[0].text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1].lstrip("json").strip()
    result = json.loads(raw)

    # ── Step 2: Normalise Haiku results ───────────────────────────────────────
    fallback = {"keyword": en_keyword, "intent": "", "volume": 0}
    normalised: dict = {"de": result.get("de", {"keyword": en_keyword, "intent": ""})}
    for loc in research_locales:
        normalised[loc] = result.get(loc, fallback)
    for entry in normalised.values():
        entry.setdefault("volume", 0)
    # Operator-chosen target keywords win over the model's pick (en_keyword_queue
    # "market_keywords"): the home markets (DE, NL) are where the orders are, so the
    # buying phrase is set deliberately instead of left to a guess.
    for loc, forced_kw in (forced or {}).items():
        if loc in normalised and forced_kw:
            normalised[loc] = {"keyword": forced_kw, "volume": 0,
                               "intent": "reader ready to buy or choose; fixed by the operator"}
            print(f"   [{loc}] target keyword fixed: {forced_kw}")

    # ── Step 3: DataForSEO search_volume/live — attach real volumes ───────────
    # Skipped for compliance rewrites (replace_id): the article/topic already exists,
    # volumes only label keywords for reporting — no need to burn the daily cap.
    if skip_volumes:
        print("   DataForSEO: skipped (rewrite — volumes not needed)")
    else:
        try:
            from keyword_research import get_search_volumes
            kw_map   = {loc: entry["keyword"] for loc, entry in normalised.items()}
            volumes  = get_search_volumes(kw_map)
            for loc, entry in normalised.items():
                entry["volume"] = volumes.get(loc, 0)
            if volumes:
                print(f"   DataForSEO: volumes attached for {len(volumes)} locales")
        except Exception as e:
            print(f"   ⚠️  DataForSEO volume lookup failed: {e} — continuing without volumes")

    return normalised




# ── DE-primary magazine article generation ───────────────────────────────────

@retry(max_attempts=3, delay=10, label="generate_de_primary")
def generate_de_primary(kw: dict, products: list[dict], quality: dict,
                        commercial: dict | None = None,
                        brief: dict | None = None,
                        retry_feedback: str | None = None) -> dict:
    """
    Generate a full English magazine article using the Velluto HTML template structure.
    Publishes in English (Shopify primary locale). DE/NL/FR etc. are registered via T&A.
    kw must include 'art_num' key (e.g. '014').

    commercial: optional commercial config from load_commercial_config(). When
                provided, the EN-primary template price interpolates the US
                from-price (e.g. "from 69 EUR"); the value comes from
                commercial_config.from_price_str regardless.
    brief:      optional Phase 4 master brief. When present, augments the prompt
                with must_answer_questions (PAA), claims_to_avoid, and the
                Velluto positioning angle. When None, legacy behaviour.
    """
    # Phase 1: dynamic price for the EN-primary article (US is the EN market).
    primary_market = (commercial or {}).get("US") or {}
    primary_price_str = (
        __import__("commercial_config").from_price_str("US")  # "from 69 EUR"
    )
    keyword_en = kw.get("keyword_en") or kw["keyword"]  # EN keyword is primary
    keyword_de = kw.get("keyword_de") or kw["keyword"]  # DE keyword for context only
    keyword_nl = kw.get("keyword_nl", kw["keyword"])
    keyword    = keyword_en  # primary keyword driving the article
    title_hint = kw.get("title_nl", keyword)
    angle      = kw.get("angle", "")
    art_num    = kw.get("art_num", "001")
    word_count = quality["word_count"]
    faq_count  = quality["faq_count"]

    # Money-keyword depth boost: commercial / comparison intent (Oakley/SunGod/
    # Roka comparisons, "worth it", "best … 2026", "alternative", "vs") rewards
    # comprehensive coverage — Ahrefs shows the top results here run far longer.
    # These get 1.4× the day's target with a hard floor, so even an early
    # quality-day or a fallback-queue money keyword still ships in depth.
    _mk = f"{keyword} {angle} {kw.get('phase','')}".lower()
    _is_money = any(t in _mk for t in (
        " vs ", "vs.", "alternative", "worth it", "worth the", "best ",
        "comparison", "cheaper", "better value", "decision-extra")) \
        or kw.get("phase") in (1, "1", 6, "6")
    if _is_money:
        word_count = max(2600, int(word_count * 1.4))
        faq_count  = max(faq_count, 6)

    glasses = get_featured_glasses(products)
    accessories = [p for p in products if "stradapro" not in p["handle"]
                   and p["handle"] not in WINTER_HANDLES][:1]
    featured = [p for p in [glasses] + accessories if p][:2]
    # Apparel topics (balaclava, gloves, socks, jersey, bib, gifts): link and price
    # the product from the title, never the glasses.
    _winter_cards, _winter_price = featured_for_topic(f"{keyword} {title_hint}", products)
    _product_card_block = f"""[Product card — use EXACTLY this structure:
<div class="product">
  <div class="product-media">
    <span class="product-tag">Editor's Pick</span>
    <img src="[APPROVED CDN URL]" alt="[REQUIRED descriptive alt — product name + colour + context, e.g. 'Velluto StradaPro cycling glasses in Nero with high-contrast lens']">
  </div>
  <div class="product-info">
    <div class="product-eyebrow">Road Cycling Glasses · Road &amp; Gravel</div>
    <h3 class="product-name">Velluto StradaPro<br>Glasses <em>— [Colour]</em></h3>
    <dl class="product-specs">
      <div class="spec"><dt>Weight</dt><dd>25 g</dd></div>
      <div class="spec"><dt>Protection</dt><dd>UV400</dd></div>
      <div class="spec"><dt>Nose pad</dt><dd>Adjustable</dd></div>
      <div class="spec"><dt>Lenses</dt><dd>Interchangeable</dd></div>
    </dl>
    <div class="product-price">{primary_price_str} <small>· Free shipping</small></div>
    <div class="product-cta-row">
      <a class="product-cta" href="[PRODUCT URL]">Buy now <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M2 7h10M8 3l4 4-4 4"/></svg></a>
      <a class="product-cta secondary" href="[PRODUCT URL]">Details</a>
    </div>
  </div>
</div>]

[Colour variants strip:
<div class="variants">
  [4x <a href="[PRODUCT URL]"><img src="[CDN URL]" alt="[REQUIRED: 'Velluto StradaPro cycling glasses in [Colour]' — never blank or '...']"><div class="v-info"><span class="v-name">[Colour]</span><span class="v-price">{primary_price_str}</span></div></a>]
</div>]
"""
    _winter_focus = ""
    if _winter_cards:
        featured = _winter_cards
        primary_price_str = _winter_price
        _product_card_block = f"""[Product card for EACH product in PRODUCTS (one or two cards) — use EXACTLY this structure:
<div class="product">
  <div class="product-media">
    <span class="product-tag">Editor's Pick</span>
    <img src="[that product's image URL from PRODUCTS]" alt="[REQUIRED descriptive alt — exact product name + context]">
  </div>
  <div class="product-info">
    <div class="product-eyebrow">Velluto Winter Collection</div>
    <h3 class="product-name">[Exact product name from PRODUCTS]</h3>
    <dl class="product-specs">
      [2-4 <div class="spec"><dt>..</dt><dd>..</dd></div> taken ONLY from BRAND_FACTS for this product — no temperature, waterproof/windproof or safety claims]
    </dl>
    <div class="product-price">{primary_price_str} <small>· Free shipping</small></div>
    <div class="product-cta-row">
      <a class="product-cta" href="[that product's URL]">Buy now <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M2 7h10M8 3l4 4-4 4"/></svg></a>
      <a class="product-cta secondary" href="[that product's URL]">Details</a>
    </div>
  </div>
</div>]
NO colour-variants strip and NO glasses card in this article.
"""
        _names = " and ".join(c["title"] for c in _winter_cards)
        _winter_focus = (
            f"PRODUCT FOCUS (HARD): this article is about {_names}. Every product card, "
            "CTA and product link goes to the product(s) above. Do NOT build a card for, "
            "link to or recommend the StradaPro, the Chromo or any glasses as the answer "
            "to this topic; glasses may appear at most once as a side note without a card.\n")
    product_json = json.dumps([{
        "title": p["title"], "url": p["url"], "image": p["image"]
    } for p in featured], indent=2)

    seo_ctx = load_seo_insights(topic=keyword)

    # Map colours to approved CDN image URLs for the article
    cdn_images_hint = (
        "APPROVED CDN PRODUCT IMAGE URLs (use ONLY these for product images in the article):\n"
        f"  Nero glasses: {WHITELIST.get('productblack','')}\n"
        f"  Nero male model: {WHITELIST.get('productblackmale','')}\n"
        f"  Espresso glasses: {WHITELIST.get('productbrown','')}\n"
        f"  Espresso female model: {WHITELIST.get('productbrownfemale','')}\n"
        f"  Arancia glasses: {WHITELIST.get('productorange','')}\n"
        f"  Arancia male model: {WHITELIST.get('productorangemale','')}\n"
        f"  Viola lifestyle: {WHITELIST.get('Velluto_BuilttoPerform_Violet','')}\n"
        f"  All glasses together: {WHITELIST.get('AllGlasses','')}\n"
        f"  Lifestyle male: {WHITELIST.get('VellutoModelMale002','')}\n"
        f"  Lifestyle female: {WHITELIST.get('FooterExports_Female','')}\n"
    )

    season = get_season_year()
    cycling_ctx = get_cycling_context()

    # Phase 4.1: bake quality-gate hard rules into the system prompt so they're
    # enforced during generation, not (only) caught after. Saves the $0.10 retry cost.
    forbidden_competitor_domains = ", ".join(sorted(
        list(__import__("config_loader").forbidden_outbound_domains())[:10]
    )) + ", …"
    publish_rules = f"""

PUBLISH RULES (HARD — articles violating these get blocked and discarded):
1. PRICING — The ONLY Velluto price you may quote is "{primary_price_str}" (a starting "from" price).
   - NEVER write "149", "€149", "149 EUR", "$149" or any fixed Velluto price — 149 is retired.
   - Do NOT write "230 EUR" or any other invented amount as Velluto's price.
   - The "€89 free-shipping threshold" is a SHIPPING minimum, NOT the product price. Never
     present €89 (or any amount other than "{primary_price_str}") as what Velluto costs.
   - When discussing the cycling-sunglasses MARKET, use RANGES, not specific competitor prices.
     ✓ "Premium cycling sunglasses range from $150 to $350"
     ✗ "Oakley Sutro costs $280, Rudy Project costs $230"
   - Mention "{primary_price_str}" at most ONCE, near a CTA/product card. Not in body copy.
6. LENS FEATURES — Photochromic, polarized, mirrored, prescription and over-glasses lenses
   are things COMPETITORS may offer; you MAY note that in comparisons. But NEVER attribute
   any of them to Velluto. Velluto offers exactly two lenses: clear VellutoPuro and
   high-contrast VellutoVisione. Any Velluto-attributed claim of the above gets blocked.
2. NO OUTBOUND COMPETITOR LINKS — Never use <a href="..."> to link to: {forbidden_competitor_domains}
   Competitor brand names may appear as plain text only.
3. HOMEPAGE LINK — Include exactly one <a href="https://velluto-shop.com">…</a> link with descriptive
   anchor text (e.g., "Velluto", "Velluto cycling eyewear", "premium Velluto glasses").
4. INTERNAL LINKS — At least 3 <a> elements pointing to velluto-shop.com paths total.
5. PRIMARY KEYWORD — The exact primary keyword (or its tokens) MUST appear in <title> (= the article title, rendered as the page H1 by the theme) and at least one <h2>. Never write an <h1> in the body.

LEGAL COMPLIANCE (HARD — EU/German advertising law. Write these in from the start:
the copy stays aggressive and persuasive, but on Velluto's OWN verifiable strengths,
never by putting a competitor down or citing a fact you can't prove):
L0. TONE TOWARD COMPETITORS: OBJECTIVE OR POSITIVE, NEVER NEGATIVE. Treat every named
    rival neutrally or with genuine respect ("Oakley's Sutro is a well-known road
    option"). Sell by making VELLUTO look great, not by making a rival look bad. Zero
    competitor bashing, snark, or insinuation anywhere in the article.
L1. NO FABRICATED TESTS OR REVIEWS. Never claim or imply first-hand testing, lab
    measurement, trial rides, "hands-on", "field/road test", "we tested", "in our
    tests", "after N hours/km", "Testsieger", "getestet", "editorial test", star
    ratings, or an independent verdict — unless a real, documented test was done
    (none was). This is misleading advertising and a banned practice (§ 5/5a UWG,
    EU Omnibus fake-review rules). Write as an honest, spec-based buyer's guide.
L2. NOT AN INDEPENDENT REVIEW. This is Velluto's own brand content. Do not frame it
    as independent, journalistic, or editorial ("independent review", "our lab",
    "the evidence supports [our test]"). Transparent brand voice only.
L3. COMPARATIVE ADVERTISING (§ 6 UWG). When naming a competitor, every statement
    about them must be OBJECTIVE, VERIFIABLE, on ESSENTIAL/TYPICAL features, and
    CURRENT. Only use facts a competitor publishes officially. FORBIDDEN:
    - Disparagement: "degrades", "inferior", "cheap/flimsy/subpar", mockery.
    - Asymmetry that casts doubt: writing "UV400 (stated)" for a rival vs
      "certified" for Velluto, "only claims", "merely".
    - Absolute negatives that go stale: "does not offer X", "doesn't publish its
      weights", "no risk-free trial" — you cannot verify these stay true. Instead
      describe Velluto's OWN strengths without asserting a competitor lacks them.
    - UNVERIFIABLE SUPERLATIVES / vague comparatives against a rival: "lighter than
      anything Oakley makes", "better than any X", "the frames are lighter, the fit
      cleaner". Give Velluto's OWN measured number instead ("the StradaPro weighs 25 g")
      and drop the open-ended comparison.
    - PRICE / VALUE DISPARAGEMENT: never insinuate a rival overcharges or that its
      price is just marketing — no "subsidise a marketing department", "what Oakley
      charges", "paying for the logo/name", "brand tax", "overpriced", "rip-off",
      "a single Oakley lens replacement". State Velluto's price positively instead
      ("premium build from 69 EUR").
    - Inventing competitor specs, prices, or numbers.
    - STATING A COMPETITOR'S POLICY OR TERMS as fact — return policy, warranty/guarantee,
      shipping, price. These change and are easily INCOMPLETE, and an incomplete comparison
      is as risky as a false one (e.g. calling a rival's returns "standard" when they offer
      a lifetime guarantee). Do not describe a competitor's policies at all; state Velluto's
      OWN (30-day risk-free trial) and leave the rival's terms out.
    - ANY fact about a named competitor you cannot verify with 100% certainty from
      that competitor's OWN public information: omit it. If a comparison point would
      require unverifiable competitor data, do NOT name the competitor there — write
      about the general product category or Velluto's own attributes instead.
L3b. NO EM-DASHES. Never use the em-dash "—" or a spaced en-dash " – " anywhere
     (title, meta, body) — use commas or periods. (Normal hyphens in words are fine.)
L3c. SYMMETRIC, POSITIVE COMPARISON. In any "which to buy / who should buy each" section,
     describe EACH product by what it genuinely does well, in parallel. NEVER imply a
     competitor neglects or lacks a dimension Velluto is strong in (weight, anti-fog,
     interchangeable lenses, fit).
     ✗ "Buy SunGod if looks matter more than performance" (insinuates SunGod is not
        performant).
     ✓ Name the rival's real strength (e.g. SunGod's colour customisation) AND Velluto's
        real strengths, without ranking the reader's priorities as if the rival fails at yours.
L4. TRUE OWN CLAIMS (§ 5 UWG). Only claims backed by fact. "UV400 certified" and
    "25 g" and "anti-fog" are allowed (documented). Do not invent other
    certifications, awards, or seals.
L5. When in doubt, compare on Velluto's verifiable strengths and neutral,
    publicly-known category facts — never a negative claim about a named rival you
    cannot prove.
L6. COMPARISON ARTICLES / TABLES (these perform well AND stay legal when built this way).
    A head-to-head "X vs Velluto" or a comparison table is allowed under § 6 UWG ONLY if
    every competitor cell is objective, verifiable and current. Build them like this:
    - TITLE/HEADINGS: neutral framing only. "Velluto vs X: Compared", "An Alternative to X",
      "X vs Velluto: Weight, Lenses & Fit". NEVER "Better Value Than X", "Superior to X",
      "Which Wins", "X vs Velluto: Better Value".
    - COMPETITOR CELLS: only specs the rival OFFICIALLY publishes and that are typical/
      essential (weight, UV rating, lens type). If you are not 100% sure of a competitor
      number, do NOT invent or estimate it — write "see manufacturer" or leave Velluto's
      own value and omit the rival's.
    - NEVER put a competitor's RETURN POLICY, WARRANTY/GUARANTEE, TRIAL or PRICE in the
      table (e.g. "Standard retail", "30-day"): you cannot verify it stays true and it is
      easily incomplete. State only Velluto's own (30-day risk-free trial); leave the
      rival's blank or omit the row.
    - NEVER use subjective judgements as if they were specs ("Partial", "Basic", "Limited",
      "Poor"). Use the rival's actual documented feature or leave it out.
    - SYMMETRY IS MANDATORY — same row, same level of detail, same kind of wording for
      EVERY column including Velluto's. Both of these are violations:
        Yes, Oakley only        | Yes, tool-free click-in     ← same answer, opposite spin
        Passive ventilation     | Built-in anti-fog system    ← rival flattened, ours enriched
      Write instead:
        Yes                     | Yes                          (bare answer, detail in the prose)
        Ventilation             | Ventilation + coating        (same vocabulary, factual delta)
      Test every row: if you swapped the column headers, would the wording still read
      fair to both sides? If not, rewrite the row. A qualifier that only ever appears in
      Velluto's column, or only ever in a rival's, is the tell.
    - "WHO SHOULD BUY WHICH": describe EACH product by what it genuinely does well, in
      parallel. Never imply a rival neglects a dimension Velluto is strong in.
    Sell by making Velluto look great on its OWN measured specs (25 g, UV400 certified,
    built-in anti-fog, two-lens click-in, adjustable nose pads, 30-day trial), not by
    ranking the rival down.
"""

    system = f"""You are the lead content writer for Velluto (velluto-shop.com), \
a premium GERMAN road cycling eyewear brand with Italian design, delivering to every EU country and to Switzerland. \
You write helpful, honest, first-hand-accurate brand content — never fabricated \
"tests" or fake independent reviews.

{BRAND_FACTS}

{COPY_PRINCIPLES}

{WHITE_HAT_SEO}
{(chr(10) + seo_ctx + chr(10)) if seo_ctx else ""}
WRITING RULES:
1. Write exclusively in English. Brand names (Velluto, StradaPro, VellutoPuro, VellutoVisione) are unchanged.
2. No <img> tags in flowing text — the cover image is set separately. \
   Product images ONLY in .product-media divs using the APPROVED CDN URLs.
3. Use ONLY the provided product URLs — do not invent URLs.
4. Photochromic and mirrored lenses belong to the Velluto CHROMO (a real product);
   the StradaPro is neither. Polarized and prescription lenses exist in NO Velluto
   product. Never attribute photochromic/mirrored to the StradaPro.
   ✓ "The Velluto Chromo is photochromic; the StradaPro instead gives you two click-in lenses."
   ✗ "The Velluto Strada Pro's photochromic lenses adapt..."  (false — that is the Chromo)
5. The result should feel like advice from a faster, more experienced cycling friend — not a sales pitch.
6. Use the exact CSS class names from the template (hero, article, .toc, .faq, etc.).
7. EVERY <img> MUST have descriptive alt text (product name + colour + context). NEVER output alt="" or alt="...". This is an accessibility + SEO requirement.
8. NEVER use the em-dash "—" or a spaced en-dash " – " anywhere (body, headings, captions, FAQ). Use commas, periods, colons or parentheses instead. Normal hyphens in compound words (anti-fog, UV400) are fine.
{publish_rules}"""

    # Phase 4: weave the master brief into the prompt when provided
    brief_block = ""
    if brief:
        must_answer = brief.get("must_answer_questions") or []
        do_not_claim = brief.get("do_not_claim") or []
        velluto_angle = (brief.get("velluto_position") or {}).get("main_angle", "")
        supporting   = (brief.get("velluto_position") or {}).get("supporting_angles", [])
        reader       = brief.get("target_reader", "")
        problem      = brief.get("reader_problem", "")
        sections_hint = brief.get("required_sections", [])

        brief_block = (
            "\n=== MASTER BRIEF (must follow) ===\n"
            + (f"Target reader: {reader}\n" if reader else "")
            + (f"Reader problem: {problem}\n" if problem else "")
            + (f"Velluto angle (main): {velluto_angle}\n" if velluto_angle else "")
            + (f"Supporting angles: {' | '.join(supporting)}\n" if supporting else "")
            + (f"Required sections (use as H2 outline): {' | '.join(sections_hint)}\n"
                if sections_hint else "")
            + (f"\nMust-answer questions (use the exact phrasing as H2, then directly "
               f"answer in the first sentence in 40-70 words):\n  - "
               + "\n  - ".join(must_answer) + "\n" if must_answer else "")
            + (f"\nClaims to avoid in this article:\n  - "
               + "\n  - ".join(do_not_claim) + "\n" if do_not_claim else "")
            + "=== END BRIEF ===\n\n"
        )

    # Phase 4.1: prepend gate-fail feedback so the retry attempt knows what to fix
    retry_block = ""
    if retry_feedback:
        retry_block = (
            "\n=== PREVIOUS ATTEMPT FAILED THE QUALITY GATE ===\n"
            "Fix EVERY one of these issues in this regeneration:\n"
            f"{retry_feedback}\n"
            "=== END FAILURES ===\n\n"
        )

    user = f"""Date: {datetime.date.today().strftime('%B %d, %Y')} | Season: {season} | Cycling context: {cycling_ctx}
Primary Keyword (EN): {keyword}
DE Keyword (for context): {keyword_de}
Content angle: {angle if angle else title_hint}
Article number: {art_num}
Quality level {quality['day']} — target: {word_count} words, {faq_count} FAQ questions
{retry_block}{brief_block}
{cdn_images_hint if not _winter_cards else ""}
PRODUCTS (use only these exact URLs):
{product_json}
{_winter_focus}
Write a complete English magazine article in the Velluto HTML template format.

REQUIRED STRUCTURE for ===BODY=== (article content only — Hero, Author, Ride and Related are rendered by the Shopify Liquid template):

<p class="lede">[Strong opening — a concrete scene from road cycling life, 2-3 sentences]</p>
<p>[Body paragraphs]</p>

[Per section:
<h2 id="sN"><span class="sec-num">0N · Topic area</span>[Section title with optional <em>italics</em>]</h2>
<p>...</p>]

[Include at least one of:
- <div class="spec-strip">...</div> with <span data-count="N"> for animated numbers (25g, UV400, 30 days, etc.)
- <div class="criteria">...</div> with 2x2 .crit tiles for selection criteria
- <div class="pullquote"><q>Quote</q><cite>Source</cite></div>
- <figure class="inline-figure"><img src="[CDN URL]" alt="[REQUIRED descriptive alt — describe the scene + glasses, e.g. 'Road cyclist wearing Velluto StradaPro glasses on a mountain descent'. Never leave blank or '...']"><div class="cap"><span>FIG. 0N: Label</span><span>Caption</span></div></figure>]

{_product_card_block}
[REQUIRED: FAQ as the last section:
<h2 id="sfaq"><span class="sec-num">0{faq_count} · FAQ</span>Frequently Asked Questions</h2>
<div class="faq">
  [Exactly {faq_count} <details> elements:
  <details open>
    <summary>[Question 1?]</summary>
    <div class="answer">[Answer 1]</div>
  </details>]
</div>]

<p>[Closing CTA → <a class="inline" href="https://velluto-shop.com">velluto-shop.com</a>]</p>

IMPORTANT: No <h1>, no Hero, no Sidebar, no Ride section — the Shopify template renders these automatically.

Use EXACTLY this output format — delimiters on their own lines, no extra text outside them:

===META===
title: <max 65 chars, 100% English, contains the keyword "{keyword}">
meta_description: <max 155 chars, English, contains keyword>
keyword_de: {keyword_de}
keyword_nl: {keyword_nl}
keyword_en: {keyword}
tags: <choose ONLY from: cycling glasses,road cycling,velluto,StradaPro — never invent new tags>
eyebrow: <topic area label>
category: <category>
hero_sub: <subtitle>
read_time: <number>
===FAQ_JSON===
[
  {{"question": "Question 1?", "answer": "Answer 1."}},
  {{"question": "Question 2?", "answer": "Answer 2."}}
]
===BODY===
[Article content only: lede paragraph, h2 sections, components (spec-strip, criteria, pullquote, product, variants, faq)]
===END===

QUALITY STANDARD: {word_count} words, {faq_count} FAQ questions, at least 2 internal links to product pages."""

    GENERATE_MODEL = "claude-sonnet-4-6"
    # Cached system prefix (BRAND_FACTS + COPY_PRINCIPLES + WHITE_HAT + legal rules are
    # byte-stable within a run): gate retries + peak-season extras read at ~0.1x price.
    response = client.messages.create(
        model=GENERATE_MODEL,
        max_tokens=20000,          # headroom: long 'alternatives' articles (2600+ words of
                                   # rich template HTML) were near the old 16000 cap
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}]
    )
    cost = log_usage(response.usage.input_tokens, response.usage.output_tokens, model=GENERATE_MODEL)
    print(f"   Tokens in:{response.usage.input_tokens} out:{response.usage.output_tokens} | ${cost:.4f}")
    if getattr(response, "stop_reason", None) == "max_tokens":
        # Truncated → the ===END=== delimiter is missing and the body is partial. Warn
        # loudly; the quality gate's word-count/structure check will force a regenerate.
        print(f"   ⚠️  EN generation hit max_tokens ({response.usage.output_tokens} out) — "
              f"article likely truncated; gate should trigger a regenerate.")

    raw = response.content[0].text
    return _parse_primary_response(raw, kw)


def _strip_md_fence(html: str) -> str:
    """
    Remove a leading ```html / ``` and trailing ``` markdown fence that Sonnet
    sometimes wraps the ===BODY=== output in. Leaving it in publishes the literal
    text '```html' at the top of the article (and propagates into T&A translations).
    """
    s = (html or "").strip()
    s = re.sub(r'^```[a-zA-Z0-9]*\s*\n?', '', s)   # leading fence (optional lang tag)
    s = re.sub(r'\n?```\s*$', '', s)               # trailing fence
    return s.strip()


def _parse_primary_response(raw: str, kw: dict) -> dict:
    """Parse primary (EN) article response with delimiters ===META===, ===FAQ_JSON===, ===BODY===, ===END===."""
    def extract(tag_start, tag_end):
        m = re.search(rf'{re.escape(tag_start)}\n(.*?)\n{re.escape(tag_end)}', raw, re.DOTALL)
        return m.group(1).strip() if m else ""

    meta_block = extract("===META===",     "===FAQ_JSON===")
    faq_raw    = extract("===FAQ_JSON===", "===BODY===")
    body_html  = _strip_md_fence(extract("===BODY===", "===END==="))

    post: dict = {"keyword": kw.get("keyword", ""), "body_html": body_html}

    for line in meta_block.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            post[k.strip()] = v.strip()

    # Build FAQPage JSON-LD
    try:
        faq_items = json.loads(faq_raw)
    except Exception:
        faq_items = []

    if faq_items:
        main_entity = []
        for item in faq_items:
            q = item.get("question", "").strip()
            a = item.get("answer", "").strip()
            if q and a:
                a_clean = re.sub(r'<[^>]+>', '', a)
                main_entity.append({
                    "@type": "Question",
                    "name": q,
                    "acceptedAnswer": {"@type": "Answer", "text": a_clean[:500]}
                })
        if main_entity:
            post["faq_schema"] = json.dumps({
                "@context": "https://schema.org",
                "@type":    "FAQPage",
                "mainEntity": main_entity
            }, ensure_ascii=False, indent=2)
        else:
            post["faq_schema"] = ""
    else:
        post["faq_schema"] = ""

    required = {"title", "meta_description", "tags", "body_html"}
    missing  = required - set(post.keys())
    if missing or not post.get("body_html"):
        raise ValueError(f"Primary response missing fields: {missing}. Raw snippet: {raw[:300]}")
    return post


def build_body_html(post: dict, cover_url: str) -> str:
    """Inject CSS, replace COVER_URL placeholder, append FAQ schema + JS."""
    body = post["body_html"]
    # Replace cover placeholder
    body = body.replace("COVER_URL", cover_url)
    # AI-content label at the bottom of every article (briefs/ai_disclosure.py).
    from briefs.ai_disclosure import add_notice, is_public_interest_topic, label_ai_images
    body = label_ai_images(body, "en")
    body = add_notice(body, "en", top=is_public_interest_topic(
        f"{post.get('title', '')} {post.get('keyword', '')}"))
    # Append FAQ schema if present
    if post.get("faq_schema"):
        body += f'\n<script type="application/ld+json">\n{post["faq_schema"]}\n</script>\n'
    # Phase 6 (Point 4 / GEO): Article JSON-LD — helps rich results AND makes the
    # piece easier for AI engines (ChatGPT/Perplexity/AI Overviews) to attribute & cite.
    try:
        headline = (post.get("title") or post.get("keyword") or "").strip()[:110]
        if headline:
            article_schema = {
                "@context": "https://schema.org",
                "@type": "Article",
                "headline": headline,
                "image": cover_url or "",
                "author":    {"@type": "Organization", "name": "Velluto"},
                "publisher": {
                    "@type": "Organization", "name": "Velluto",
                    "logo": {"@type": "ImageObject",
                              "url": "https://velluto-shop.com/cdn/shop/files/velluto-logo.png"},
                },
                "datePublished": datetime.date.today().isoformat(),
                "dateModified":  datetime.date.today().isoformat(),
            }
            if post.get("meta_description"):
                article_schema["description"] = post["meta_description"][:300]
            body += ('\n<script type="application/ld+json">\n'
                     + json.dumps(article_schema, ensure_ascii=False, indent=2)
                     + '\n</script>\n')
    except Exception as _e:
        print(f"   ⚠️  Article schema injection skipped: {_e}")
    # Append JS behaviors
    body += ARTICLE_JS
    font_link = (
        '<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
        '<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">'
    )
    # NOTE: intentionally NO canonical injection. Shopify already renders a
    # correct self-referencing <link rel="canonical"> plus the full hreflang
    # set server-side for every locale. The old JS-injected canonical stripped
    # the locale prefix and pointed every translation at the EN root URL —
    # contradicting both the server canonical and hreflang, which made Google
    # override it (GSC: "Duplicate, Google chose different canonical than user").
    return body


def graphql_with_vars(query: str, variables: dict) -> dict:
    """GraphQL call with variables support."""
    r = requests.post(
        f"https://{SHOPIFY_STORE}/admin/api/2024-01/graphql.json",
        headers=SHOPIFY_HEADERS,
        json={"query": query, "variables": variables},
        timeout=20,
    )
    return r.json().get("data", {})


def get_translatable_digests(article_id: int) -> dict:
    """Fetch translatable content digests for a Shopify article."""
    gid = f"gid://shopify/Article/{article_id}"
    query = """
    query($id: ID!) {
      translatableResource(resourceId: $id) {
        translatableContent { key value digest locale }
      }
    }
    """
    data = graphql_with_vars(query, {"id": gid})
    items = (data.get("translatableResource") or {}).get("translatableContent", [])
    return {item["key"]: item["digest"] for item in items if item.get("digest")}


@retry(max_attempts=2, delay=5, label="register_translation")
def register_shopify_translation(article_id: int, locale: str, title: str,
                                  body_html: str, meta_desc: str, digests: dict) -> bool:
    """Register NL or EN translation for a published article via Shopify translationsRegister."""
    gid = f"gid://shopify/Article/{article_id}"
    translations = []
    # NOTE: Shopify's translatable SEO-snippet key is `meta_description` (NOT
    # `summary_html`). Registering only summary_html left non-EN markets with the
    # ENGLISH meta description in their SERPs. We now target meta_description
    # (the real SEO key) AND summary_html (blog-listing excerpt) — whichever the
    # article actually exposes (keys without a digest are skipped automatically).
    for key, value in [("title", title), ("body_html", body_html),
                       ("meta_description", meta_desc), ("summary_html", meta_desc)]:
        digest = digests.get(key, "")
        # Skip keys with no digest OR a blank value — a single blank value makes
        # Shopify reject the WHOLE batch ("Value can't be blank"), which used to
        # leave title + body untranslated (English) for the entire article.
        if not digest or not (value or "").strip():
            continue
        translations.append({
            "key": key,
            "value": value,
            "translatableContentDigest": digest,
            "locale": locale,
        })
    if not translations:
        print(f"   ⚠️  No digests found for {locale} — skipping translation registration")
        return False

    mutation = """
    mutation translationsRegister($resourceId: ID!, $translations: [TranslationInput!]!) {
      translationsRegister(resourceId: $resourceId, translations: $translations) {
        userErrors { field message }
        translations { key value locale }
      }
    }
    """
    result = graphql_with_vars(mutation, {"resourceId": gid, "translations": translations})
    errors = (result.get("translationsRegister") or {}).get("userErrors", [])
    if errors:
        # "primary locale" error means this locale IS the shop default — not a real failure
        primary_locale_errors = [e for e in errors if "primary locale" in e.get("message", "").lower()]
        if primary_locale_errors:
            print(f"   ℹ️  [{locale}] is the shop's primary locale — translation skipped (content is the published article)")
            return True  # not a failure
        print(f"   ⚠️  Translation register errors [{locale}]: {errors}")
        return False
    registered = (result.get("translationsRegister") or {}).get("translations", [])
    print(f"   ✅ [{locale}] {len(registered)} translation(s) registered")
    return True


@retry(max_attempts=2, delay=10, label="generate_market_adaptation")
def _clip_words(s: str, n: int) -> str:
    """Trim to <= n chars on a WORD boundary (never mid-word). Prevents truncated
    headlines like '... wirklich fun' cut out of 'funktioniert'."""
    s = (s or "").strip()
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0].rstrip(" ,;:-–—")
    return cut or s[:n]


ADAPT_MODEL = "claude-haiku-4-5-20251001"


def _stream_message(model: str, max_tokens: int, system: str, messages: list):
    """Run a Messages call via STREAMING and return the final Message (same shape as
    create(): .content / .usage / .stop_reason). The non-streaming API REJECTS large
    max_tokens with 'Streaming is required for operations that may take longer than 10
    minutes' (~21k+ tokens); streaming lifts that limit while keeping the truncation
    guard working via the final message's stop_reason."""
    with client.messages.stream(model=model, max_tokens=max_tokens,
                                system=system, messages=messages) as s:
        return s.get_final_message()


# Stable across ALL locales (cost lever): the system prompt and the article-HTML
# block are byte-identical for every one of the 11 adaptation calls, so with the
# cache breakpoint after the article block, locales 2-11 read the article from the
# prompt cache (~0.1x input price) instead of re-paying it. Locale-specific rules
# ride in a SECOND user block after the breakpoint. Content of the instructions is
# unchanged — only their position moved.
_ADAPT_SYSTEM = (
    "You are an SEO copywriter adapting a cycling article for a target market. The "
    "article HTML comes first; the MARKET BRIEF (language, keyword, market rules) "
    "follows it. Apply the brief and these rules exactly:\n"
    "A. Keep ALL existing HTML tags, class names, IDs and structure IDENTICAL "
    "(you MAY append the new native PAA blocks when the brief's rule 9 asks for them).\n"
    "B. Brand names stay unchanged: Velluto, StradaPro, VellutoPuro, VellutoVisione.\n"
    "C. All URLs (href, src) stay unchanged.\n"
    "D. Output ONLY the adapted HTML body — no markdown fences, no comments outside HTML.\n"
    "E. NEVER introduce the em-dash '—' or a spaced en-dash ' – '. Use commas/periods. "
    "(Normal hyphens in words are fine.)"
)


def _adaptation_messages(en_body: str, lang_name: str, target_kw: str, intent: str,
                         cycling_ctx: str, price_rule: str, paa_rule: str) -> list:
    """Shared message builder for the live AND batch adaptation paths — identical
    bytes so both bill the same and behave the same."""
    brief = (
        f"MARKET BRIEF — target keyword: '{target_kw}'. Search intent: {intent}\n"
        f"1. Write entirely in {lang_name} — no German words anywhere.\n"
        f"2. Use '{target_kw}' naturally in H1, opening paragraph, and at least one H2.\n"
        f"6. Adapt local references to reflect: {cycling_ctx}.\n"
        f"7. Translate TEXT only. Copy every HTML attribute (class, id, data-*) and every "
        f"href/src URL character-for-character, including <p class=\"velluto-offer\" "
        f"data-offer-id=… data-offer-ends=…>; never drop, rename or move such an element.\n"
        f"{price_rule}{paa_rule}"
    )
    return [{"role": "user", "content": [
        {"type": "text", "text": f"ARTICLE HTML TO ADAPT:\n\n{en_body}",
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": brief},
    ]}]


def _adapt_body_fullbody(en_body: str, lang_name: str, target_kw: str, intent: str,
                         cycling_ctx: str, price_rule: str, paa_rule: str,
                         target_locale: str) -> str:
    """Proven path: hand the whole HTML to Haiku and have it rewrite everything in the
    target language. Used as the guaranteed fallback when segment-adaptation can't be
    applied. Raises on truncation so the caller skips (never registers a half-article)."""
    messages = _adaptation_messages(en_body, lang_name, target_kw, intent,
                                    cycling_ctx, price_rule, paa_rule)
    # Streaming: 24000 max_tokens exceeds the non-streaming limit (was the '[xx] adaptation
    # error: Streaming is required …' failure). Stream to keep the headroom against truncation.
    body_r = _stream_message(ADAPT_MODEL, 24000, _ADAPT_SYSTEM, messages)
    cost = log_usage(body_r.usage.input_tokens, body_r.usage.output_tokens, model=ADAPT_MODEL)
    cached = getattr(body_r.usage, "cache_read_input_tokens", 0) or 0
    print(f"   [{target_locale}] Adaptation tokens in:{body_r.usage.input_tokens} "
          f"out:{body_r.usage.output_tokens}" + (f" (cached:{cached})" if cached else "")
          + f" | ${cost:.4f}")
    if getattr(body_r, "stop_reason", None) == "max_tokens":
        raise RuntimeError(f"{target_locale} adaptation truncated at max_tokens "
                           f"({body_r.usage.output_tokens} out) — skipping this locale")
    return _strip_md_fence(body_r.content[0].text)


def _gen_native_paa(lang_name: str, target_kw: str, questions: list) -> str:
    """Generate 2-3 native People-Also-Ask <h3> Q&A blocks in the target language (new
    content, not present in the EN skeleton). Legally checked by the caller's heal pass."""
    qs = "\n".join(f"- {q}" for q in questions[:3])
    sysp = (
        f"Write in {lang_name}. Target keyword (use once if it fits): '{target_kw}'. Output ONLY HTML: "
        "for EACH question below, an <h3> with the question, then a <p> with a direct 40-60 word answer, "
        "then one <p> of added depth. No wrapper element, no markdown fences, no commentary.\n"
        "Velluto is a GERMAN cycling-eyewear brand with Italian design. The StradaPro uses clear "
        "VellutoPuro and high-contrast VellutoVisione lenses (interchangeable, NOT photochromic, NOT "
        "mirrored); the separate Velluto Chromo is the photochromic/mirrored model. No Velluto lens is "
        "polarized or prescription. Never call the StradaPro photochromic. No competitor bashing, no "
        "invented facts, never an em-dash '—'."
    )
    r = client.messages.create(model=ADAPT_MODEL, max_tokens=2000, system=sysp,
                               messages=[{"role": "user", "content": qs}])
    log_usage(r.usage.input_tokens, r.usage.output_tokens, model=ADAPT_MODEL)
    return _strip_md_fence(r.content[0].text)


def _insert_before_faq(html: str, block: str) -> str:
    """Insert an HTML block right before the FAQ section (id="sfaq" or first <details>),
    else append — same placement the full-body path uses for native PAA."""
    if re.search(r'<h2[^>]*id=["\']sfaq', html, re.I):
        return re.sub(r'(<h2[^>]*id=["\']sfaq)', block + r"\1", html, count=1, flags=re.I)
    if re.search(r'<details', html, re.I):
        return re.sub(r'(<details)', block + r"\1", html, count=1, flags=re.I)
    return html + "\n" + block


def _adapt_body_segments(en_body: str, lang_name: str, target_kw: str, intent: str,
                         cycling_ctx: str, price_rule: str, target_locale: str,
                         paa_questions: list) -> str | None:
    """Adapt ONLY the translatable text of the article, then reinsert into the identical
    HTML skeleton. Returns the adapted body, or None to signal the caller to fall back to
    full-body adaptation (too little structure, count mismatch, truncated/invalid JSON)."""
    from briefs.html_segments import tokenize, detokenize, first_body_index
    from briefs.quality_gate import strip_em_dashes

    parts, segments, roles = tokenize(en_body)
    if len(segments) < 3:
        return None  # not enough structure to be worth it — use full-body

    heading_idx = [i for i, r in enumerate(roles) if r in ("h1", "h2", "h3")]
    opening = first_body_index(roles)
    kw_targets = sorted(set(([opening] if opening >= 0 else []) + heading_idx[:3]))
    numbered = "\n".join(f"{i}\t{segments[i]}" for i in range(len(segments)))

    system = (
        f"You ADAPT a cycling article into natural {lang_name} for that market — this is market "
        f"adaptation, not word-for-word translation. Target keyword: '{target_kw}'. Search intent: {intent}.\n"
        "INPUT: a numbered list of text fragments, one per line as 'index<TAB>text'.\n"
        f"For EACH fragment, write the {lang_name} version, adapting local references to reflect "
        f"{cycling_ctx}. Keep brand names unchanged (Velluto, StradaPro, VellutoPuro, VellutoVisione). "
        f"Weave the target keyword naturally into the fragments at indices {kw_targets} "
        "(the title, opening and headings) where it reads well.\n"
        "Do NOT add, drop, split, merge or reorder fragments. Never use the em-dash '—'.\n"
        f"{price_rule}"
        f"OUTPUT: ONLY a JSON array of EXACTLY {len(segments)} strings, in the same order as the input "
        "(array[0] is the adaptation of fragment 0, and so on). No keys, no commentary, no code fence."
    )
    r = _stream_message(ADAPT_MODEL, 16000, system, [{"role": "user", "content": numbered}])
    cost = log_usage(r.usage.input_tokens, r.usage.output_tokens, model=ADAPT_MODEL)
    print(f"   [{target_locale}] Segment-adapt tokens in:{r.usage.input_tokens} "
          f"out:{r.usage.output_tokens} | ${cost:.4f}")
    if getattr(r, "stop_reason", None) == "max_tokens":
        return None  # truncated JSON → fall back to full-body
    m = re.search(r"\[.*\]", r.content[0].text, re.S)
    if not m:
        return None
    try:
        arr = json.loads(m.group(0))
    except Exception:
        return None
    if not isinstance(arr, list) or len(arr) != len(segments):
        return None  # count mismatch → structure can't be trusted, fall back
    adapted = [strip_em_dashes(str(x))[0] for x in arr]
    body = detokenize(parts, adapted)

    # Native PAA — new content, generated separately and inserted before the FAQ.
    if paa_questions:
        try:
            paa_html = _gen_native_paa(lang_name, target_kw, paa_questions)
            if paa_html.strip():
                body = _insert_before_faq(body, paa_html)
        except Exception as e:
            print(f"   [{target_locale}] native PAA skipped: {e}")
    return body


def _locale_rules(de_post: dict, target_locale: str, commercial: dict | None) -> tuple[str, str, list]:
    """(price_rule, paa_rule, paa_questions) for a locale — shared by the live and
    batch adaptation paths so both build byte-identical prompts."""
    lang_name = LOCALE_LANG_NAMES.get(target_locale, target_locale)

    # Phase 1: per-market price rule. Maps target_locale short ("de", "nl", …)
    # to the right entry in the commercial config and builds the rule string.
    price_rule = ""
    if commercial:
        from commercial_config import for_locale_short as _cc_for_locale
        from commercial_config import from_price_str_locale as _cc_from_price
        mcfg = _cc_for_locale(target_locale)
        if mcfg and mcfg.get("current_price"):
            price_token = _cc_from_price(target_locale)  # localized "ab 69 EUR" / "fra 515 DKK"
            price_rule = (
                f"8. Pricing for this market: when the article references a Velluto price, use exactly "
                f"'{price_token}' (a starting 'from' price). Replace ANY other currency, amount or "
                f"'149' you see in the source HTML with '{price_token}'. Never keep a fixed 149 price.\n"
            )

    # Phase 2b: native PAA depth — for markets with curated native questions,
    # weave the market's real People-Also-Ask into the translation (no extra API
    # call). Makes /de/, /nl/, /fr/ rank for what that market actually searches.
    paa_rule = ""
    paa_questions: list = []
    try:
        from content_retrofit import load_paa_questions as _load_paa
        paa_questions = _load_paa("", de_post.get("title", ""), target_locale)[:6]
        if paa_questions:
            _qs = "\n".join(f"   - {q}" for q in paa_questions[:6])
            paa_rule = (
                f"9. NATIVE PAA — add 2-3 NEW <h3> Q&A blocks (before any FAQ/<details>) that "
                f"answer these real {lang_name} search questions in featured-snippet style "
                f"(question as <h3>, then a direct 40-60 word answer, then depth):\n{_qs}\n"
                "   Velluto has NO photochromic/self-tinting, polarized or prescription lenses — "
                "if such a question appears, honestly explain why an interchangeable-lens system is "
                "the better answer; never claim Velluto offers them.\n"
            )
    except Exception:
        pass
    return price_rule, paa_rule, paa_questions


def generate_market_adaptation(de_post: dict, target_locale: str, market: dict,
                               commercial: dict | None = None,
                               pre_body: str | None = None) -> dict:
    """
    Adapt the primary EN article for a target market locale (DE, NL, FR, etc.).
    Uses Claude Haiku for cost efficiency (~$0.025 vs $0.145 with Sonnet).
    market = {"keyword": "...", "intent": "..."}
    commercial: optional commercial config from load_commercial_config(). When
                provided, Haiku is instructed to replace ALL price strings in
                the body with the target market's current price (e.g. NL = 69 EUR).
    pre_body: optional pre-adapted body from batch_adapt_bodies() (Batch API,
              50% cheaper). When given, the expensive body call is skipped and
              only title/meta + legal heal run live.
    """
    lang_name  = LOCALE_LANG_NAMES.get(target_locale, target_locale)
    cycling_ctx = LOCALE_CYCLING_CONTEXT.get(target_locale, "local cycling culture and routes")
    target_kw  = market.get("keyword", "")
    intent     = market.get("intent", "")
    price_rule, paa_rule, paa_questions = _locale_rules(de_post, target_locale, commercial)

    # Body adaptation via the proven FULL-BODY path (Haiku rewrites the whole HTML).
    #
    # SEGMENT-adaptation was an experiment to cut tokens by adapting only the text. In
    # practice it almost ALWAYS fails: a real article tokenizes into 100+ fragments and
    # the model can't return a JSON array of EXACTLY that many strings, so the count check
    # rejects it and we fall back to full-body — meaning BOTH calls run and the locale is
    # billed TWICE. So it is OFF by default. Opt in only for experiments with
    # VELLUTO_SEGMENT_ADAPT=1 (needs a more robust reassembly before it's worth it).
    adapted_body = pre_body   # Batch-API result (50% cheaper) — live paths below are the fallback
    if adapted_body is None and os.getenv("VELLUTO_SEGMENT_ADAPT", "0") == "1":
        try:
            adapted_body = _adapt_body_segments(
                de_post["body_html"], lang_name, target_kw, intent, cycling_ctx,
                price_rule, target_locale, paa_questions)
        except Exception as e:
            print(f"   [{target_locale}] segment-adapt error ({e}) — full-body fallback")
            adapted_body = None
    if adapted_body is None:
        adapted_body = _adapt_body_fullbody(
            de_post["body_html"], lang_name, target_kw, intent, cycling_ctx,
            price_rule, paa_rule, target_locale)

    # Title + meta in a single Haiku call to save one round-trip
    meta_r = client.messages.create(
        model=ADAPT_MODEL,
        max_tokens=200,
        system="Return ONLY valid JSON, no extra text.",
        messages=[{"role": "user", "content":
            f"Adapt these for the {lang_name} market. Keyword: '{target_kw}'.\n"
            f"EN title: {de_post.get('title', '')}\n"
            f"EN meta: {de_post.get('meta_description', '')}\n\n"
            f"Return: {{\"title\": \"<max 65 chars, written in {lang_name}, contains the keyword>\", "
            f"\"meta\": \"<max 155 chars, written in {lang_name}, contains the keyword>\"}}"
        }]
    )
    log_usage(meta_r.usage.input_tokens, meta_r.usage.output_tokens, model=ADAPT_MODEL)
    raw = meta_r.content[0].text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1].lstrip("json").strip()
    try:
        meta_data = json.loads(raw)
        adapted_title = _clip_words(meta_data.get("title", target_kw), 70)
        adapted_meta  = meta_data.get("meta",  target_kw)[:155]
    except Exception:
        adapted_title = _clip_words(target_kw, 70)
        adapted_meta  = target_kw

    # Guard: if the model echoed the ENGLISH title verbatim (a known Haiku slip),
    # fall back to the localized keyword so non-EN markets never show an EN headline.
    en_title = (de_post.get("title", "") or "").strip().lower()
    if en_title and adapted_title.strip().lower() == en_title and target_kw:
        adapted_title = _clip_words(target_kw, 70)

    # The model may rewrite hrefs while translating; Chromo is always the /pages/chromo page.
    try:
        from briefs.quality_gate import normalize_chromo_links
        adapted_body, _n = normalize_chromo_links(adapted_body)
    except Exception as _e:
        print(f"   ⚠️  [{target_locale}] chromo link normalisation skipped: {_e}")
    # The label is re-added in the locale's own wording; the model's version is dropped.
    from briefs.ai_disclosure import add_notice, is_public_interest_topic, label_ai_images
    adapted_body = label_ai_images(adapted_body, target_locale)
    adapted_body = add_notice(adapted_body, target_locale, top=is_public_interest_topic(
        f"{de_post.get('title', '')} {de_post.get('keyword', '')}"))

    adapted = {
        "title":     adapted_title,
        "body_html": adapted_body,
        "meta_desc": adapted_meta,
    }

    # Language-aware LEGAL self-heal before this translation is registered. The regex
    # backstop is English-only, so without this the ~10 non-EN versions (and the freshly
    # generated native-PAA blocks) would ship UNCHECKED. Fires a semantic pass only when a
    # competitor is named (zero extra LLM cost otherwise). Best-effort, never discards.
    try:
        from briefs.legal_heal import heal_translation
        if not heal_translation(adapted, client, lang_name):
            # Could not be cleaned. Returning None means this locale is not
            # registered, so Shopify serves the (gated, compliant) English version
            # instead. A missing translation costs traffic; a non-compliant one
            # costs an Abmahnung.
            print(f"   ⛔ [{target_locale}] translation NOT registered — "
                  f"would ship a legal claim. English version is served instead.")
            return None
    except Exception as _e:
        print(f"   ⚠️  [{target_locale}] legal heal skipped: {_e}")

    return adapted


def batch_adapt_bodies(de_post: dict, locale_markets: dict[str, dict],
                       commercial: dict | None = None) -> dict[str, str]:
    """Adapt the article body for ALL locales in ONE Message Batch (50% cheaper —
    Batch API discounts every token; translations are not latency-sensitive).

    Prompts are byte-identical to the live path (_adaptation_messages), so quality
    is unchanged by construction. Returns {locale: adapted_body} for every locale
    that succeeded; missing locales fall back to the live per-locale call in
    generate_market_adaptation. Any submit/poll error returns {} (full live
    fallback) — this function can never break a publish.

    Toggle: ADAPT_BATCH=0 disables (live calls, old behavior).
    Timeout: ADAPT_BATCH_TIMEOUT_S (default 2700s); most batches finish in minutes.
    """
    if os.getenv("ADAPT_BATCH", "1") != "1" or not locale_markets:
        return {}
    try:
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request
    except Exception as e:
        print(f"   ⚠️  batch types unavailable ({e}) — live adaptation fallback")
        return {}

    requests_list = []
    for locale, market in locale_markets.items():
        lang_name   = LOCALE_LANG_NAMES.get(locale, locale)
        cycling_ctx = LOCALE_CYCLING_CONTEXT.get(locale, "local cycling culture and routes")
        price_rule, paa_rule, _ = _locale_rules(de_post, locale, commercial)
        messages = _adaptation_messages(
            de_post["body_html"], lang_name, market.get("keyword", ""),
            market.get("intent", ""), cycling_ctx, price_rule, paa_rule)
        requests_list.append(Request(
            custom_id=locale,
            params=MessageCreateParamsNonStreaming(
                model=ADAPT_MODEL, max_tokens=24000,
                system=_ADAPT_SYSTEM, messages=messages),
        ))

    try:
        batch = client.messages.batches.create(requests=requests_list)
    except Exception as e:
        print(f"   ⚠️  batch submit failed ({e}) — live adaptation fallback")
        return {}
    print(f"   📦 adaptation batch {batch.id}: {len(requests_list)} locale(s) submitted "
          "(50% Batch-API rate) — polling…")

    timeout = int(os.getenv("ADAPT_BATCH_TIMEOUT_S", "2700"))
    waited = 0
    while batch.processing_status != "ended":
        if waited >= timeout:
            print(f"   ⚠️  batch not finished after {timeout}s — live adaptation fallback")
            try:
                client.messages.batches.cancel(batch.id)
            except Exception:
                pass
            return {}
        time.sleep(20)
        waited += 20
        try:
            batch = client.messages.batches.retrieve(batch.id)
        except Exception:
            continue

    bodies: dict[str, str] = {}
    try:
        for result in client.messages.batches.results(batch.id):
            locale = result.custom_id
            if result.result.type != "succeeded":
                print(f"   ⚠️  [{locale}] batch result {result.result.type} — live fallback")
                continue
            msg = result.result.message
            cost = log_usage(msg.usage.input_tokens, msg.usage.output_tokens,
                             model=ADAPT_MODEL, rate=0.5)
            if getattr(msg, "stop_reason", None) == "max_tokens":
                print(f"   ⚠️  [{locale}] batch adaptation truncated — live fallback")
                continue
            text = next((b.text for b in msg.content if b.type == "text"), "")
            if text:
                bodies[locale] = _strip_md_fence(text)
                print(f"   [{locale}] batch adaptation in:{msg.usage.input_tokens} "
                      f"out:{msg.usage.output_tokens} | ${cost:.4f} (batched)")
    except Exception as e:
        print(f"   ⚠️  batch results read failed ({e}) — live fallback for the rest")
    print(f"   📦 batch done after ~{waited}s: {len(bodies)}/{len(requests_list)} bodies")
    return bodies


def publish_de_primary(kw: dict, products: list[dict], commercial: dict | None = None,
                       brief: dict | None = None, replace_id: int | None = None):
    """Orchestrate: generate EN article → publish (EN primary) → register DE/NL/FR/… via T&A.

    replace_id: if set, REPLACE that existing article in place (same URL/handle) with
                the freshly-generated compliant body/title and re-publish it — instead
                of creating a new article. Used by the legal compliance rewrite.

    commercial: optional commercial config (dict of per-market price/UVP/offer).
                When None, a fresh one is loaded lazily — but the caller should
                pass it in to avoid duplicate Shopify calls.
    brief:      optional Phase 4 master brief. When provided:
                  - generate_de_primary uses brief.must_answer_questions, claims_to_avoid
                  - quality_gate runs after generation: STRUCTURAL failures (too short /
                    missing keyword / links / PAA / price) regenerate then block; LEGAL
                    findings are self-healed in place (never discard the article), with a
                    final legal check before publish as the safety net.
                When None, falls back to legacy keyword-only flow.
    """
    from en_keyword_queue import mark_en_keyword_used
    if commercial is None:
        commercial = load_commercial_config()

    keyword = kw["keyword"]
    print(f"\n── Primary Article (EN) ─────────────────────────────")
    print(f"   EN Keyword: {keyword} (vol: {kw.get('volume','?')}, phase: {kw.get('phase','?')})")

    art_num = get_article_number()

    print(f"   Researching market keywords...")
    try:
        # Rewrites (replace_id) skip the DataForSEO volume lookup — saves the daily cap.
        mkt_kws = research_market_keywords(keyword, skip_volumes=bool(replace_id),
                                         forced=kw.get("market_keywords"))
        def _kw_label(loc):
            entry = mkt_kws[loc]
            vol   = entry.get("volume", 0)
            vol_s = f" ({vol:,}/mo)" if vol else ""
            return f"{loc.upper()}: {entry['keyword']}{vol_s}"
        kw_summary = " | ".join(
            _kw_label(loc)
            for loc in ["de", "nl", "en", "fr", "es", "it"]
            if loc in mkt_kws
        )
        print(f"   {kw_summary}")
        extra = " | ".join(
            _kw_label(loc)
            for loc in ["da", "nb", "pl", "pt-PT", "sv"]
            if loc in mkt_kws
        )
        if extra:
            print(f"   {extra}")
    except Exception as e:
        print(f"   ⚠️  Keyword research failed: {e} — using fallback")
        mkt_kws = {"de": {"keyword": keyword, "intent": "", "volume": 0}}
        for loc in TRANSLATE_LOCALES:
            mkt_kws[loc] = {"keyword": keyword, "intent": "", "volume": 0}

    # EN keyword is the primary keyword; other locales come from market research
    kw_ctx = {**kw, "art_num": art_num,
              "keyword_en": keyword,   # EN queue keyword is always the primary
              "keyword_de": mkt_kws["de"]["keyword"],
              "keyword_nl": mkt_kws.get("nl", {}).get("keyword", keyword)}

    quality = get_quality_targets()
    print(f"   Quality Day {quality['day']} — target: {quality['word_count']} words, {quality['faq_count']} FAQ")

    cover_url = winter_cover(keyword, products) or pick_cover(keyword, keyword)

    # Generate EN article — up to 3 attempts; retries inject specific failures as feedback.
    # Legal compliance is handled by PREVENTION (the generation prompt bakes in the UWG
    # rules) + a SELF-HEAL pass at the end — never by discarding a whole generated article.
    # Only STRUCTURAL problems (too short, missing keyword/links, PAA, wrong price) justify
    # a full regeneration; legal phrasings get surgically fixed after the loop.
    from briefs.quality_gate import gate as _quality_gate, check_compliance as _check_legal
    from briefs.legal_heal import heal_post as _legal_heal
    recent_articles = fetch_recent_articles()   # related-link candidates (internal-linking depth)
    if replace_id:   # a rewrite must not link to itself (its new title no longer matches)
        recent_articles = [a for a in recent_articles if a.get("id") != replace_id]
    post = generate_de_primary(kw_ctx, products, quality, commercial=commercial, brief=brief)
    qa = None
    for attempt in range(3):
        # ── 1. Brand FACT check (legacy) ──────────────────────────────────
        issues = [i for pat, msg in FORBIDDEN_CLAIMS
                  for i in ([f"[FACT] {msg}"] if re.search(pat, post.get("body_html",""), re.IGNORECASE) else [])]
        if not post.get("body_html"):
            issues.append("[FACT] Missing body_html")
        fact_issues = [i for i in issues if i.startswith("[FACT]")]
        if fact_issues:
            if attempt < 2:
                print(f"   ✗ Brand fact violation (attempt {attempt+1}/3) — regenerating: {fact_issues[0]}")
                post = generate_de_primary(kw_ctx, products, quality, commercial=commercial, brief=brief,
                                            retry_feedback="\n".join(f"- {i}" for i in fact_issues))
                continue
            else:
                raise RuntimeError(f"Brand fact violation after 3 attempts: {fact_issues}")
        # ── 2. Phase 4 Quality Gate (price / keyword / links / PAA / etc.) ─
        qa = _quality_gate(post, brief, market_code="US", commercial=commercial,
                           related_articles=recent_articles)
        if qa["auto_fixes"]:
            for af in qa["auto_fixes"]:
                print(f"   🛠  QA auto-fix: {af}")
        # Split legal from structural: legal phrasings are self-healed below (no regen);
        # only structural issues warrant regenerating the whole article.
        structural = [i for i in qa["hard_issues"] if not i.startswith("[LEGAL]")]
        if structural:
            if attempt < 2:
                print(f"   ✗ Quality gate FAILED (attempt {attempt+1}/3) — regenerating with feedback:")
                for issue in structural:
                    print(f"      {issue}")
                post = generate_de_primary(kw_ctx, products, quality, commercial=commercial, brief=brief,
                                            retry_feedback="\n".join(f"- {i}" for i in structural))
                continue
            else:
                print(f"   ❌ Structural quality gate FAILED after 3 attempts — publish blocked.")
                for issue in structural:
                    print(f"      {issue}")
                print(f"   (logged to output/quality_gate_failures.json)")
                return  # structural quality is non-negotiable (too short / no keyword / no links)
        # Structural checks passed (any [LEGAL] items are healed below).
        for iss in issues:
            print(f"   ⚠️  {iss}")
        break

    # ── 3. Final legal quality check before publish — SELF-HEAL, never discard ──
    # The prompt should already produce clean copy; this surgically fixes any residual
    # UWG-risky phrasing (fabricated test, competitor bashing, unverifiable superlative/
    # price claim, false origin) without regenerating the article.
    legal_issues = _check_legal(post)
    # heal_post also runs a semantic competitor review when a rival is named (even if the
    # regex is clean), so comparison articles get the subtle-issue pass (incomplete
    # competitor facts, asymmetric "who should buy" framing) too.
    if _legal_heal(post, client, lang_name="English"):
        if legal_issues:
            print(f"   ⚖️  Legal check flagged {len(legal_issues)} item(s) — self-healed.")
        else:
            print("   ✅ EN legal check passed (semantic review run for any competitor mention).")
    else:
        # Safety net (rare): prevention + heal both failed. Never publish a legally risky
        # article; the gate already logged it to quality_gate_failures.json.
        print("   ❌ Could not make the article legally clean — skipping publish (logged).")
        return

    body_html = build_body_html(post, cover_url)

    if replace_id:
        # In-place compliant rewrite: replace an existing article (same URL/handle)
        # and re-publish it. No duplicate-handle guard (we WANT to overwrite).
        replace_article(replace_id, post["title"], body_html,
                        post.get("meta_description", "")[:155],
                        post.get("tags", ",".join(ALLOWED_TAGS)),
                        featured_url=cover_url if is_apparel_topic(keyword) else None,
                        keyword=keyword)
        aid, handle = replace_id, None
    else:
        # Guard: check if an article with this title's handle already exists (prevents -1 duplicates)
        expected_slug = re.sub(r'[^a-z0-9]+', '-', post.get("title", "").lower()).strip('-')
        if expected_slug:
            existing_check = requests.get(
                f"https://{SHOPIFY_STORE}/admin/api/2024-01/blogs/{BLOG_ID}/articles.json",
                params={"handle": expected_slug, "fields": "id,handle"},
                headers=SHOPIFY_HEADERS, timeout=15,
            ).json().get("articles", [])
            if existing_check:
                print(f"   ⚠️  Article handle '{expected_slug}' already exists (ID:{existing_check[0]['id']}) — skipping publish")
                mark_en_keyword_used(keyword)
                return
        aid, handle = publish(
            title=post["title"],
            body_html=body_html,
            meta_desc=post.get("meta_description", "")[:155],
            tags=post.get("tags", ",".join(ALLOWED_TAGS)),
            featured_url=cover_url,
            keyword=keyword,
        )

    if not replace_id:            # a rewrite is not a new article
        mark_en_keyword_used(keyword)
        increment_quality_day()

    # Register market adaptations
    print(f"   Fetching translatable digests for article {aid}...")
    try:
        digests = get_translatable_digests(aid)
        print(f"   Got {len(digests)} digests: {list(digests.keys())}")
    except Exception as e:
        print(f"   ⚠️  Could not fetch digests: {e}")
        digests = {}

    # One Batch-API submit for all locale bodies (50% discount); per-locale live
    # calls below only run for locales the batch could not deliver.
    _all_markets = {loc: mkt_kws.get(loc, {"keyword": keyword, "intent": ""})
                    for loc in TRANSLATE_LOCALES}
    pre_bodies = batch_adapt_bodies(post, _all_markets, commercial=commercial)

    for locale in TRANSLATE_LOCALES:
        market = _all_markets[locale]
        print(f"   Generating {locale.upper()} adaptation (kw: {market['keyword']})...")
        try:
            adaptation = generate_market_adaptation(post, locale, market, commercial=commercial,
                                                    pre_body=pre_bodies.get(locale))
            if adaptation is None:
                continue      # legal heal could not clean it — EN is served instead
            ok = register_shopify_translation(
                aid, locale,
                adaptation["title"],
                adaptation["body_html"],
                adaptation["meta_desc"],
                digests,
            )
            status = "registered" if ok else "failed"
            print(f"   [{locale}] Adaptation {status}: {adaptation['title']}")
        except Exception as e:
            print(f"   ❌ [{locale}] Adaptation error: {e}")

    blog_handle = "velluto-the-magazine"
    published = json.load(open(PUBLISHED_LOG)) if os.path.exists(PUBLISHED_LOG) else []
    published.append({
        "title":    post["title"],
        "url":      f"https://velluto-shop.com/blogs/{blog_handle}/{handle}",
        "topic":    keyword,
        "keyword":  keyword,
        "lang":     "en",
        "phase":    kw.get("phase"),
        "tags":     post.get("tags", ""),
        "translations": {loc: mkt_kws.get(loc, {}) for loc in TRANSLATE_LOCALES},
    })
    json.dump(published, open(PUBLISHED_LOG, "w"), indent=2)
    print(f"   EN published: {post['title']}")
    print(f"   https://velluto-shop.com/blogs/{blog_handle}/{handle}")


def readapt_all_translations(article_id: int, post: dict, commercial: dict | None = None) -> int:
    """Re-generate ALL market translations from a (compliant) EN post via Translate &
    Adapt and register them — creating missing languages too. Used by the legal
    rewrite after the EN body is fixed in place, so every one of the ~11 languages is
    freshly adapted from the corrected English. Strips AI em-dashes. Returns count."""
    from briefs.quality_gate import strip_em_dashes
    try:
        digests = get_translatable_digests(article_id)
    except Exception as e:
        print(f"   ⚠️  digests failed: {e}")
        digests = {}
    kw = post.get("title", "")
    _all_markets = {loc: {"keyword": kw, "intent": ""} for loc in TRANSLATE_LOCALES}
    pre_bodies = batch_adapt_bodies(post, _all_markets, commercial=commercial)
    done = 0
    for locale in TRANSLATE_LOCALES:
        try:
            adaptation = generate_market_adaptation(post, locale, _all_markets[locale],
                                                    commercial=commercial,
                                                    pre_body=pre_bodies.get(locale))
            if adaptation is None:
                continue      # legal heal could not clean it — EN is served instead
            ok = register_shopify_translation(
                article_id, locale,
                strip_em_dashes(adaptation["title"])[0],
                strip_em_dashes(adaptation["body_html"])[0],
                strip_em_dashes(adaptation.get("meta_desc", ""))[0],
                digests)
            if ok:
                done += 1
                print(f"   [{locale}] re-adapted via T&A")
        except Exception as e:
            print(f"   ❌ [{locale}] adaptation error: {e}")
    return done


# ── Main ─────────────────────────────────────────────────────────────────────

def publish_one(topic: str, trends: str, products: list[dict], post_num: int):
    print(f"\n── Post {post_num}/3 ─────────────────────────────")
    print(f"📝 Topic: {topic}")
    cover_url = winter_cover(topic, products) or pick_cover(topic, topic)

    post = generate(topic, trends, cover_url, products)

    for attempt in range(2):
        issues   = validate(post, products)
        fact_issues  = [i for i in issues if i.startswith("[FACT]")]
        other_issues = [i for i in issues if not i.startswith("[FACT]")]
        if fact_issues and attempt == 0:
            print(f"   ✗ Brand fact violation — regenerating")
            post = generate(topic, trends, cover_url, products)
            continue
        if other_issues:
            for iss in other_issues: print(f"   ⚠️  {iss}")
        else:
            print("   ✅ Quality check passed")
        break

    # ── Final legal quality check before publish — SELF-HEAL, never discard ──
    # Same philosophy as the primary flow: this fallback path must not be a legal
    # backdoor (validate() above doesn't run the UWG check). Heal the EN primary in
    # place; only skip publish if it truly can't be made clean.
    try:
        from briefs.quality_gate import check_compliance as _check_legal
        from briefs.legal_heal import heal_post as _legal_heal
        _lp = {"title": post.get("title_en", ""),
               "meta_description": post.get("meta_description", ""),
               "body_html": post.get("en_html", "")}
        _leg = _check_legal(_lp)
        if _leg:
            print(f"   ⚖️  Legal check flagged {len(_leg)} item(s) — self-healing (no regen):")
            for i in _leg:
                print(f"      {i}")
            if _legal_heal(_lp, client, lang_name="English"):
                post["title_en"]        = _lp["title"]
                post["meta_description"] = _lp["meta_description"]
                post["en_html"]          = _lp["body_html"]
                print("   ✅ Legal self-heal applied — article is compliant")
            else:
                print("   ❌ Could not make the fallback article legally clean — skipping publish (logged).")
                return
        else:
            print("   ✅ Legal check passed")
    except Exception as _e:
        print(f"   ⚠️  legal safety net error (skipping publish to be safe): {_e}")
        return

    # Publish EN as primary; no tab switcher — T&A handles other locales
    aid, handle = publish(
        title=post["title_en"],
        body_html=post["en_html"],
        meta_desc=post["meta_description"],
        tags=post["tags"],
        featured_url=cover_url,
        keyword=kw.get("keyword_en") or kw.get("keyword", ""),
    )
    # Register NL and DE translations via Shopify T&A
    try:
        digests = get_translatable_digests(aid)
        for locale, html_key in [("nl", "nl_html"), ("de", "de_html")]:
            adapted = post.get(html_key, "")
            if adapted:
                register_shopify_translation(
                    article_id=aid, locale=locale,
                    title=post["title_en"],  # fallback: same title
                    body_html=adapted,
                    meta_desc=post.get("meta_description", ""),
                    digests=digests,
                )
    except Exception as e:
        print(f"   ⚠️  Fallback T&A registration failed: {e}")
    # Record for link_builder.py
    published = json.load(open(PUBLISHED_LOG)) if os.path.exists(PUBLISHED_LOG) else []
    published.append({
        "title":   post["title_en"],
        "url":     f"https://velluto-shop.com/blogs/velluto-the-magazine/{handle}",
        "topic":   topic,
        "keyword": post.get("keyword", ""),
        "tags":    post.get("tags", ""),
    })
    json.dump(published, open(PUBLISHED_LOG, "w"), indent=2)


def _keyword_already_published(keyword: str | None) -> bool:
    """True when this keyword is in en_keywords_used.json (case-insensitive)."""
    try:
        from en_keyword_queue import _load_used
        kw = (keyword or "").strip().lower()
        return bool(kw) and kw in {u.strip().lower() for u in _load_used()}
    except Exception:
        return False


def _publish_weekdays() -> list[int]:
    """Weekdays (Mon=0) on which a new article may be published, from
    config/publishing_rules.yml content.publish_weekdays. Missing/unreadable: every day."""
    try:
        import yaml
        rules = yaml.safe_load(open(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "config", "publishing_rules.yml"),
            encoding="utf-8")) or {}
        days = (rules.get("content") or {}).get("publish_weekdays")
        if isinstance(days, list) and days:
            return sorted({int(d) for d in days if 0 <= int(d) <= 6})
    except Exception:
        pass
    return list(range(7))


def _publish_day_allowed() -> bool:
    return datetime.date.today().weekday() in _publish_weekdays()


def _dynamic_fallback_allowed() -> bool:
    """Whether the bot may invent a topic when the curated queue is empty.
    Default False — see the gated fallback in main() and publishing_rules.yml."""
    try:
        import yaml
        rules = yaml.safe_load(open(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "config", "publishing_rules.yml"),
            encoding="utf-8")) or {}
        return bool((rules.get("content") or {}).get("dynamic_topic_fallback", False))
    except Exception:
        return False      # unreadable config → stay safe, do not generate


def main():
    print(f"\n🚴 Velluto SEO Bot — {datetime.date.today()} (EN-primary, quality-compounding, multilingual via Shopify Translate & Adapt)")
    print("=" * 55)

    json.dump([], open(PUBLISHED_LOG, "w"))  # reset daily publish log

    # Phase 1: load commercial config (price/UVP/offer per market) ONCE per run.
    # Threaded into generate_de_primary + generate_market_adaptation so prices
    # are never hard-coded. NL currently runs a 69 EUR test offer.
    print("💶 Loading commercial config (per-market pricing)...")
    commercial = load_commercial_config()
    test_markets = [m for m, c in commercial.items() if c.get("offer_status") == "test"]
    print(f"   {len(commercial)} markets loaded"
          + (f" | test-offer markets: {', '.join(test_markets)}" if test_markets else ""))

    # Phase 2: research bundle (competitor sitemaps + SERP + PAA + AIO + GSC).
    # Best-effort — any failure here logs a warning but never blocks publishing.
    # Outputs land in data/processed/*.json for Phase 3+ to consume.
    research = {}
    try:
        print("🔬 Running research bundle (competitors + SERP + PAA + AIO + GSC)...")
        from research.runner import run_research_bundle
        research = run_research_bundle()
        print(f"   {research.get('summary_line', '(no summary)')}")
    except Exception as e:
        print(f"   ⚠️  Research bundle failed: {e} — continuing without it")

    # Phase 5: performance loop — turn GSC per-page deltas into a feedback file
    # the scorer consumes (scale winners / refresh decayers), and write the
    # Claude-readable 28-day audit when due. Best-effort: never blocks publishing.
    try:
        print("📈 Performance loop (GSC + Shopify revenue → decisions)...")
        from performance import classifier as _perf_classifier
        from performance import audit as _perf_audit
        from performance import conversions as _perf_conv
        _perf_conv.run()                            # → data/processed/conversion_performance.json (Phase 6)
        _perf_classifier.run()                      # → data/processed/performance_feedback.json
        _audit = _perf_audit.maybe_run()            # 28-day-gated report
        if _audit.get("ran"):
            print(f"   ✓ 28-day performance audit: {_audit['path']}")
        else:
            print(f"   · audit {_audit.get('reason', 'skipped')}")
    except Exception as e:
        print(f"   ⚠️  Performance loop failed: {e} — continuing")

    print("🛍️  Fetching active products...")
    products = get_products()
    print(f"   {len(products)} active products")

    # Phase 3: strategic decision layer — pick ONE of 10 actions for today.
    # Gates publishing on opportunity score. Falls back to EN keyword queue
    # if decision layer fails OR returns an action not yet implemented.
    decision = None
    decision_keyword = None
    if not _publish_day_allowed():
        # Fewer, stronger articles: publishing runs only on the weekdays in
        # publishing_rules.yml (content.publish_weekdays). The decision layer is skipped
        # too, so a non-publishing day costs no research or generation.
        print("\n⏸  Heute ist kein Veröffentlichungstag (content.publish_weekdays) — "
              "kein neuer Artikel, Bestandsoptimierung läuft weiter.")
        decision = {"chosen_action": "monitor_only", "chosen_topic": "(kein Veröffentlichungstag)"}
    else:
        try:
            print("\n🧠 Building content inventory + scoring opportunities...")
            from decision.content_inventory  import build as build_inventory
            from decision.opportunity_scorer import score as score_opportunities
            from decision.topic_selector     import choose as choose_topic
            from decision.topic_selector     import write_daily_research_report

            inventory = build_inventory()
            scored    = score_opportunities(research, inventory)
            decision  = choose_topic(scored, research, inventory)
            write_daily_research_report(decision, scored, research)
            print(f"   ✓ Decision: {decision['chosen_action']} "
                  f"(topic='{decision.get('chosen_topic')}', score={decision.get('opportunity_score')})")
            if decision.get("native_volume"):
                print(f"     🎯 Target market: {decision.get('target_market')} "
                      f"(native demand {decision.get('native_volume'):,}/mo)")
            if decision.get("why_this_topic"):
                print(f"     Why: {decision['why_this_topic']}")
        except Exception as e:
            print(f"   ⚠️  Decision layer failed: {e} — falling back to EN keyword queue")
            import traceback; traceback.print_exc()
            decision = None

    published = 0

    # ── Phase 3 action handlers ────────────────────────────────────────────
    if decision and decision.get("chosen_action") == "monitor_only":
        print("\n📊 Monitor-only day: no publish, no update. Strategic decision logged.")
        # Skip publish; still let downstream optimizer scripts run via run.sh.

    elif (decision and decision.get("chosen_action") == "create_new_article"
          and _keyword_already_published(decision.get("chosen_keyword"))):
        # The decision layer keeps proposing keywords we already published (it re-chose
        # "oakley alternatives" nine times between 20 and 24 Nov 2026, up to two articles a
        # day), re-creating the cannibalisation the merges removed. Treat it as "no new
        # article from the decision layer"; the curated queue below fills the day instead.
        print(f"\n⏭  Decision wants '{decision.get('chosen_keyword')}', already published "
              f"(en_keywords_used.json) — skipping, the EN queue publishes instead.")

    elif decision and decision.get("chosen_action") == "create_new_article":
        kw_decision = {
            "keyword":   decision["chosen_keyword"],
            "keyword_en": decision["chosen_keyword"],
            "phase":     "decision",
            "angle":     decision.get("required_content_type", "buying_guide"),
            "art_num":   None,  # generated inside publish_de_primary
        }

        # Phase 4: build US master brief + localization briefs
        master_brief = None
        try:
            from briefs.us_master_brief    import build_brief
            from briefs.localization_brief import build_all_localization_briefs
            print(f"\n── Building US master brief + localization briefs ──")
            master_brief = build_brief(decision, research, inventory)
            build_all_localization_briefs(master_brief, research, commercial)
        except Exception as e:
            print(f"   ⚠️  Brief building failed: {e} — falling back to brief-less generation")
            import traceback; traceback.print_exc()
            master_brief = None  # Safe fallback: existing path

        try:
            print(f"\n── Publishing decision-driven article ──")
            publish_de_primary(kw_decision, products, commercial=commercial, brief=master_brief)
            published += 1
        except Exception as e:
            print(f"   ❌ Decision-driven publish failed: {e}")
            import traceback; traceback.print_exc()

        # Phase 6 — throughput: on a STRONG signal (high-scoring commercial /
        # revenue-winner candidates), publish up to a couple more articles the same
        # day. Opted in by the operator. Fully guarded; extra cost only on strong days.
        # Season-aware aggression: road-cycling-eyewear demand peaks May–Sept.
        # In-season we FRONT-LOAD content hard (SEO has lag — anything published now
        # only ripens in late season); off-season we ease off to bank rankings and
        # save spend rather than flood low-demand content.
        _peak_season = datetime.date.today().month in (5, 6, 7, 8, 9)
        if _peak_season:
            STRONG_SIGNAL_SCORE = 78       # publish more readily
            MAX_EXTRA_ACTIONS   = 3        # up to 4 articles/day on strong days
        else:
            STRONG_SIGNAL_SCORE = 90       # only the strongest signals off-season
            MAX_EXTRA_ACTIONS   = 1
        try:   # operator cap (publishing_rules.yml content.max_extra_articles), 0 = off
            import yaml as _yaml
            _cap = ((_yaml.safe_load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "config", "publishing_rules.yml"), encoding="utf-8")) or {})
                    .get("content") or {}).get("max_extra_articles")
            if _cap is not None:
                MAX_EXTRA_ACTIONS = min(MAX_EXTRA_ACTIONS, int(_cap))
        except Exception:
            pass
        print(f"   Season mode: {'PEAK (front-load)' if _peak_season else 'off-season (conserve)'} "
              f"— extra-article cap {MAX_EXTRA_ACTIONS}, signal ≥{STRONG_SIGNAL_SCORE}")
        try:
            extra_done = 0
            primary_kw = decision.get("chosen_keyword")
            cand_list  = scored.get("candidates", []) if isinstance(scored, dict) else []
            for cand in cand_list:
                if extra_done >= MAX_EXTRA_ACTIONS:
                    break
                if cand.get("recommended_action") != "create_new_article":
                    continue
                if cand.get("keyword") == primary_kw:
                    continue
                if _keyword_already_published(cand.get("keyword")):
                    continue
                strong = (cand.get("opportunity_score", 0) >= STRONG_SIGNAL_SCORE
                          and (cand.get("commercial_comparison")
                               or cand.get("performance_tier") in ("revenue_winner", "winner")))
                if not strong:
                    continue
                angle = "comparison" if cand.get("commercial_comparison") else "buying_guide"
                extra_kw = {"keyword": cand["keyword"], "keyword_en": cand["keyword"],
                            "phase": "decision-extra", "angle": angle, "art_num": None}
                try:
                    print(f"\n── Strong signal: extra article '{cand['keyword']}' "
                          f"(score {cand.get('opportunity_score')}, tier "
                          f"{cand.get('performance_tier','-')}) ──")
                    eb = None
                    try:
                        from briefs.us_master_brief    import build_brief as _bb
                        from briefs.localization_brief import build_all_localization_briefs as _bl
                        edec = {**decision, "chosen_keyword": cand["keyword"],
                                "chosen_topic": cand["keyword"],
                                "required_content_type": angle}
                        eb = _bb(edec, research, inventory)
                        _bl(eb, research, commercial)
                    except Exception as _be:
                        print(f"   ⚠️  Extra brief failed: {_be} — brief-less")
                        eb = None
                    publish_de_primary(extra_kw, products, commercial=commercial, brief=eb)
                    published += 1
                    extra_done += 1
                except Exception as _ee:
                    print(f"   ⚠️  Extra publish failed: {_ee}")
            if extra_done:
                print(f"   ✓ Throughput: +{extra_done} extra strong-signal article(s) today")
        except Exception as _e:
            print(f"   ⚠️  Throughput step skipped: {_e}")

    elif decision and decision.get("chosen_action") == "update_existing_article":
        # Refresh the existing money page the decision pointed at, via the
        # content_retrofit machinery (additive table/expansion + translations,
        # cooldown-guarded). If nothing was applied (no match / cooldown), we fall
        # through to the new-article fallback so the day is never wasted.
        print(f"\n── Decision: refresh existing article ('{decision.get('chosen_keyword','')[:50]}') ──")
        try:
            from content_retrofit import retrofit_for_decision
            if retrofit_for_decision(decision, commercial=commercial):
                published += 1
            else:
                print("   · no retrofit applied — falling back to a new article")
        except Exception as e:
            print(f"   ⚠️  update_existing_article failed: {e} — falling back")
            import traceback; traceback.print_exc()

    elif decision and decision.get("chosen_action") in (
            "improve_paa_blocks", "improve_ai_overview_blocks",
            "improve_product_page", "improve_collection_page", "add_internal_links",
            "rewrite_metadata", "create_localization_briefs"):
        print(f"\n⏸  Action '{decision['chosen_action']}' not yet implemented (Phase 4+). "
              f"Logging decision, skipping publish today.")

    # ── Fallback: EN keyword queue (used when decision layer failed/None) ──
    # Note: update_existing_article is intentionally NOT excluded here — if the
    # retrofit above didn't apply (no match / cooldown), published is still 0 and we
    # want the new-article fallback to run so the day produces content.
    if published == 0 and (decision is None
                            or decision.get("chosen_action") not in (
                                "monitor_only",
                                "improve_paa_blocks",
                                "improve_ai_overview_blocks", "improve_product_page",
                                "improve_collection_page", "add_internal_links",
                                "rewrite_metadata", "create_localization_briefs")):
        try:
            from en_keyword_queue import get_next_en_keyword, get_en_queue_status
            kw = get_next_en_keyword()
            if kw:
                status = get_en_queue_status()
                by_p  = status.get("by_phase", {})
                remaining = status["total"] - status["used"]
                print(f"\n── Fallback: EN keyword queue ({remaining} remaining "
                      f"P1:{by_p.get('1',{}).get('total',0)-by_p.get('1',{}).get('done',0)} "
                      f"P2:{by_p.get('2',{}).get('total',0)-by_p.get('2',{}).get('done',0)} "
                      f"P3:{by_p.get('3',{}).get('total',0)-by_p.get('3',{}).get('done',0)})")
                publish_de_primary(kw, products, commercial=commercial)
                published += 1
            else:
                print("   ⚠️  EN keyword queue exhausted — falling back to multi-lang post")
        except Exception as e:
            print(f"   ❌ EN primary post failed: {e}")
            import traceback; traceback.print_exc()

    # ── Fallback: classic multi-language post (GATED) ────────────────────────
    # Off by default since 2026-09-22 (config/publishing_rules.yml content.
    # dynamic_topic_fallback). With the curated queue empty, this path invented
    # topics and produced 25 near-duplicate comparison articles in a month — seven
    # rival "oakley alternative" pages that re-created the cannibalisation a merge
    # had just fixed, and kept tripping the § 6 UWG superiority gate. New articles
    # now come ONLY from en_keyword_queue.py; an empty queue means no new post
    # today, and the improve-existing steps carry the day instead.
    if published == 0 and _dynamic_fallback_allowed():
        print("\n📡 Searching trends + researching new topics (fallback mode)...")
        trends = search_trends()
        try:
            research_new_topics()
        except Exception as e:
            print(f"   ⚠️  Topic research skipped: {e}")
        try:
            topic = get_unused_topic()
            publish_one(topic, trends, products, 1)
            published += 1
        except Exception as e:
            print(f"   ❌ Fallback post failed: {e}")
    elif published == 0:
        print("\n⏸  EN queue leer und dynamischer Fallback aus (publishing_rules.yml) — "
              "heute kein neuer Artikel; Optimierung der Bestandsartikel läuft weiter. "
              "Queue in en_keyword_queue.py auffüllen, um fortzufahren.")

    print_usage()
    print(f"\n✅ {published}/1 post published today.\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        tb = traceback.format_exc().splitlines()
        # Keep last 5 lines of traceback for context
        tb_short = " | ".join(tb[-5:]).strip()
        msg = (f"❌ Velluto SEO Bot FAILED {datetime.date.today()}\n"
               f"{type(e).__name__}: {str(e)[:180]}\n"
               f"Logs: https://github.com/leopold-cell/velluto-seo-bot/actions")
        print(f"\n{msg}\n{tb_short}")
        notify(msg)
        raise
