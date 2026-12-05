"""Conflict search: find names in the firm's People list (and matter client names) that resemble a new name.

It only finds possible matches. Whether any of them is a conflict of interest is the attorney's decision; the
app never clears or blocks anything. It also only sees this system's records, not the attorney's memory, email
or other files.
"""
import re
import unicodedata
from difflib import SequenceMatcher

from .storage import Storage

NOTICE = ("These are possible name matches from this system's records only. They are not a conflict decision. "
          "Review each one and decide; record your conclusion on the matter.")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


def _tokens(s: str) -> list[str]:
    return [t for t in _norm(s).split() if t not in {"and", "the", "of", "executor", "trustee", "successor"}]


def _token_match(q: str, cand: str) -> str | None:
    if q == cand:
        return "exact"
    if len(q) >= 3 and cand.startswith(q):
        return "partial"
    if len(q) >= 4 and len(cand) >= 4 and SequenceMatcher(None, q, cand).ratio() >= 0.8:
        return "similar"
    return None


def _score(query: str, name: str) -> str | None:
    """'exact', 'partial' or 'similar' when every word of the query matches some word of the name."""
    if _norm(query) and _norm(query) == _norm(name):
        return "exact"
    qt, ct = _tokens(query), _tokens(name)
    if not qt or not ct:
        return None
    kinds = []
    for q in qt:
        best = None
        for c in ct:
            k = _token_match(q, c)
            if k == "exact":
                best = "exact"
                break
            if k and best != "partial":
                best = k
        if best is None:
            return None
        kinds.append(best)
    if all(k == "exact" for k in kinds):
        return "exact" if len(qt) == len(ct) else "partial"
    return "similar" if "similar" in kinds else "partial"


def search(store: Storage, name: str) -> dict:
    name = (name or "").strip()
    if len(_norm(name)) < 2:
        return {"query": name, "matches": [], "notice": NOTICE, "searched": 0}
    matters = {m["number"]: m for m in store.list_items("matters")}
    people = store.list_items("people")
    matches = []
    for p in people:
        kind = _score(name, p.get("name") or "")
        if kind:
            m = matters.get(p.get("matter_number"), {})
            matches.append({"source": "People", "name": p.get("name"), "role": p.get("role"),
                            "relationship": p.get("relationship"), "matter_number": p.get("matter_number"),
                            "matter_title": m.get("title"), "matter_status": m.get("status"), "match": kind})
    for m in matters.values():
        kind = _score(name, m.get("client") or "")
        if kind:
            matches.append({"source": "Matters (client name)", "name": m.get("client"), "role": "Client",
                            "relationship": None, "matter_number": m["number"], "matter_title": m.get("title"),
                            "matter_status": m.get("status"), "match": kind})
    order = {"exact": 0, "partial": 1, "similar": 2}
    matches.sort(key=lambda x: (order[x["match"]], x["name"] or "", x["matter_number"] or ""))
    return {"query": name, "matches": matches, "notice": NOTICE, "searched": len(people) + len(matters)}
