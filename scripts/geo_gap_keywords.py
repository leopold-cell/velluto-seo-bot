#!/usr/bin/env python3
"""
GEO gaps → keyword queue, semi-automatic (operator decision 2026-12-28).

geo_gaps.py lists the buyer questions on which ChatGPT, Perplexity or Google's AI
Overviews answer without citing Velluto. Until now that list was only a report. This
step turns, once a week, the top 3 of the ENGLISH gaps into queue keywords:

  1. a question ("What are the best lightweight cycling sunglasses?") is turned into a
     short buyer keyword by a small model; an AI Overview entry already is a keyword
  2. it must pass the queue's own rules: is_compatible() (no polarised, prescription …)
     and is_high_intent() (buying intent only), and must not duplicate a keyword that
     is queued or already published (token overlap)
  3. accepted keywords go to data/geo_gap_keywords.json; en_keyword_queue.py appends
     them to the queue (after the curated entries, so the winter priority stays first)

The operator can veto: reply to the daily report mail ("Velluto SEO/GEO …") with
  streichen <keyword>     (also: raus / skip / veto)
and the keyword leaves the queue before it is written. A keyword that is already
published is not affected.

Runs daily from run.sh: reads vetoes every day, adds keywords at most every 7 days.

Usage:
  python3 scripts/geo_gap_keywords.py            # daily step
  python3 scripts/geo_gap_keywords.py --dry-run  # show what would be added
"""
import datetime as dt
import email
import email.utils
import imaplib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

STATE = os.path.join(ROOT, "data", "geo_gap_keywords.json")
PER_WEEK = 3
GATE_DAYS = 7
DUP_OVERLAP = 0.7
MODEL = "claude-haiku-4-5-20251001"
DRY = "--dry-run" in sys.argv

_VETO = re.compile(r"^(streichen|streiche|raus|skip|veto)\s*:?\s+(.+)$", re.I)
_STOP = {"the", "a", "an", "for", "of", "in", "on", "to", "and", "with", "best", "buy",
         "2026", "2027", "cycling", "road", "bike"}


def _load() -> dict:
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        st = {}
    st.setdefault("added", [])
    st.setdefault("rejected", [])
    st.setdefault("processed_mails", [])
    return st


def _save(st: dict) -> None:
    if DRY:
        return
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    st["rejected"] = st["rejected"][-80:]
    st["processed_mails"] = st["processed_mails"][-200:]
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


_SYN = {"sunglasses": "glasses", "eyewear": "glasses", "shades": "glasses",
        "lenses": "lens", "gloves": "glove", "socks": "sock"}


def _tokens(s: str) -> set:
    """Content words, with synonyms folded so 'lightweight cycling sunglasses' and
    'lightweight cycling glasses' count as the same topic (cannibalisation)."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", (s or "").lower()):
        if w in _STOP:
            continue
        w = _SYN.get(w, w)
        if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "ses")):
            w = w[:-1]                    # alternatives -> alternative
        out.add(_SYN.get(w, w))
    return out


def _published_topics() -> list[str]:
    """Live article handles (data/content_state.json): a topic can be covered by an
    article that was never in the keyword queue (e.g. the POC comparison)."""
    try:
        st = json.load(open(os.path.join(ROOT, "data", "content_state.json"), encoding="utf-8"))
        return [u.rstrip("/").split("/")[-1].replace("-", " ") for u in (st.get("articles") or {})]
    except Exception:
        return []


def _is_dup(kw: str, existing: list[str], contained: bool = False) -> str:
    """Overlap >= DUP_OVERLAP. contained=True (live article titles, which are long):
    the keyword's own words are (almost) all in the title."""
    a = _tokens(kw)
    if not a:
        return "empty"
    for e in existing:
        b = _tokens(e)
        if not b:
            continue
        score = len(a & b) / (len(a) if contained else len(a | b))
        if score >= (0.8 if contained else DUP_OVERLAP):
            return e
    return ""


def _is_question(s: str) -> bool:
    return s.strip().endswith("?") or bool(re.match(
        r"^(how|what|which|why|when|where|who|does|do|is|are|can|should)\b", s.strip(), re.I))


def to_keyword(question: str) -> str:
    """Short English buyer keyword for a question, or '' when Velluto cannot answer it."""
    if not _is_question(question):
        return question.strip().lower()
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(ROOT, ".env"), override=True)
        from anthropic import Anthropic
        client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        msg = client.messages.create(
            model=MODEL, max_tokens=30,
            messages=[{"role": "user", "content": (
                "Turn this buyer question into ONE short English Google search keyword "
                "(3-7 words, lowercase, no question words, no year) that shows buying or "
                "choosing intent, e.g. 'best lightweight cycling sunglasses'. Velluto sells "
                "road cycling glasses (StradaPro with interchangeable lenses, Chromo "
                "photochromic), spare lenses, small accessories and winter cycling apparel "
                "(balaclava, thermal gloves, thermal socks, thermal jersey, bib tights). "
                "If the question is not about something Velluto sells, or has no buying "
                "angle, answer exactly SKIP. Answer with the keyword only.\n\n"
                f"Question: {question}")}])
        out = (msg.content[0].text or "").strip().strip('"').lower()
    except Exception as e:
        print(f"   ⚠️  keyword conversion failed ({str(e)[:80]})")
        return ""
    return "" if (not out or out.startswith("skip")) else out.splitlines()[0][:80]


