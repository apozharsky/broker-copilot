"""Tokenisation shared by retrieval and validation."""
from __future__ import annotations

import re

STOPWORDS = frozenset("""
a about above after again all am an and any are as at be because been before being below between both but by can
could did do does doing down during each few for from further had has have having he her here hers him his how i if
in into is it its itself just me more most my myself no nor not now of off on once only or other our ours out over own
same she should so some such than that the their theirs them then there these they this those through to too under
until up very was we were what when where which while who whom why will with would you your yours yourself please
hello hi dear thanks thank regards kind help need want know get got like also still already
""".split())

_IRREGULAR = {
    "withdrawal": "withdraw", "withdrawals": "withdraw", "withdrawn": "withdraw", "withdrew": "withdraw",
    "verification": "verif", "verify": "verif", "verified": "verif", "verifying": "verif", "verifies": "verif",
    "paid": "pay", "funds": "fund", "funding": "fund", "funded": "fund",
    "registration": "regist", "register": "regist", "registered": "regist",
    "documents": "document", "credited": "credit", "received": "receiv", "receive": "receiv",
}


def stem(word: str) -> str:
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    for suf in ("ing", "ed", "es", "s", "ly"):
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            return word[: -len(suf)]
    return word


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    words = re.findall(r"[a-z0-9]+(?:['’][a-z]+)?", text.lower())
    out = []
    for w in words:
        w = w.replace("’", "'")
        if drop_stopwords and w in STOPWORDS:
            continue
        out.append(stem(w))
    return out
