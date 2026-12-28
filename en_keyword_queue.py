"""
EN Keyword Queue for Velluto SEO Bot
=====================================
Primary keyword source for the English magazine articles.
Keywords are pre-filtered to match Velluto's actual product range.

Volumes are estimates — update with real Ahrefs/GSC data when available.
To refresh the queue, add new entries to EN_KEYWORDS below and run the bot.
"""

import json
import os
import re

# ── Incompatibility filter ────────────────────────────────────────────────────
# Keywords matching any of these patterns cannot be served by Velluto's
# current product range and are excluded from the queue.
# Photochromic, self-tinting, transition and mirrored keywords USED to be
# incompatible — until the Velluto Chromo launched (Oct 2026), which is exactly
# those things. They are now servable (by the Chromo) and must reach the queue so
# the bot can finally write the photochromic content the market keeps searching
# for. Polarized, prescription, over-glasses, varifocal etc. remain incompatible —
# no Velluto product offers them.
INCOMPATIBLE_PATTERNS = [
    r'polariz',                # No polarized lenses (Chromo is photochromic, not polarized)
    r'polarised',
    r'prescription',           # No prescription option
    r'rx\s+cycling',
    r'\brx\b',                 # Rx abbreviation
    r'corrective\s+lens',
    r'optical\s+insert',       # Prescription insert clips
    r'over.{0,5}glass',        # "over glasses" / "over-glasses"
    r'clip.?on',               # Clip-on lens systems
    r'fit.?over',              # "fit over" glasses
    r'fits?\s+over',
    r'over\s+spectacles',
    r'progressive',            # Progressive / varifocal lenses
    r'varifocal',
    r'bifocal',
]


def is_compatible(keyword: str) -> bool:
    """Return True if the keyword can be served by Velluto's product range."""
    kw_lower = keyword.lower()
    return not any(re.search(p, kw_lower) for p in INCOMPATIBLE_PATTERNS)


# ── Intent filter ─────────────────────────────────────────────────────────────
# Operator decision 2026-10-14: new content targets HIGH-INTENT keywords only, those
# a reader types when close to choosing or buying (photochromic and sports glasses
# included). The 3 organic orders of September all came from comparison or
# commercial pages; the informational guides earned the traffic and none of the
# orders (narrow-face guide: 56 clicks, no order). A keyword needs a buy signal and
# must not read as a how/what/why question. Enforced in get_next_en_keyword, so
# even a keyword added by hand cannot slip an informational article into the queue.
_BUY_SIGNAL = re.compile(
    r"\b(best|top|buy|shop|price|prices|pricing|cost|costs|cheap|cheapest|affordable|"
    r"deal|deals|discount|sale|vs|versus|alternative|alternatives|compare|comparison|"
    r"recommended?|gift|gifts|black friday|under \d+|for sale|"
    # DE
    r"kaufen|bestellen|beste[rsn]?|g\u00fcnstig\w*|preis\w*|angebot\w*|vergleich\w*|"
    r"alternative\w*|geschenk\w*|"
    # NL
    r"kopen|goedkoop\w*|prijs\w*|aanbieding\w*|vergelijk\w*|alternatief|cadeau\w*|"
    # FR
    r"acheter|meilleur\w*|pas cher|prix|comparatif|cadeau\w*|"
    # ES / IT (translations into es and it since 2026-12-03)
    r"comprar|mejor(?:es)?|barat\w*|precio\w*|oferta\w*|regal[oi]\w*|"
    r"acquistare|comprare|miglior[ei]?|economic\w*|prezz\w*|offert\w*)\b", re.I)
_INFO_SIGNAL = re.compile(
    r"^(how|what|why|when|where|does|do|is|are|can|should|wie|was|warum|ist|hoe|wat|waarom|"
    r"comment|pourquoi|quel|quelle)\b|"
    r"\b(reinigen|pflege|ursachen?|anleitung|schoonmaken|onderhoud|nettoyer|entretien)\b|"
    r"\b(causes?|fix(es)?|care|cleaning|importance|explained|history|meaning|"
    r"definition|tips|ideas|reasons?)\b", re.I)


def is_high_intent(keyword: str) -> bool:
    """True when the keyword shows buying or choosing intent (see above)."""
    kw = (keyword or "").strip()
    return bool(_BUY_SIGNAL.search(kw)) and not _INFO_SIGNAL.search(kw)


def _offer_note(offer_id: str) -> str:
    """Brief for a real, time-limited offer from config/active_offers.yml.

    Returns "" once the offer has ended, so a queue entry stops mentioning a dead
    deal on its own — the angle is evaluated when the process starts, i.e. each
    daily run. The model must wrap the offer in a marked <p> so
    scripts/offer_expiry.py can remove it from the live article after `ends`.
    """
    try:
        import datetime
        import yaml
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "config", "active_offers.yml")
        offers = (yaml.safe_load(open(path, encoding="utf-8")) or {}).get("offers") or []
        o = next((x for x in offers if x.get("id") == offer_id), None)
        if not o or datetime.date.today() > o["ends"]:
            return ""
        ends = o["ends"]
        pretty = f"{ends.day} {ends.strftime('%B %Y')}"
        if o.get("terms_known") and o.get("terms"):
            # Exactly the operator-supplied terms, word for word, and nothing else.
            terms = (f' The confirmed terms, which you may state and nothing beyond them: '
                     f'"{o["terms"]}" ')
            forbid = ("Do NOT add any other term: no percentage, no EUR saving, no computed "
                      "or compared price, no promo code, nothing about how it is applied at "
                      "checkout, and nothing about stock or shipping. For anything else say "
                      "the conditions are on the Chromo page. ")
        else:
            terms = " "
            forbid = ("Do NOT describe its terms (free, any percentage, EUR saving, "
                      "same-colour or stock conditions) and do not compute any price: say "
                      "conditions are on the Chromo page. ")
        return (
            f" REAL OFFER (the only one that exists): {o['headline']}, valid until "
            f"{pretty}.{terms}State it once, as a single paragraph written "
            f'as <p class="velluto-offer" data-offer-id="{offer_id}" '
            f'data-offer-ends="{ends.isoformat()}">…</p> linking {o["product_url"]} . '
            f"{forbid}Write no other offer, code or discount language anywhere."
        )
    except Exception:
        return ""      # an unreadable config must never invent or leak an offer


_LEGAL = (
    "Equal detail for every option, the reader decides: no superiority claim, no 'tested' or "
    "'review' framing, no invented numbers or test results. Velluto facts only from BRAND_FACTS. "
    "Never add prices together and never state a total, a saving or a bundle price. Each Velluto "
    "price appears only beside the one product that costs it. "
)


# ── Keyword queue ─────────────────────────────────────────────────────────────
# Phase 1 = core commercial / high-intent (publish first)
# Phase 2 = comparison / buying-guide content
# Phase 3 = educational / informational (authority building)
#
# All volumes are US monthly search estimates.
# angle = optional content angle / unique hook for the article.

