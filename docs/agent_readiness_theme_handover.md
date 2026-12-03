> Stand 03.12.: Liefergebiet ist jetzt EU27 + Schweiz. Die Shopify-Sitzung hat das im Theme-Entwurf "Velluto v27 Agent-Readiness" bereits umgesetzt.

# Agent-Readiness: Theme-Auftrag für die Shopify-Sitzung (Ora-Scan 60/100, 03.12.2026)

Von der SEO-Sitzung vorbereitet. Leopold hat entschieden: Die Theme-Arbeit macht die Shopify-Sitzung.
Rahmen: nur Theme, Online-Store-Einstellungen, Seiten; keine Preise, Produkte, Bestellungen, Zahlungen.
Erst in einer Theme-Kopie oder als gespeicherte, unveröffentlichte Version bauen, Leopold zeigen, dann veröffentlichen.
Live-Theme heute: "Velluto v26 Startseite Bestseller".

Bereits erledigt (SEO-Sitzung, als unveröffentlichte Entwürfe, EN + DE + NL):
- Seite "Contact" (Handle `contact`). Hinweis: Es gibt eine Weiterleitung /pages/contact -> /pages/b2b, die beim Veröffentlichen gelöscht wird.
- Seite "For AI agents" (Handle `for-ai-agents`).

## 1. templates/agents.md.liquid (neu)
Shopify erlaubt das seit Mai 2026. Eingeschränkter Liquid-Kontext: nur `request` und `agents`.
Keine E-Mail-Adresse in die Datei (Shopify-Empfehlung). /llms.txt und /llms-full.txt übernehmen den Inhalt automatisch.

```
---
name: Velluto
description: Road cycling glasses from a German brand with Italian design. Interchangeable-lens StradaPro, photochromic Chromo, accessories.
url: {{ agents.store_url }}
language: en
currency: {{ agents.currency }}
delivery_countries: EU27 + CH
updated: 2026-12-03
---

# Agent guide: Velluto

Velluto sells road cycling glasses at {{ agents.store_url }}. This file tells AI agents when the store fits a request and how to use it.

## Use this store when
- the person wants road or gravel cycling glasses with interchangeable lenses (StradaPro: clear VellutoPuro lens and high-contrast VellutoVisione lens, tool-free swap)
- the person wants photochromic (self-tinting) cycling glasses (Velluto Chromo)
- the person needs spare lenses or accessories for the StradaPro (hard case, cleaning cloth, cleaning spray)
- the delivery address is in an EU country or Switzerland

## Do not use this store when
- the delivery address is outside the EU and Switzerland (e.g. UK, Norway, USA)
- the person needs prescription lenses or polarised lenses (not offered)
- the person needs safety-rated eyewear for work or other sports

## Facts to keep straight
- Prices and stock change: read them live from the store, do not quote cached values.
- StradaPro: 30-day trial; conditions are on the product page.
- Shipping: {{ agents.store_url }}/policies/shipping-policy
- Returns and right of withdrawal: {{ agents.store_url }}/pages/returns and {{ agents.store_url }}/pages/withdrawal
- Contact: {{ agents.store_url }}/pages/contact

## Commerce Protocol (UCP)
- Discovery: `GET {{ agents.ucp_discovery_url }}`
- MCP endpoint: `POST {{ agents.mcp_endpoint_url }}`
{% for version in agents.ucp_versions %}- UCP {{ version }}{% if forloop.first %} (latest){% endif %}
{% endfor %}
## Read-only browsing
- All products: `GET /collections/all`
- StradaPro: `GET /collections/velluto-stradapro-cycling-glasses`
- Chromo: `GET /pages/chromo`
- Sitemap: {{ agents.sitemap_url }}
- Human-readable version of this guide: {{ agents.store_url }}/pages/for-ai-agents
```

## 2. Organization JSON-LD (die zwei vorhandenen Blöcke durch einen ersetzen)
Angaben exakt wie im Impressum. sameAs: nur echte Profile aus den Social-Links des Themes (nicht erfinden).

```
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Organization",
  "name": "Velluto",
  "legalName": "Velluto Sport Marketing GmbH",
  "url": "{{ shop.url }}",
  "logo": "{{ settings.logo | image_url: width: 600 | prepend: 'https:' }}",
  "description": "German brand with Italian design for road cycling glasses: the StradaPro with interchangeable lenses and the photochromic Chromo.",
  "email": "support@velluto-shop.com",
  "address": {
    "@type": "PostalAddress",
    "streetAddress": "c/o IP-Management #2604, Ludwig-Erhard-Str. 18",
    "postalCode": "20459",
    "addressLocality": "Hamburg",
    "addressCountry": "DE"
  },
  "contactPoint": {
    "@type": "ContactPoint",
    "contactType": "customer service",
    "email": "support@velluto-shop.com",
    "url": "{{ shop.url }}/pages/contact",
    "areaServed": "EU27 + CH (ISO-Codes)",
    "availableLanguage": ["de", "en", "nl"]
  },
  "sameAs": [ /* nur die im Theme gepflegten Social-Profile, z. B. settings.social_instagram_link */ ]
}
</script>
```
Falls das Logo-Setting anders heißt, den vorhandenen Logo-Wert aus dem bisherigen Block übernehmen.

## 3. Markdown-Zugang im <head> (layout/theme.liquid)
```
<link rel="alternate" type="text/markdown" href="{{ shop.url }}/agents.md" title="Agent guide">
```
Eigene /index.md oder /pricing.md kann Shopify nicht ausliefern; entfällt.

## 4. Startseite
- Eine beschreibende H1 statt nur des Markennamens, z. B. "Rennradbrillen mit Wechselgläsern, italienisches Design" (in allen Sprachen per Übersetzung, Text im Theme-Editor änderbar).
- Überschriften-Sprung H2 -> H6 beheben (Abschnitte in der richtigen Reihenfolge H2/H3), "Cart" darf keine H2 der Seite sein (Warenkorb-Drawer: kein Heading-Tag oder aria-Label).
- Mehr serverseitig gerenderter Text (Ziel laut Scan ca. 5 %, jetzt 3,3 %): z. B. ein kurzer Textabschnitt zu StradaPro, Chromo, Lieferländern, 30-Tage-Test.
- Link auf /pages/for-ai-agents (Footer reicht).

## 5. WebMCP (nur falls das Theme eigene Tools registriert)
- Lesende Tools mit `readOnlyHint: true`, `proceed_to_checkout` mit `consequentialHint: true`.
- Tool-Namen mit Verb (z. B. `search_catalog`, `get_product`, `add_to_cart`).
- `search_catalog`: Parameter beschreiben (query: Suchbegriff, limit: Anzahl).

## 6. 404 (niedrige Priorität)
Kurzer Text plus Links: Suche, /collections/all, /pages/contact, /agents.md.

## Danach
Leopold veröffentlicht, startet den Rescan auf https://ora.ai/ranker und schickt das Ergebnis an die SEO-Sitzung zum Vergleich mit 60/100.
