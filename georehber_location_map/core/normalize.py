import re
import unicodedata

_TR_FOLD = str.maketrans({
    "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
})

_NON_ALNUM = re.compile(r"[^a-z0-9]+")

PROVINCE_ALIASES = {
    "afyon": "afyonkarahisar",
    "icel": "mersin",
    "kmaras": "kahramanmaras",
    "maras": "kahramanmaras",
    "urfa": "sanliurfa",
    "antep": "gaziantep",
}


def tr_lower(text):
    return str(text).replace("I", "ı").replace("İ", "i").lower()


def fold(text):
    if text is None:
        return ""
    s = tr_lower(str(text).strip())
    s = s.translate(_TR_FOLD)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return _NON_ALNUM.sub("", s)


def province_candidates(text):
    key = fold(text)
    out = [key]
    if key in PROVINCE_ALIASES:
        out.append(PROVINCE_ALIASES[key])
    if key.endswith("ili") and len(key) > 3:
        base = key[:-3]
        out.append(base)
        if base in PROVINCE_ALIASES:
            out.append(PROVINCE_ALIASES[base])
    return out
