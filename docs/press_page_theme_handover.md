# Übergabe an die Shopify-Sitzung: Presse-Seite gestalten + Agent-Dateien

Stand 14.12.2026. Seite: Page/177451368789, Handle `press` (DE `presse`, NL `pers`), UNVERÖFFENTLICHT.
Regeln wie immer: nur Theme/Seiten, alles rückgängig machbar, erst als Entwurf im unveröffentlichten Theme, vor Live-Schaltung zeigen.

## 1. Eigenes Template `templates/page.press.json`
Der Text bleibt im Seiteninhalt (dort sind EN/DE/NL schon übersetzt). Das Template legt nur die Optik drumherum.
Reihenfolge:
1. **Hero:** H1 = Seitentitel, darunter ein Satz aus dem Seiteninhalt. Ein Event-Foto als Hintergrund, falls der Nutzer eins liefert.
2. **Tests als Karten**, im gleichen Stil wie die Startseiten-Sektion `velluto_press_bergauf`:
   - Bergauf: Logo `bergauf-logo-dark.png` (liegt schon im Theme), Zitat „Toller Kontrast und sitzt perfekt.“, Link zum Test.
   - CYCLE YOUR WAY: YouTube-Embed über youtube-nocookie.com, Video `0wrvstB3ruE`, erst nach Klick laden (Datenschutz).
   - Unter beiden Karten sichtbar und nicht kleiner als der Fließtext: „Velluto hat die Brillen für beide Tests kostenlos zur Verfügung gestellt. Inhalt und Urteil liegen allein bei den Autoren.“
3. **Events 2026 als Bildkacheln:** MVC One Night Lago 2026 und Women's Cycling Camp 2026. Fotos nur aus Velluto-eigenem Material (Nutzer liefert sie), keine Fotos von bikedress oder sportingWOMEN ohne deren Erlaubnis.
4. **Teampartner ab 2027:** Volharding Cycling Team, nur Name und Link. Logo erst mit Freigabe des Teams.
5. **Händler:** Enjoy Your Bike und Link auf `/pages/dealers`.
6. **Presseanfragen:** Button zu `/pages/contact`.

Verboten: Sterne, Siegel, „unabhängiger Test“, „offizieller Partner“ (bei MVC heißt es „begleitet“), Teilnehmerzahlen, Höhenmeter (Quellen widersprechen sich), Sport 2000 (kein öffentlicher Link).

Danach: Seite auf das Template `press` umstellen (`templateSuffix`), Screenshot zeigen.

## 1b. Fotos (vom Nutzer am 14.12. in Shopify > Content > Files hochgeladen)
- MVC One Night Lago 2026: `mvc_velluto_gardasee.jpg` (360×480, hoch) und `mvc_velluto_gardasee_2.jpg` (540×360, quer). Beide klein: nur als Kachelbild, nicht als Vollbreiten-Hero.
- Women's Cycling Camp 2026: `sporting_women_gravel_camp_ro_haupten.jpg` (1536×2048). `2FFACEF3-…_ba0ebd0a-….jpg` ist dieselbe Datei doppelt (gleiche Größe) → nicht verwenden.
- Volharding: `vollharding_cycling_team_velluto.png` (517×484) für den Block „Teampartner ab 2027“.
- YouTube: `velluto-youtube-cycleyourway.jpg` (1280×720) als Vorschaubild für den Klick-zum-Laden-Embed.
- `bikedress-logo-crop.png`: nur verwenden, wenn bikedress zugestimmt hat; sonst Textlink.
- Alt-Texte setzen (DE/EN), z. B. „Velluto beim MVC One Night Lago 2026, München–Gardasee“, „Women's Cycling Camp 2026 von sportingWOMEN, Roßhaupten“.

## 2. Agent-Dateien (erst wenn die Seite live ist)
- `templates/agents.md.liquid`: neuer Abschnitt „Press and reviews“:
  „Third-party coverage: bergauf.cc review (April 2026) and the CYCLE YOUR WAY YouTube review. Velluto provided the glasses free of charge for both. Events: MVC One Night Lago 2026, Women's Cycling Camp 2026 (partner). Team partner from 2027: Volharding Cycling Team. Details: /pages/press“
  Nicht „independent“ schreiben, weil die Brillen gestellt waren.
- `llms.txt`-Index: Zeile `- [Press & partners](/pages/press): reviews, events and partners`.
- Organization-JSON-LD: nichts ändern. `sameAs` ist nur für eigene Profile.
