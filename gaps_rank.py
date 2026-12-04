"""Turn collected records into the three ranked lists. No network here, so it can be tested on its own.

    List 1  Wikidata items with no image (P18), whose articles have no photographs    first priority
    List 2  English Wikipedia articles with no photographs                              second priority
    List 3  English Wikipedia articles with only one or two photographs                 third priority

Within each list, higher article views come first: the aim is to put images where most people will see them.
List 1 counts English and Bangla article views together, because a P18 image can show in the infobox of either.

Every row has an action. "place": Korikath already has a photo of the subject, so an editor can add it.
"shoot": Korikath has none yet, so a photographer is needed. Only Korikath photos are ever suggested.


Part of Reoa's gap finder (the dashboard's Where to photograph page); see gaps_finder.py.
"""

# exclude_types and include_types are Wikidata classes; finder.py matches them with their subclasses.
# Excluded by default, because a volunteer can't photograph them as such:
#   Q5 human (portraits need consent and aren't a place to visit), Q1190554 occurrence (events, murders, speeches),
#   Q192611 electoral district, Q17379835 Wikimedia page outside the main knowledge tree (lists, categories, ...)
# suggest_existing: look for Korikath photos that already show the subject ("place" rows). Off for now: matching
# through Commons subcategories also picks up photos of other things in an area. Every row is then "shoot".
DEFAULTS = {"limit": 50, "few_photos": 3, "category_depth": 1, "suggest_existing": False, "walk_km": 1.0,
            "exclude_types": ["Q5", "Q1190554", "Q192611", "Q17379835"], "include_types": []}

# Wikimedia pages that never need a photograph of their own, also caught by exact class (cheap, no query)
NOT_PHOTOGRAPHABLE = {"Q13406463", "Q4167836", "Q4167410", "Q11266439", "Q14204246", "Q15184295"}
SHOW_FILES = 3


def action(cands):
    if cands:
        n = len(cands)
        return "place", f"Korikath has {n} photo{'s' if n != 1 else ''} of this: an editor can add {'one' if n != 1 else 'it'}"
    return "shoot", "No Korikath photo yet: needs a photographer"


def eligible(rec, opts):
    types = set(rec.get("types") or [])
    if rec.get("excluded"):
        return False  # set by finder.py from the class check with subclasses
    if rec.get("ended"):
        return False  # demolished, dissolved or closed: can't be photographed now
    if types & NOT_PHOTOGRAPHABLE or types & set(opts["exclude_types"]):
        return False
    if opts["include_types"] and not types & set(opts["include_types"]):
        return False
    return True


def _row(rec, score, why, cands, suggest=True):
    act, hint = action(cands) if suggest else ("shoot", "New photo needed")
    return {
        "score_views_month": score,
        "views_day": round(score / 30, 1),
        "action": act,
        "label": rec.get("label") or rec.get("enwiki"),
        "qid": rec.get("qid"),
        "enwiki": rec.get("enwiki"),
        "bnwiki": rec.get("bnwiki"),
        "what": ", ".join(rec.get("type_labels") or []) or rec.get("description", ""),
        "area": rec.get("area"),
        "dist_km": rec.get("dist_km"),
        "en_views_month": rec.get("en_views", 0),
        "bn_views_month": rec.get("bn_views", 0),
        "sitelinks": rec.get("sitelinks") or 0,
        "photos_in_article": rec.get("photos"),
        "commonscat": rec.get("commonscat"),
        "korikath_photos": len(cands),
        "korikath_files": [c["file"] for c in cands[:SHOW_FILES]],
        "korikath_sources": [c["source"] for c in cands[:SHOW_FILES]],
        "why": why,
        "hint": hint,
    }


def has_photo(rec):
    """Does any of the subject's Wikipedia articles (English, Bangla) already show a photograph?"""
    return bool(rec.get("photos")) or bool(rec.get("bn_photos"))


def needs_photo(rec):
    """The subject needs a new photograph: its Wikidata item has no image and none of its articles has a photograph,
    or its English article has no photograph at all."""
    return bool((rec.get("qid") and not rec.get("p18") and not has_photo(rec))
                or (rec.get("en_exists") and not rec.get("photos")))