EN_KEYWORDS = [
    # ── Phase 1: SEASONAL + CHROMO + SPORT (added 2026-10-08, /loop) ──────────
    # Order is deliberate: the queue publishes one article a day, top to bottom,
    # and Black Friday (27 Nov 2026) and Christmas need 4-6 weeks to rank, so the
    # time-critical pieces go first. Verified against content_state.json on
    # 2026-10-08: zero existing articles on gifts or Black Friday.
    # volume = unverified placeholder estimate (no DataForSEO access when written).
    #
    # LEGAL for every entry below: no invented discounts or "was" prices (a
    # reference price must be the lowest price of the prior 30 days), no
    # "tested"/"review" framing, no superiority claims — only evidenced specs.
    {
        "keyword": "black friday cycling glasses",
        "volume": 500, "phase": 1,
        "angle": "A buyer's checklist for shopping cycling glasses on Black Friday: what a "
                 "deal should still include (UV400 certification, weight, anti-fog, lens "
                 "system, a real trial period) and how to tell a genuine price from an "
                 "inflated 'was' price. Evergreen advice first. Velluto has NO Black Friday "
                 "code or sitewide discount: never imply one, never invent a percentage or a "
                 "former price. The only real offer is the Chromo one described below, if "
                 "present. Evidenced Velluto specs only: StradaPro 25 g, UV400, tool-free "
                 "interchangeable lenses, built-in anti-fog, 30-day trial."
                 + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "gifts for road cyclists",
        "market_keywords": {"de": "geschenke für rennradfahrer"},
        "volume": 900, "phase": 1,
        "angle": "A gift guide organised by budget, built from products Velluto actually "
                 "sells at their real prices: Cleaning Spray 8 EUR, Microfiber Cloth 8 EUR, "
                 "TACX Bidon 14 EUR (limited edition), Hard Case 19 EUR, VellutoPuro lens "
                 "19 EUR, VellutoVisione lens 39 EUR, StradaPro Starter Vision Kit from 69 "
                 "EUR, Velluto Chromo 119 EUR. Add general non-Velluto gift categories only "
                 "as neutral advice (no other brands). Include the 30-day trial as a gift "
                 "reassurance. Do not claim stock, delivery dates or discounts. "
                 "STRUCTURE BY GIFT TYPE (stocking stuffer / useful extra / the main gift), "
                 "NOT by numeric budget tiers: write no 'under 50 EUR' or 'up to 100 EUR' "
                 "headings, and never add prices up or state a total or bundle price. Each "
                 "Velluto price appears only next to the one product that costs it."
                 + _offer_note("chromo-2x1"),
    },
    # ── High-intent set (operator decision 2026-10-14) ────────────────────────
    # Replaces the informational drafts that stood here (stocking stuffers, "sports
    # glasses for cycling", "photochromic … autumn winter", "mirrored cycling glasses",
    # "… for overcast days"). Each keyword now carries a buying signal. Intent is
    # judged from the wording (no search-volume data when written); volumes are
    # placeholders. The two older photochromic articles say "Velluto does not offer a
    # photochromic lens", true when written and kept as legacy at the operator's
    # request, so these target buy-side wording they do not.
    {
        "keyword": "buy photochromic cycling glasses",
        "market_keywords": {"de": "photochrome fahrradbrille kaufen"},
        "volume": 300, "phase": 1,
        "angle": "A reader ready to buy: what to check before buying photochromic cycling "
                 "glasses (UV400 certification, weight, fit, how the lens behaves in the "
                 "light you ride in, return policy) and where the Velluto Chromo fits: "
                 "119 EUR, photochromic, mirrored in bright sun, colourways Nero Fumo / "
                 "Nero Fuoco / Bianco Lago / Bianco Viola. The StradaPro (two click-in "
                 "lenses, from 69 EUR, NOT photochromic) is the alternative for riders who "
                 "prefer to choose by hand. Link https://velluto-shop.com/pages/chromo . "
                 + "Equal detail for every option, the reader decides: no superiority claim, no 'tested' or 'review' framing, no invented numbers or test results. Velluto facts only from BRAND_FACTS. Never add prices together and never state a total, a saving or a bundle price. Each Velluto price appears only beside the one product that costs it. "
                 "No transition-speed, light-transmission, temperature or durability claims."
                 + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "best mirrored cycling sunglasses",
        "market_keywords": {"de": "verspiegelte fahrradbrille kaufen"},
        "volume": 400, "phase": 1,
        "angle": "Buyer's guide to mirrored cycling sunglasses: what a mirrored coating is "
                 "for (bright sun, glare) and what to check when choosing (UV400, weight, "
                 "fit, lens swap, return policy). The Velluto Chromo is the Velluto option: "
                 "photochromic and mirrored in bright sun, 119 EUR. The StradaPro is NOT "
                 "mirrored: say so plainly. Link https://velluto-shop.com/pages/chromo . "
                 + "Equal detail for every option, the reader decides: no superiority claim, no 'tested' or 'review' framing, no invented numbers or test results. Velluto facts only from BRAND_FACTS. Never add prices together and never state a total, a saving or a bundle price. Each Velluto price appears only beside the one product that costs it. "
                 "No heat-reflection or performance claims."
                 + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "best sports glasses for cycling",
        "market_keywords": {"de": "sportbrille fahrrad kaufen"},
        "volume": 500, "phase": 1,
        "angle": "Buyer's guide (DE 'Sportbrille Fahrrad'): what separates a cycling sports "
                 "glass from lifestyle sunglasses, as a checklist: weight, coverage, "
                 "ventilation and anti-fog, secure fit, lens swap, UV400, trial period. "
                 "Velluto's evidenced specs: StradaPro 25 g, UV400-certified, adjustable "
                 "nose pads, tool-free lenses, built-in anti-fog, 30-day trial, from 69 "
                 "EUR; Chromo 119 EUR as the photochromic model (https://velluto-shop.com/"
                 "pages/chromo). No impact-protection or safety-rating claims, no claims for "
                 "other sports (running, skiing). " + "Equal detail for every option, the reader decides: no superiority claim, no 'tested' or 'review' framing, no invented numbers or test results. Velluto facts only from BRAND_FACTS. Never add prices together and never state a total, a saving or a bundle price. Each Velluto price appears only beside the one product that costs it. ",
    },
    {
        "keyword": "best gravel bike sunglasses",
        "market_keywords": {"de": "gravelbike brille kaufen"},
        "volume": 250, "phase": 1,
        "angle": "Buyer's guide for gravel riders: what to check (coverage against dust and "
                 "spray, ventilation and anti-fog on slow climbs, a secure fit on rough "
                 "ground, lens choice for changing light under trees). Velluto's product "
                 "copy says it is made for road and gravel riders, so the StradaPro "
                 "(from 69 EUR, two click-in lenses) may be presented for gravel; the "
                 "Chromo (119 EUR, photochromic) suits changing light "
                 "(https://velluto-shop.com/pages/chromo). No impact or crash-protection "
                 "claims. " + "Equal detail for every option, the reader decides: no superiority claim, no 'tested' or 'review' framing, no invented numbers or test results. Velluto facts only from BRAND_FACTS. Never add prices together and never state a total, a saving or a bundle price. Each Velluto price appears only beside the one product that costs it. "
                 + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "cycling sports glasses price",
        "market_keywords": {"de": "beste sportbrille preis leistung"},
        "volume": 350, "phase": 1,
        "angle": "What a rider gets at different price points, for a buyer deciding a "
                 "budget: which specs matter and which are marketing (weight, lens "
                 "standard, anti-fog, lens swap, return policy). Use ONLY Velluto's own "
                 "prices, each beside the one product that costs it: StradaPro Starter "
                 "Vision Kit from 69 EUR, VellutoVisione lens 39 EUR, VellutoPuro lens 19 "
                 "EUR, Chromo 119 EUR. State NO market-wide price ranges, averages or "
                 "competitor prices: none are supplied. Never add prices up. "
                 + "Equal detail for every option, the reader decides: no superiority claim, no 'tested' or 'review' framing, no invented numbers or test results. Velluto facts only from BRAND_FACTS. Never add prices together and never state a total, a saving or a bundle price. Each Velluto price appears only beside the one product that costs it. ",
    },
    {
        "keyword": "best cycling glasses for overcast days",
        "market_keywords": {"de": "beste fahrradbrille bei schlechtem licht"},
        "volume": 200, "phase": 1,
        "angle": "Buyer's guide for grey, low-sun and early-dusk riding: the VellutoVisione "
                 "high-contrast lens (sharpens contrast and definition) and the clear "
                 "VellutoPuro for the darkest conditions, both on the StradaPro; the "
                 "Chromo as the adapting option for light that keeps changing "
                 "(https://velluto-shop.com/pages/chromo). Present both routes. "
                 + "Equal detail for every option, the reader decides: no superiority claim, no 'tested' or 'review' framing, no invented numbers or test results. Velluto facts only from BRAND_FACTS. Never add prices together and never state a total, a saving or a bundle price. Each Velluto price appears only beside the one product that costs it. "
                 "No light-transmission figures."
                 + _offer_note("chromo-2x1"),
    },
    # ── Phase 1: WINTER COLLECTION (added 2026-12-09, operator focus until end of March) ──
    {
        "keyword": "winter cycling gifts under 50 euro",
        "market_keywords": {"de": "geschenke für radfahrer unter 50 euro", "nl": "cadeaus voor wielrenners onder 50 euro", "fr": "cadeaux cycliste moins de 50 euros", "es": "regalos para ciclistas menos de 50 euros", "it": "regali per ciclisti sotto 50 euro"},
        "volume": 300, "phase": 1,
        "angle": "Christmas gift guide (order in time for 24 December; delivery 4 to 7 days, say order early): Fleece Balaclava 19.90 EUR, Thermal Socks 24.90 EUR or 49.90 EUR for three pairs, Thermal Cycling Gloves 39.90 EUR, VellutoPuro lens 19 EUR, Hard Case 19 EUR. Facts only from BRAND_FACTS (VELLUTO WINTER COLLECTION and VELLUTO FLEECE BALACLAVA). Link the products named and the collection https://velluto-shop.com/collections/velluto-cycling-apparel with the call to action 'Discover the winter collection'. Where glasses fit the topic, link the StradaPro with the clear VellutoPuro lens for low light. No temperature ranges, not windproof or waterproof, no safety or visibility claims, no seals, no reviews, no savings or totals. "
                 + _LEGAL,
    },
    # ── Phase 1: GLOVES (added 2026-12-10, after the Christmas gift guide) ──
    {
        "keyword": "buy thermal cycling gloves",
        "market_keywords": {"de": "thermo radhandschuhe kaufen", "nl": "thermo fietshandschoenen kopen", "fr": "gants vélo thermiques acheter", "es": "comprar guantes térmicos ciclismo", "it": "guanti termici bici acquistare"},
        "volume": 300, "phase": 1,
        "angle": "Buyer's guide for winter cycling gloves: lining, fit and sizing, grip, touchscreen tips, cuff, for road, gravel and commuting. Facts only from BRAND_FACTS (Velluto Thermal Cycling Gloves in VELLUTO WINTER COLLECTION). Link the gloves and the collection https://velluto-shop.com/collections/velluto-cycling-apparel ('Discover the winter collection'); mention the Fleece Balaclava and the StradaPro as a winter combination. No temperature ratings, not windproof, waterproof or water-repellent, no safety claims, no 'Italian design', compare only with simple knitted gloves without fleece lining. "
                 + _LEGAL,
    },
    {
        "keyword": "best winter cycling gloves with touchscreen",
        "market_keywords": {"de": "beste winter radhandschuhe touchscreen", "nl": "beste winter fietshandschoenen touchscreen", "fr": "meilleurs gants vélo hiver tactiles", "es": "mejores guantes ciclismo invierno táctiles", "it": "migliori guanti bici inverno touchscreen"},
        "volume": 200, "phase": 1,
        "angle": "Why touchscreen fingertips matter on winter rides (GPS, phone) and what else to check. Facts only from BRAND_FACTS (Velluto Thermal Cycling Gloves in VELLUTO WINTER COLLECTION). Link the gloves and the collection https://velluto-shop.com/collections/velluto-cycling-apparel ('Discover the winter collection'); mention the Fleece Balaclava and the StradaPro as a winter combination. No temperature ratings, not windproof, waterproof or water-repellent, no safety claims, no 'Italian design', compare only with simple knitted gloves without fleece lining. "
                 + _LEGAL,
    },
    # ── Phase 1: FLEECE BALACLAVA (added 2026-12-08, product pipeline; winter season first) ──
    {
        "keyword": "buy cycling balaclava",
        "market_keywords": {"de": "sturmhaube fahrrad kaufen", "nl": "bivakmuts fietsen kopen", "fr": "cagoule vélo acheter", "es": "comprar pasamontañas ciclismo", "it": "passamontagna bici acquistare"},
        "volume": 300, "phase": 1,
        "angle": "Buyer's guide for a cycling balaclava: what matters (thin enough for the helmet, room for glasses, neck coverage, open/closed wear, fit range, washing). Present the Velluto Fleece Balaclava with its exact facts. Product facts only from BRAND_FACTS (VELLUTO FLEECE BALACLAVA): fleece-lined, fits under a helmet, eye opening with room for glasses, long neck guard, wearable open as head cover plus neck warmer, one size 55-65 cm, approx. 88 g, 1 piece 19.90 EUR, pack of 2 34.90 EUR, link https://velluto-shop.com/products/velluto-fleece-balaclava . No temperature ratings, not windproof or waterproof, reflective strips only as a design detail, no anti-fog or safety claims, no reviews. "
                 + _LEGAL,
    },
    {
        "keyword": "best balaclava under a cycling helmet",
        "market_keywords": {"de": "beste sturmhaube unter dem radhelm", "nl": "beste bivakmuts onder fietshelm", "fr": "meilleure cagoule sous casque vélo", "es": "mejor pasamontañas bajo casco bici", "it": "miglior passamontagna sotto casco bici"},
        "volume": 200, "phase": 1,
        "angle": 'How a balaclava works under a road helmet: thickness, fit of straps, glasses, adjusting the helmet fit. Velluto Fleece Balaclava as one option. Product facts only from BRAND_FACTS (VELLUTO FLEECE BALACLAVA): fleece-lined, fits under a helmet, eye opening with room for glasses, long neck guard, wearable open as head cover plus neck warmer, one size 55-65 cm, approx. 88 g, 1 piece 19.90 EUR, pack of 2 34.90 EUR, link https://velluto-shop.com/products/velluto-fleece-balaclava . No temperature ratings, not windproof or waterproof, reflective strips only as a design detail, no anti-fog or safety claims, no reviews. '
                 + _LEGAL,
    },
    {
        "keyword": "best winter cycling accessories for road cyclists",
        "market_keywords": {"de": "rennrad zubehör winter kaufen", "nl": "beste winteraccessoires wielrennen", "fr": "meilleurs accessoires vélo route hiver", "es": "mejores accesorios ciclismo carretera invierno", "it": "migliori accessori bici da corsa inverno"},
        "volume": 250, "phase": 1,
        "angle": "Short buyer's list for riding on in autumn and winter: glasses for low and changing light (StradaPro with the clear VellutoPuro lens, the photochromic Chromo at https://velluto-shop.com/pages/chromo), the Velluto Fleece Balaclava, care items. Each price only beside its product. Product facts only from BRAND_FACTS (VELLUTO FLEECE BALACLAVA): fleece-lined, fits under a helmet, eye opening with room for glasses, long neck guard, wearable open as head cover plus neck warmer, one size 55-65 cm, approx. 88 g, 1 piece 19.90 EUR, pack of 2 34.90 EUR, link https://velluto-shop.com/products/velluto-fleece-balaclava . No temperature ratings, not windproof or waterproof, reflective strips only as a design detail, no anti-fog or safety claims, no reviews. "
                 + _LEGAL,
    },
    {
        "keyword": "best winter road cycling clothing",
        "market_keywords": {"de": "winter radbekleidung rennrad kaufen", "nl": "beste winter wielerkleding kopen", "fr": "meilleure tenue vélo route hiver", "es": "mejor ropa ciclismo carretera invierno", "it": "miglior abbigliamento bici da corsa inverno"},
        "volume": 400, "phase": 1,
        "angle": "Layering for winter road rides (base, thermal jersey, bib tights, head and face, feet), as a buyer's guide. Products: Winter Thermal Jersey, Winter Thermal Bib Tights, Winter Kit, Fleece Balaclava, Thermal Socks. Facts only from BRAND_FACTS (VELLUTO WINTER COLLECTION and VELLUTO FLEECE BALACLAVA). Link the products named and the collection https://velluto-shop.com/collections/velluto-cycling-apparel with the call to action 'Discover the winter collection'. Where glasses fit the topic, link the StradaPro with the clear VellutoPuro lens for low light. No temperature ranges, not windproof or waterproof, no safety or visibility claims, no seals, no reviews, no savings or totals. "
                 + _LEGAL,
    },
    {
        "keyword": "best thermal cycling socks",
        "market_keywords": {"de": "thermo radsocken kaufen", "nl": "beste thermosokken fietsen", "fr": "meilleures chaussettes thermiques vélo", "es": "mejores calcetines térmicos ciclismo", "it": "migliori calze termiche bici"},
        "volume": 200, "phase": 1,
        "angle": "What to look for in winter cycling socks (length under tights, material mix, heel and toe, size). Velluto Thermal Socks with their exact facts. Facts only from BRAND_FACTS (VELLUTO WINTER COLLECTION and VELLUTO FLEECE BALACLAVA). Link the products named and the collection https://velluto-shop.com/collections/velluto-cycling-apparel with the call to action 'Discover the winter collection'. Where glasses fit the topic, link the StradaPro with the clear VellutoPuro lens for low light. No temperature ranges, not windproof or waterproof, no safety or visibility claims, no seals, no reviews, no savings or totals. "
                 + _LEGAL,
    },
    {
        "keyword": "best winter cycling bib tights",
        "market_keywords": {"de": "winter trägerhose rennrad kaufen", "nl": "beste winter fietsbroek met bretels", "fr": "meilleur cuissard long hiver vélo", "es": "mejor culotte largo invierno ciclismo", "it": "miglior salopette invernale bici"},
        "volume": 250, "phase": 1,
        "angle": "Buyer's guide to long winter bib tights: fleece, seat pad, fit by height and weight, care. Velluto Winter Thermal Bib Tights and the Winter Kit. Facts only from BRAND_FACTS (VELLUTO WINTER COLLECTION and VELLUTO FLEECE BALACLAVA). Link the products named and the collection https://velluto-shop.com/collections/velluto-cycling-apparel with the call to action 'Discover the winter collection'. Where glasses fit the topic, link the StradaPro with the clear VellutoPuro lens for low light. No temperature ranges, not windproof or waterproof, no safety or visibility claims, no seals, no reviews, no savings or totals. "
                 + _LEGAL,
    },
    {
        "keyword": "best long sleeve thermal cycling jersey",
        "market_keywords": {"de": "thermotrikot langarm rennrad kaufen", "nl": "beste thermisch fietsshirt lange mouw", "fr": "meilleur maillot thermique manches longues vélo", "es": "mejor maillot térmico manga larga ciclismo", "it": "miglior maglia termica maniche lunghe bici"},
        "volume": 250, "phase": 1,
        "angle": "What makes a long-sleeve thermal jersey work on the road bike: fabric, stretch, fit, layering under a jacket. Velluto Winter Thermal Jersey and the Winter Kit. Facts only from BRAND_FACTS (VELLUTO WINTER COLLECTION and VELLUTO FLEECE BALACLAVA). Link the products named and the collection https://velluto-shop.com/collections/velluto-cycling-apparel with the call to action 'Discover the winter collection'. Where glasses fit the topic, link the StradaPro with the clear VellutoPuro lens for low light. No temperature ranges, not windproof or waterproof, no safety or visibility claims, no seals, no reviews, no savings or totals. "
                 + _LEGAL,
    },
    {
        "keyword": "best gravel cycling clothing for winter",
        "market_keywords": {"de": "gravel bekleidung winter kaufen", "nl": "beste gravel kleding winter", "fr": "meilleure tenue gravel hiver", "es": "mejor ropa gravel invierno", "it": "miglior abbigliamento gravel inverno"},
        "volume": 150, "phase": 1,
        "angle": "Winter gravel rides: slower speeds, mud, low light; layering, head and feet, clear lens for dull days. Velluto winter collection plus StradaPro with VellutoPuro. Facts only from BRAND_FACTS (VELLUTO WINTER COLLECTION and VELLUTO FLEECE BALACLAVA). Link the products named and the collection https://velluto-shop.com/collections/velluto-cycling-apparel with the call to action 'Discover the winter collection'. Where glasses fit the topic, link the StradaPro with the clear VellutoPuro lens for low light. No temperature ranges, not windproof or waterproof, no safety or visibility claims, no seals, no reviews, no savings or totals. "
                 + _LEGAL,
    },
    # ── Phase 1: REFILL (added 2026-11-04, queue was empty since 24 Oct) ───────
    # High-intent only, Velluto facts only from BRAND_FACTS (no fit/face-size,
    # contact-lens, dust or crash claims: none are evidenced).
    {
        "keyword": "buy cycling glasses with interchangeable lenses",
        "market_keywords": {"de": "fahrradbrille mit wechselglas kaufen"},
        "volume": 300, "phase": 1,
        "angle": "Buyer's guide to interchangeable-lens cycling glasses: how swap systems differ "
                 "(tool-free or not, lens cost, which lens for which light, storage). Velluto: "
                 "the StradaPro Starter Vision Kit from 69 EUR with click-in lenses, VellutoVisione "
                 "high-contrast lens 39 EUR, VellutoPuro clear lens 19 EUR; the Chromo (119 EUR) "
                 "adapts without swapping (https://velluto-shop.com/pages/chromo). "
                 + _LEGAL + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "road cycling glasses under 100 euro",
        "market_keywords": {"de": "rennradbrille unter 100 euro kaufen"},
        "volume": 250, "phase": 1,
        "angle": "What a rider gets under 100 EUR and which specs matter at that budget "
                 "(weight, UV400, anti-fog, lens swap, trial period). Use ONLY Velluto's own "
                 "prices, each beside its product: StradaPro Starter Vision Kit from 69 EUR, "
                 "VellutoVisione 39 EUR, VellutoPuro 19 EUR. The Chromo (119 EUR) is above this "
                 "budget: mention it only as the photochromic step up. State NO market price "
                 "ranges or competitor prices. " + _LEGAL,
    },
    {
        "keyword": "buy anti fog cycling glasses",
        "market_keywords": {"de": "fahrradbrille gegen beschlagen kaufen"},
        "volume": 250, "phase": 1,
        "angle": "Buyer's guide: why cycling glasses fog on climbs and at traffic lights and what "
                 "to look for (ventilation, anti-fog coating, fit, lens spacing). Velluto: "
                 "StradaPro with built-in anti-fog, from 69 EUR. No claim that it never fogs, "
                 "no test results. " + _LEGAL,
    },
    {
        "keyword": "buy road bike glasses",
        "market_keywords": {"de": "rennradbrille kaufen"},
        "volume": 400, "phase": 1,
        "angle": "Buyer's checklist for road bike glasses: weight, coverage, UV400, lens system, "
                 "fit adjustment, trial period. Velluto: StradaPro 25 g, UV400, adjustable nose "
                 "pads, tool-free lenses, built-in anti-fog, 30-day trial, from 69 EUR; Chromo "
                 "119 EUR as the photochromic model (https://velluto-shop.com/pages/chromo). "
                 + _LEGAL + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "buy lightweight cycling glasses",
        "market_keywords": {"de": "leichte rennradbrille kaufen"},
        "volume": 200, "phase": 1,
        "angle": "Why frame weight matters on long rides and what else to check next to it "
                 "(nose-pad adjustment, lens size, secure fit). Velluto: StradaPro 25 g "
                 "(this is a manufacturer spec, state it as such), from 69 EUR. No comparison "
                 "weights for other brands unless supplied. " + _LEGAL,
    },
    {
        "keyword": "best cycling glasses for beginners",
        "market_keywords": {"de": "fahrradbrille für anfänger kaufen"},
        "volume": 200, "phase": 1,
        "angle": "What a first-time buyer needs and what is optional: UV400, fit, one clear "
                 "lens plus one sun lens, price. Velluto: StradaPro Starter Vision Kit from "
                 "69 EUR with a 30-day trial; extra lenses VellutoVisione 39 EUR and "
                 "VellutoPuro 19 EUR. " + _LEGAL,
    },
    {
        "keyword": "chromo 2-for-1 cycling glasses deal",
        "market_keywords": {"de": "photochrome fahrradbrille angebot"},
        "volume": 150, "phase": 1,
        "angle": "What photochromic cycling glasses do and who they suit, with the real "
                 "Chromo offer stated once. Velluto Chromo 119 EUR, colourways Nero Fumo, "
                 "Nero Fuoco, Bianco Lago, Bianco Viola, photochromic and mirrored in sun, "
                 "link https://velluto-shop.com/pages/chromo . No speed, transmission or "
                 "durability claims. " + _LEGAL + _offer_note("chromo-2x1"),
    },
    # ── Phase 1: FAN-OUT BATCH (added 2026-11-04; use cases from Gemini fan-out + BRAND_FACTS) ──
    {
        "keyword": "best cycling glasses for rain and wet roads",
        "market_keywords": {"de": "beste fahrradbrille bei regen kaufen", "nl": "beste wielrenbril bij regen kopen", "fr": "meilleures lunettes velo pluie acheter"},
        "volume": 250, "phase": 1,
        "angle": "Buyer's guide for wet-weather riding: a clear lens for dull light, ventilation against fogging, a secure fit. Lead with the VellutoPuro clear lens on the StradaPro. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. "
                  + _LEGAL + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "best cycling glasses for winter riding",
        "market_keywords": {"de": "beste fahrradbrille winter kaufen", "nl": "beste wielrenbril winter kopen", "fr": "meilleures lunettes velo hiver acheter"},
        "volume": 200, "phase": 1,
        "angle": 'Winter-riding checklist: low sun, cold air and fogging, clear versus tinted lens. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "best cycling glasses for commuting",
        "market_keywords": {"de": "fahrradbrille pendeln kaufen", "nl": "beste fietsbril woon-werkverkeer kopen", "fr": "lunettes velo trajet quotidien acheter"},
        "volume": 200, "phase": 1,
        "angle": "Commuter buyer's guide: a clear lens for early and late rides, tool-free lens change, a case for the bag (Velluto Hard Case 19 EUR). Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. "
                  + _LEGAL,
    },
    {
        "keyword": "best cycling glasses for hot weather",
        "market_keywords": {"de": "beste fahrradbrille bei hitze kaufen", "nl": "beste wielrenbril warm weer kopen", "fr": "meilleures lunettes velo chaleur acheter"},
        "volume": 200, "phase": 1,
        "angle": 'Summer-riding checklist: UV400, ventilation, anti-fog on slow climbs, a light frame. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL,
    },
    {
        "keyword": "best cycling glasses for racing and criteriums",
        "market_keywords": {"de": "rennradbrille fuer rennen kaufen", "nl": "beste wielrenbril voor koersen kopen", "fr": "lunettes velo course acheter"},
        "volume": 150, "phase": 1,
        "angle": 'What a racing rider checks: low weight, a secure fit under effort, a fast lens change between conditions. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. No claim that Velluto is used by racers or teams. '
                  + _LEGAL,
    },
    {
        "keyword": "buy clear lens cycling glasses",
        "market_keywords": {"de": "klare fahrradbrille kaufen", "nl": "heldere fietsbril kopen", "fr": "lunettes velo verres transparents acheter"},
        "volume": 200, "phase": 1,
        "angle": 'When a clear lens is the right choice (dusk, dawn, tunnels, overcast, night-adjacent commutes) and how a swap system makes it a 19 EUR add-on. Feature the VellutoPuro clear lens. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL,
    },
    {
        "keyword": "buy high contrast cycling lenses",
        "market_keywords": {"de": "kontrastlinse fahrradbrille kaufen", "nl": "contrastlens fietsbril kopen", "fr": "verres contraste lunettes velo acheter"},
        "volume": 150, "phase": 1,
        "angle": 'What a high-contrast lens is for (grey light, mixed light, varied surfaces) and what it is not. Feature the VellutoVisione lens at 39 EUR; fits the StradaPro frame. No claim about measured contrast or transmission values. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL,
    },
    {
        "keyword": "best cycling glasses for triathlon",
        "market_keywords": {"de": "triathlon fahrradbrille kaufen", "nl": "beste triatlonbril kopen", "fr": "lunettes triathlon velo acheter"},
        "volume": 150, "phase": 1,
        "angle": "Triathlon buyer's checklist for the bike leg: low weight, a stable fit in an aero position, quick lens swap, UV400. Do not claim transition or swim use. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. "
                  + _LEGAL,
    },
    {
        "keyword": "buy cycling glasses online trial period and returns",
        "market_keywords": {"de": "fahrradbrille online kaufen probezeit", "nl": "fietsbril online kopen proefperiode", "fr": "lunettes velo acheter en ligne essai"},
        "volume": 200, "phase": 1,
        "angle": 'How to buy cycling glasses online without regret: fit cannot be tried in a shop, so check trial period, return conditions, lens availability and spare lenses. Velluto: 30-day trial (state it exactly as BRAND_FACTS says, nothing about who pays shipping). Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL,
    },
    {
        "keyword": "best cycling glasses for e-bike riders",
        "market_keywords": {"de": "fahrradbrille e-bike kaufen", "nl": "beste fietsbril e-bike kopen", "fr": "lunettes velo velo electrique acheter"},
        "volume": 150, "phase": 1,
        "angle": 'Higher average speed means more wind in the eyes: coverage, fit and a clear lens for low light. Keep it to buying criteria. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL,
    },
    {
        "keyword": "best cycling glasses for men",
        "market_keywords": {"de": "fahrradbrille herren kaufen", "nl": "fietsbril heren kopen", "fr": "lunettes velo homme acheter"},
        "volume": 300, "phase": 1,
        "angle": "Buyer's guide for men: fit range, frame size, colourways. Velluto colourways StradaPro: Nero, Viola, Espresso, Arancia; Chromo: Nero Fumo, Nero Fuoco, Bianco Lago, Bianco Viola. No claim that the glasses are gender-specific or that sizes suit particular head sizes. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. "
                  + _LEGAL + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "buy replacement lenses for cycling glasses",
        "market_keywords": {"de": "ersatzglaeser fahrradbrille kaufen", "nl": "vervangende glazen fietsbril kopen", "fr": "verres de rechange lunettes velo acheter"},
        "volume": 150, "phase": 1,
        "angle": 'What to check before buying spare lenses (compatibility, colour use case, price per lens). Only Velluto lenses fit the StradaPro: VellutoVisione 39 EUR, VellutoPuro 19 EUR. Never claim compatibility with other brands. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL,
    },
    {
        "keyword": "best cycling glasses for spring classics and cobbles",
        "market_keywords": {"de": "fahrradbrille frühjahrsklassiker kaufen", "nl": "beste fietsbril klassiekers kopen", "fr": "lunettes velo classiques pave acheter"},
        "volume": 100, "phase": 1,
        "angle": 'Rough surfaces, spray and changing spring light: secure fit, lens choice for variable light, ventilation. Keep to buying criteria, no claim about shock absorption. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL + _offer_note("chromo-2x1"),
    },
    {
        "keyword": "buy cycling glasses that stop watery eyes",
        "market_keywords": {"de": "fahrradbrille gegen tränende augen kaufen", "nl": "fietsbril tegen tranende ogen kopen", "fr": "lunettes velo yeux qui pleurent acheter"},
        "volume": 150, "phase": 1,
        "angle": 'Why eyes water on descents (wind, cold) and which buying criteria help: coverage, fit, a snug frame. Do not promise that any glasses stop it. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL,
    },
    {
        "keyword": "buy cycling glasses with adjustable nose pads",
        "market_keywords": {"de": "fahrradbrille verstellbare nasenpads kaufen", "nl": "fietsbril verstelbare neuspads kopen", "fr": "lunettes velo plaquettes nez reglables acheter"},
        "volume": 150, "phase": 1,
        "angle": 'Fit as a buying criterion: adjustable nose pads, helmet compatibility, slipping on sweaty rides. Velluto StradaPro has adjustable nose pads. No claim that it fits every face. Velluto facts only: StradaPro 25 g, UV400, adjustable nose pads, tool-free click-in lenses, built-in anti-fog, 30-day trial, from 69 EUR; VellutoVisione high-contrast lens 39 EUR; VellutoPuro clear lens 19 EUR; Chromo 119 EUR photochromic (https://velluto-shop.com/pages/chromo). No impact, crash-protection or waterproof claims, no test results. '
                  + _LEGAL,
    },
    # ── Phase 1: GENUINE GAPS only (added 2026-09-22) ─────────────────────────
    # The blog is saturated (93 articles: 7 rival "oakley alternative" pages, 5
    # anti-fog, 6 fit guides). Adding more of a covered angle just deepens the
    # cannibalisation, so these three target buyer-intent competitor/price spaces
    # with NO existing article — verified against data/content_state.json. Angles
    # are deliberately neutral: same detail on both sides, evidenced Velluto specs
    # only, no "beats/better value/superior" — that phrasing is the § 6 UWG claim
    # the gate blocks and it stalled publishing twice.
    {
        "keyword": "tifosi alternative cycling glasses",
        "volume": 210, "phase": 1,
        "angle": "Tifosi is the default US budget pick. Objective side-by-side: what "
                 "Tifosi offers (price, wide model range) next to Velluto's evidenced "
                 "specs — 25 g, UV400-certified, tool-free interchangeable lenses, "
                 "built-in anti-fog, 30-day trial, from 69 EUR. Equal detail per side; "
                 "the reader decides. No superiority claim.",
    },
    {
        "keyword": "bliz cycling glasses alternative",
        "volume": 140, "phase": 1,
        "angle": "Bliz is a mid-budget cycling-native brand rarely compared head to "
                 "head. Neutral spec comparison; state each brand's facts, Velluto's "
                 "only where evidenced (25 g, UV400, click-in lenses, anti-fog, 30-day "
                 "trial, from 69 EUR). Never claim Velluto is better — let specs stand.",
    },
    {
        "keyword": "cycling sunglasses under 70 euro",
        "volume": 190, "phase": 1,
        "angle": "The sub-70-EUR tier where Velluto actually sits — a bracket the blog "
                 "does not yet cover (existing pieces are under-150 / under-200). What "
                 "a rider realistically gets at this price: the specs that matter "
                 "(weight, lens standard, ventilation, fit) and where Velluto lands on "
                 "each, objectively. No competitor-superiority framing.",
    },
    # ── Phase 1: Core commercial ──────────────────────────────────────────────
    # SunGod is being hyped as "The Oakley Replacement" (YouTube/Runner's World,
    # Jul 2026) and we have NO SunGod content yet — operator-prioritized.
    {
        "keyword": "SunGod alternative cycling glasses",
        "volume": 350, "phase": 1,
        # Reworded 2026-08: said "where Velluto beats it", which briefs the model
        # to write the exact § 6 UWG claim the gate then blocks.
        "angle": "Mirror of the proven Oakley-alternatives structure: honest look "
                 "at what SunGod does well (custom colours, lifetime guarantee), "
                 "then Velluto's own measurable specs alongside — 25 g, "
                 "interchangeable lens system, 30-day trial, from 69 EUR. Same "
                 "level of detail per column; let the reader draw the conclusion.",
    },
    # ── Problem-first searches ────────────────────────────────────────────────
    # These were planned long ago: config/seed_keywords.yml lists them under
    # phase4_5_problem_keywords and config/problem_solution_map.yml already holds
    # the USP + guarantee text for each. But only research/serp_fetcher.py ever
    # read that file — to MEASURE. The article pipeline reads this queue, which
    # never contained them, so not one article was written for any of them.
    #
    # The AI-Overview gap analysis rediscovered the same set independently: Google
    # answers every one of these with a cited AI Overview and Velluto is not a
    # source, because there is nothing of ours to cite. Unlike the brand-comparison
    # keywords it also surfaced, these have no existing article to cannibalise.
    #
    # They are also the earliest point in the journey we can meet a buyer — someone
    # searching "burning eyes when cycling" has the problem right now and does not
    # yet know the product category. _match_problem_solution() injects the mapped
    # USP and the 30-day guarantee automatically.
    {
        "keyword": "cycling glasses don't fit with helmet",
        "volume": 400, "phase": 1,
        "angle": "The fit problem every cyclist hits. Explain why arm geometry and "
                 "temple thickness decide helmet compatibility, how to test it in "
                 "30 seconds, and what to look for. StradaPro fits the criteria "
                 "(adjustable nosepad, 25 g) — state it as a spec, not a verdict. "
                 "Maps to problem_solution_map: helmet_fit.",
    },
    {
        "keyword": "burning eyes when cycling",
        "volume": 500, "phase": 1,
        "angle": "Symptom-first: why wind at 30 km/h dries the cornea, why watering "
                 "makes it worse, and which frame properties actually stop it "
                 "(coverage, wrap, ventilation that does not draw air across the "
                 "eye). Answer the question in the first two sentences so it is "
                 "quotable. Maps to problem_solution_map: wind_eyes.",
    },
    {
        "keyword": "blurry vision at high speed cycling",
        "volume": 250, "phase": 2,
        "angle": "Separate the causes — wind-induced tearing, lens distortion at "
                 "the edge, fogging, fatigue — and say which is which, because the "
                 "fix differs. Cover optical clarity and base curve honestly; do "
                 "not attribute prescription correction to Velluto. Maps to "
                 "problem_solution_map: vision_distorted.",
    },
    {
        "keyword": "cycling sunglasses for bugs and insects",
        "volume": 200, "phase": 2,
        "angle": "Small, underserved, and genuinely about eye safety at speed. "
                 "Coverage geometry and lens height are the whole answer. Include "
                 "what to do when something gets behind the lens. Maps to "
                 "problem_solution_map: insects_bugs.",
    },
    # From the AI-Overview gap analysis (scripts/geo_gaps.py): Google answers this
    # query with a cited AI Overview and Velluto is not among the sources. The
    # OTHER nine keywords that analysis surfaced already have a matching article —
    # adding those would have produced duplicates competing with our own pages.
    # This was the only one with no coverage at all.
    {
        "keyword": "Rudy Project alternative cycling glasses",
        "volume": 200, "phase": 1,
        "angle": "Rudy Project's Rydon/Keyblade line is the established "
                 "Italian-design reference point. Cover what it genuinely does "
                 "well (adjustable ErgoIV temples, RX-ready frames) and place the "
                 "StradaPro next to it on specs Velluto can evidence: 25 g, "
                 "UV400-certified interchangeable lenses, built-in anti-fog, "
                 "30-day trial, from 69 EUR. Symmetric wording per row, no verdict.",
    },
    {
        "keyword": "SunGod vs Velluto cycling glasses",
        "volume": 150, "phase": 1,
        "angle": "Head-to-head comparison with a table: weight, lens tech, "
                 "customisation vs interchangeability, guarantee vs trial, price. "
                 "Fair on SunGod's strengths — credibility wins the comparison reader.",
    },
    {
        "keyword": "best cycling glasses",
        "volume": 2400, "phase": 1,
        "angle": "Top-pick roundup: what makes cycling glasses genuinely good vs "
                 "marketing fluff. Criteria: weight, UV rating, lens clarity, fit stability.",
    },
    {
        "keyword": "road cycling sunglasses",
        "volume": 1800, "phase": 1,
        "angle": "Road-specific needs: aerodynamics, wide lens coverage, clear vision "
                 "at speed. How road cycling glasses differ from casual sports sunglasses.",
    },
    {
        "keyword": "cycling glasses UV protection",
        "volume": 880, "phase": 1,
        "angle": "UV400 vs UV380 vs CE EN 1836 explained. Why UV matters more at "
                 "altitude and on long rides. How to verify UV rating on any pair.",
    },
    {
        "keyword": "lightweight cycling glasses",
        "volume": 720, "phase": 1,
        "angle": "Why grams matter: pressure behind ears, nose bridge pain on 4h rides. "
                 "What sub-30g actually feels like. Frame material trade-offs.",
    },
    {
        "keyword": "women's cycling glasses",
        "volume": 590, "phase": 1,
        "angle": "One-size vs fit — why face geometry matters more than gender labelling. "
                 "Adjustable nose pads and temple arms as the real differentiator.",
    },
    {
        "keyword": "gravel cycling glasses",
        "volume": 480, "phase": 1,
        "angle": "Gravel-specific demands: debris protection, temperature swings, "
                 "fog in forest sections. Why wrap-around matters more than on road.",
    },
    {
        "keyword": "cycling glasses interchangeable lenses",
        "volume": 390, "phase": 1,
        "angle": "The practical case for swappable lenses: one frame, multiple conditions. "
                 "When to use clear / yellow / smoke / tinted. How to swap without scratching.",
    },
    {
        "keyword": "anti fog cycling glasses",
        "volume": 320, "phase": 1,
        "angle": "Why glasses fog: temperature delta + humidity. Frame ventilation design "
                 "vs lens coating approaches. What actually works on long climbs.",
    },
    {
        "keyword": "cycling glasses for big head",
        "volume": 260, "phase": 1,
        "angle": "Head circumference vs face width — the actual measurements that matter. "
                 "Adjustable features to look for. Fit test without buying.",
    },
    {
        "keyword": "cycling sunglasses UV400",
        "volume": 210, "phase": 1,
        "angle": "UV400 decoded: what the standard means, how it protects against UVA+UVB, "
                 "why cheaper glasses often fail it.",
    },
    {
        "keyword": "best road bike sunglasses 2026",
        "volume": 180, "phase": 1,
        "angle": "2026 buyer's guide: what's changed, what to look for, how to avoid "
                 "overpaying for features that don't matter on the road.",
    },
    {
        "keyword": "cycling glasses small face",
        "volume": 170, "phase": 1,
        "angle": "Small face fit problems: glasses slipping, nose pads too wide, "
                 "temple arms too long. Adjustable vs fixed geometry.",
    },
    {
        "keyword": "Italian cycling glasses",
        "volume": 140, "phase": 1,
        "angle": "Italian design heritage in cycling eyewear: Briko, Rudy Project, "
                 "and the design philosophy of Italian-made frames.",
    },
    {
        "keyword": "MTB cycling glasses",
        "volume": 320, "phase": 1,
        "angle": "Mountain bike specific demands vs road: lower speeds, more debris, "
                 "wider FOV needed. StradaPro tested on singletrack and gravel.",
    },
    {
        "keyword": "cycling glasses for sportives",
        "volume": 120, "phase": 1,
        "angle": "Sportive-specific checklist: 100km+ comfort, all-day nose pad pressure, "
                 "lens swap between start and cols. What breaks at hour 6.",
    },

    # ── Phase 2: Comparison / review ─────────────────────────────────────────
    {
        "keyword": "cycling glasses review 2026",
        "volume": 480, "phase": 2,
        # Reworded 2026-08: "hands-on testing" briefed a test nobody ran
        # (§ 5/5a UWG, EU fake-review ban).
        "angle": "The criteria that decide quality, explained so a reader can "
                 "judge any pair themselves: optical clarity, frame flex, sweat "
                 "resistance, fogging on cold descents. Say what to look for and "
                 "cite published specs; no first-hand trial may be implied.",
    },
    {
        "keyword": "cycling sunglasses buying guide",
        "volume": 320, "phase": 2,
        "angle": "Decision framework: lens tint vs conditions, fit priority over brand, "
                 "budget tiers (€60 / €120 / €180+), what to skip.",
    },
    {
        "keyword": "road bike glasses comparison",
        "volume": 260, "phase": 2,
        "angle": "Side-by-side spec analysis: weight, lens options, adjustability, "
                 "price-per-feature at €100–€200 tier.",
    },
    {
        "keyword": "best glasses for cycling in sun",
        "volume": 210, "phase": 2,
        "angle": "Bright-light lens guide: smoke vs brown vs orange for different "
                 "sun conditions. When to use which tint.",
    },
    {
        "keyword": "cycling glasses vs sunglasses",
        "volume": 190, "phase": 2,
        "angle": "Why standard sunglasses fail on the bike: peripheral gaps, "
                 "no ventilation, slipping at speed. The 5 key differences.",
    },
    {
        "keyword": "cycling glasses lens colors guide",
        "volume": 150, "phase": 2,
        "angle": "Lens tint decision tree: clear for night/rain, yellow for low light, "
                 "smoke for sun, brown/amber for contrast. When each wins.",
    },
    {
        "keyword": "cycling glasses under 200 euros",
        "volume": 130, "phase": 2,
        "angle": "Premium vs mid-range: what you actually get for €200 vs €120 vs €80. "
                 "Where the real value break-point is.",
    },

    # ── Phase 3: Educational / authority ─────────────────────────────────────
    {
        "keyword": "how to choose cycling glasses",
        "volume": 640, "phase": 3,
        "angle": "Step-by-step decision guide: face shape → fit → lens → conditions → budget. "
                 "The one thing most buyers get wrong.",
    },
    {
        "keyword": "UV protection for cyclists eyes",
        "volume": 260, "phase": 3,
        "angle": "Medical case for eye protection on the bike: UVA/UVB cumulative damage, "
                 "altitude amplification, why cyclists are high-risk.",
    },
    {
        "keyword": "cycling glasses fit guide",
        "volume": 210, "phase": 3,
        "angle": "How to measure your face for cycling glasses. The 3 fit points that "
                 "matter: nose bridge, temple grip, lens coverage.",
    },
    {
        "keyword": "why wear cycling glasses",
        "volume": 180, "phase": 3,
        "angle": "The non-obvious reasons: insects at 35 km/h, UV cumulative damage, "
                 "wind tear reflex affecting vision, gravel spray.",
    },
    {
        "keyword": "cycling glasses for long distance rides",
        "volume": 150, "phase": 3,
        "angle": "Comfort at hour 4+: pressure distribution, ventilation, lens clarity "
                 "fatigue. What fails on 200km rides that's fine on 60km.",
    },
    {
        "keyword": "cycling glasses care and cleaning",
        "volume": 130, "phase": 3,
        "angle": "How to clean cycling lenses without micro-scratching. Storage, "
                 "anti-fog maintenance, when to replace lenses.",
    },
    {
        "keyword": "cycling eye protection importance",
        "volume": 110, "phase": 3,
        "angle": "Eye injuries in cycling: statistics, common causes, how proper "
                 "eyewear prevents the most frequent incidents.",
    },
]


