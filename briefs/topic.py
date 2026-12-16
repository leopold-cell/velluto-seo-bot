"""Topic classification shared by seo_bot.py and briefs/quality_gate.py."""
import re

_APPAREL_RE = re.compile(
    r"glove|balaclava|sock|jersey|bib|tights|clothing|apparel|accessor|gift|"
    r"handschuh|sturmhaube|socken|trikot|kleidung|geschenk|"
    r"handschoen|bivakmuts|sokken|kleding|cadeau", re.I)
_GLASSES_RE = re.compile(r"glass|sunglass|eyewear|lens|brille|bril\b|gläser|glazen", re.I)


def is_apparel_topic(text: str) -> bool:
    """True for winter apparel/accessory/gift topics that are not about glasses."""
    t = text or ""
    return bool(_APPAREL_RE.search(t)) and not _GLASSES_RE.search(t)