def unseen_views_month(rec):
    """Monthly views of this subject's articles that have no photograph: what a photo would add, once placed."""
    v = 0
    if rec.get("en_exists") and not rec.get("photos"):
        v += rec.get("en_views", 0)
    if rec.get("bn_exists") and not rec.get("bn_photos"):
        v += rec.get("bn_views", 0)
    return v


def impact(records, options=None):
    """The figures for the volunteer, over every gap in the areas (not only the rows shown in the lists).

    A subject needs a photo when its Wikidata item has no image and its articles have no photograph, or its English
    article has no photograph at all (see needs_photo). Its views without a photo are the English and Bangla article
    views where the article has no photograph (60-day average): the views a new photo would reach once it is placed.
    Items with no Wikidata image whose articles already have photos are counted apart: an editor can fill those."""
    opts = {**DEFAULTS, **(options or {})}
    elig = [r for r in records if eligible(r, opts)]
    subs = [r for r in elig if needs_photo(r)]
    month = sum(unseen_views_month(r) for r in subs)
    near = [r for r in subs if r.get("dist_km") is not None and r["dist_km"] <= opts["walk_km"]]
    top = sorted(subs, key=lambda r: -unseen_views_month(r))[:5]
    return {
        "subjects": len(subs),
        "items_without_p18": sum(1 for r in subs if r.get("qid") and not r.get("p18")),
        "articles_without_photo": sum(1 for r in subs if r.get("en_exists") and not r.get("photos")),
        "p18_from_existing": sum(1 for r in elig if r.get("qid") and not r.get("p18") and has_photo(r)),
        "views_day": round(month / 30),
        "views_year": round(month / 30 * 365),
        "views_minute": round(month / 30 / 1440, 1),
        "walk_km": opts["walk_km"],
        "near": len(near),
        "near_views_day": round(sum(unseen_views_month(r) for r in near) / 30),
        "top": [{"label": r.get("label") or r.get("enwiki"), "qid": r.get("qid"), "enwiki": r.get("enwiki"),
                 "bnwiki": r.get("bnwiki"), "commonscat": r.get("commonscat"),
                 "what": ", ".join(r.get("type_labels") or []) or r.get("description", ""),
                 "dist_km": r.get("dist_km"), "area": r.get("area"),
                 "views_day": round(unseen_views_month(r) / 30, 1)} for r in top],
    }


def build_lists(records, options=None):
    """records: one dict per item or article (see finder.collect_records). Returns {list1, list2, list3}.

    Only places that need a new photograph are listed: an article that already has photographs further down isn't
    a gap, even if the top of the article shows only a logo."""
    opts = {**DEFAULTS, **(options or {})}
    recs = [r for r in records if eligible(r, opts)]
    order = lambda row: (-row["score_views_month"], -row["sitelinks"], row["label"] or "")  # noqa: E731

    def n_photos(r):
        n = r.get("photos") or 0
        return f"{n} photograph{'s' if n != 1 else ''}"

    list1 = [_row(r, r.get("en_views", 0) + r.get("bn_views", 0),
                  "Wikidata item has no image, and its Wikipedia articles have no photographs",
                  r.get("korikath") or [], opts["suggest_existing"])
             for r in recs if r.get("qid") and not r.get("p18") and not has_photo(r)]
    list2 = [_row(r, r.get("en_views", 0), "English article has no photographs", r.get("korikath_new_for_en") or [],
                  opts["suggest_existing"])
             for r in recs if r.get("enwiki") and r.get("en_exists") and not r.get("photos")]
    list3 = [_row(r, r.get("en_views", 0), f"English article has only {n_photos(r)}",
                  r.get("korikath_new_for_en") or [], opts["suggest_existing"])
             for r in recs if r.get("enwiki") and r.get("en_exists") and 0 < (r.get("photos") or 0) < opts["few_photos"]]
    return {name: sorted(rows, key=order)[:opts["limit"]]
            for name, rows in (("list1", list1), ("list2", list2), ("list3", list3))}