# ── Queue management ──────────────────────────────────────────────────────────

_QUEUE_DIR = os.path.dirname(os.path.abspath(__file__))
EN_USED_LOG = os.path.join(_QUEUE_DIR, "en_keywords_used.json")


def _geo_gap_entries() -> list[dict]:
    """Keywords scripts/geo_gap_keywords.py derived from GEO gaps (questions AI search
    answers without citing Velluto). Appended after the curated list, so they follow
    the current priority (winter until March). Vetoed ones (mail reply) are left out;
    the queue's compatibility, intent and quality-gate rules apply to them as well."""
    try:
        st = json.load(open(os.path.join(_QUEUE_DIR, "data", "geo_gap_keywords.json"),
                            encoding="utf-8"))
    except Exception:
        return []
    known = {k["keyword"].lower() for k in EN_KEYWORDS}
    out = []
    for a in st.get("added", []):
        kw = (a.get("keyword") or "").strip()
        if a.get("status") != "queued" or not kw or kw.lower() in known:
            continue
        rivals = ", ".join(a.get("rivals") or [])
        out.append({
            "keyword": kw, "volume": 0, "phase": 1, "source": "geo_gap",
            "angle": (f"AI search engines ({', '.join(a.get('surfaces') or [])}) answer the "
                      f"buyer question \"{a.get('question', kw)}\" without citing Velluto"
                      + (f"; they cite {rivals} instead" if rivals else "") + ". Answer that "
                      "question directly in the first paragraph (40-70 words, quotable), "
                      "then go deeper with evidenced Velluto facts only. Recommend only "
                      "products Velluto sells that truly fit the question."),
        })
    return out