def read_vetoes(st: dict) -> list[str]:
    """Keywords the operator struck by replying to the daily report. Read-only IMAP."""
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"), override=True)
    user = os.getenv("EMAIL_FROM", "")
    pw = os.getenv("EMAIL_APP_PASS", "").replace(" ", "")
    if not user or not pw:
        return []
    from seeding_feedback import _decode, _text, _QUOTE_START
    mine = {a.lower() for a in (user, os.getenv("EMAIL_TO", "")) if a}
    since = (dt.date.today() - dt.timedelta(days=21)).strftime("%d-%b-%Y")
    found = []
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com")
        m.login(user, pw)
        m.select("INBOX", readonly=True)
        typ, data = m.search(None, f'(SINCE {since} SUBJECT "Velluto SEO/GEO")')
        for num in (data[0].split() if typ == "OK" else []):
            typ, raw = m.fetch(num, "(RFC822)")
            if typ != "OK":
                continue
            msg = email.message_from_bytes(raw[0][1])
            mid = (msg.get("Message-ID") or "").strip()
            subj = _decode(msg.get("Subject")).lower()
            sender = email.utils.parseaddr(msg.get("From", ""))[1].lower()
            if not subj.startswith(("re:", "aw:")) or sender not in mine \
                    or mid in st["processed_mails"]:
                continue
            for line in _text(msg).splitlines():
                line = line.strip()
                if _QUOTE_START.match(line):
                    break
                v = _VETO.match(line)
                if v:
                    found.append(v.group(2).strip().strip("„“\"'").lower())
            st["processed_mails"].append(mid)
        m.logout()
    except Exception as e:
        print(f"   GEO-Lücken: Postfach nicht lesbar ({str(e)[:80]})")
    return found


def main() -> None:
    import en_keyword_queue as q
    st = _load()
    today = dt.date.today()

    # 0. queued keywords that duplicate a live article (checked daily, the queue may lag)
    pub = _published_topics()
    for a in st["added"]:
        if a["status"] == "queued":
            dup = _is_dup(a["keyword"], pub, contained=True)
            if dup:
                a["status"] = "duplicate"
                a["duplicate_of"] = dup
                print(f"   ⏭  aus der Queue (Artikel existiert: {dup}): {a['keyword']}")

    # 1. vetoes (daily)
    for v in read_vetoes(st):
        for a in st["added"]:
            if a["status"] == "queued" and (a["keyword"] == v or v in a["keyword"]):
                a["status"] = "vetoed"
                a["vetoed"] = today.isoformat()
                print(f"   ✗ gestrichen (Mail-Antwort): {a['keyword']}")

    # 2. weekly additions
    last = st.get("last_run")
    if last and (today - dt.date.fromisoformat(last)).days < GATE_DAYS and not DRY:
        _save(st)
        print("   GEO-Lücken → Queue: diese Woche schon gelaufen")
        return
    from geo_gaps import collect_gaps
    gaps = collect_gaps().get("en", [])
    used = list(q._load_used())
    existing = [k["keyword"] for k in q.EN_KEYWORDS if k.get("source") != "geo_gap"] \
        + used + _published_topics()
    seen_q = {a["question"] for a in st["added"]} | {r["question"] for r in st["rejected"]}
    added = []
    for g in gaps:
        if len(added) >= PER_WEEK:
            break
        question = g["question"]
        if question in seen_q:
            continue
        kw = to_keyword(question)
        reason = ""
        if not kw:
            reason = "kein Velluto-Produkt / keine Kaufabsicht"
        elif not q.is_compatible(kw):
            reason = "Produkt nicht im Sortiment"
        elif not q.is_high_intent(kw):
            reason = "keine Kaufabsicht"
        else:
            dup = (_is_dup(kw, existing + [a["keyword"] for a in added])
                   or _is_dup(kw, _published_topics(), contained=True))
            if dup:
                reason = (f"Thema existiert schon ('{dup}'): fehlt nicht als Artikel, "
                          "wird nur nicht zitiert")
        if reason:
            st["rejected"].append({"date": today.isoformat(), "question": question,
                                   "keyword": kw, "reason": reason})
            print(f"   ⏭  {question[:60]} → {kw or '-'}: {reason}")
            continue
        entry = {"keyword": kw, "question": question, "surfaces": g.get("surfaces", []),
                 "misses": g.get("misses"), "runs": g.get("runs"),
                 "rivals": g.get("rivals", []), "added": today.isoformat(),
                 "status": "queued"}
        added.append(entry)
        print(f"   ✓ {kw}   ← {question[:60]} ({', '.join(entry['surfaces'])})")
    st["added"].extend(added)
    st["last_run"] = today.isoformat()
    _save(st)
    print(f"   GEO-Lücken → Queue: {len(added)} neu" + (" (dry-run)" if DRY else ""))


if __name__ == "__main__":
    main()