EN_KEYWORDS.extend(_geo_gap_entries())


def _load_used() -> set:
    if os.path.exists(EN_USED_LOG):
        return set(json.load(open(EN_USED_LOG, encoding="utf-8")))
    return set()


def _save_used(used: set) -> None:
    json.dump(sorted(used), open(EN_USED_LOG, "w", encoding="utf-8"), indent=2)


# Failures logged before this date came from gate rules that have since been corrected
# (negation across clauses, table rows, catalog prices). They must not keep a keyword
# parked: "buy photochromic cycling glasses" had been parked on 3 such days.
GATE_FIXED_ON = "2026-10-19"
MAX_FAILED_DAYS = 3      # distinct days a keyword may fail the gate before it is parked
FAIL_WINDOW_DAYS = 14


def _failed_days(keyword: str) -> int:
    """Distinct recent days on which this keyword was blocked by the quality gate.

    A keyword that fails is never marked used, so the bot retried the same one every
    morning: "gifts for road cyclists" failed on 3 days (6 attempts) and the five
    articles behind it, including the Black Friday ones, waited with it. After
    MAX_FAILED_DAYS failing days it is skipped, so one stubborn keyword costs three
    days instead of the whole queue, and the failure log says why.
    """
    try:
        import datetime
        path = os.path.join(_QUEUE_DIR, "output", "quality_gate_failures.json")
        cutoff = max((datetime.date.today() - datetime.timedelta(days=FAIL_WINDOW_DAYS)).isoformat(),
                     GATE_FIXED_ON)
        days = {str(r.get("checked_at", ""))[:10] for r in json.load(open(path, encoding="utf-8"))
                if isinstance(r, dict) and not r.get("passed")
                and (r.get("primary_keyword") or "").strip().lower() == keyword.strip().lower()
                and str(r.get("checked_at", ""))[:10] >= cutoff}
        return len(days)
    except Exception:
        return 0


def get_next_en_keyword() -> dict | None:
    """Return the next unused, compatible keyword (lowest phase first, then order in
    list), skipping any that has failed the quality gate on MAX_FAILED_DAYS recent days."""
    used = _load_used()
    for kw in sorted(EN_KEYWORDS, key=lambda k: k["phase"]):
        if kw["keyword"] in used or not is_compatible(kw["keyword"]):
            continue
        if not is_high_intent(kw["keyword"]):
            print(f"   ⏭  '{kw['keyword']}' skipped: no buying intent (queue is high-intent only)")
            continue
        if _failed_days(kw["keyword"]) >= MAX_FAILED_DAYS:
            print(f"   ⏭  '{kw['keyword']}' parked: failed the quality gate on "
                  f"{_failed_days(kw['keyword'])} recent days (see output/quality_gate_failures.json)")
            continue
        return kw
    return None


def mark_en_keyword_used(keyword: str) -> None:
    """Mark a keyword as used so it won't be returned again."""
    used = _load_used()
    used.add(keyword)
    _save_used(used)


def get_en_queue_status() -> dict:
    """Return a summary of queue progress."""
    used = _load_used()
    by_phase: dict[str, dict] = {}
    for kw in EN_KEYWORDS:
        p = str(kw["phase"])
        entry = by_phase.setdefault(p, {"total": 0, "done": 0})
        entry["total"] += 1
        if kw["keyword"] in used:
            entry["done"] += 1
    return {
        "total": len(EN_KEYWORDS),
        # only keywords still in the list: `used` also holds retired legacy entries
        "used":  sum(1 for kw in EN_KEYWORDS if kw["keyword"] in used),
        "by_phase": by_phase,
    }


if __name__ == "__main__":
    # Quick CLI check
    status = get_en_queue_status()
    print(f"Queue: {status['total'] - status['used']} remaining / {status['total']} total")
    nxt = get_next_en_keyword()
    if nxt:
        print(f"Next: [{nxt['phase']}] {nxt['keyword']}")
        print(f"  Vol: {nxt['volume']} | Angle: {nxt.get('angle', '')[:80]}")
    else:
        print("Queue exhausted.")
