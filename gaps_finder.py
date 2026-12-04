"""Reoa's gap finder: where can a volunteer add photos that many people will see?

A request (a volunteer's areas and preferences) -> records -> three ranked lists of places that need a new
photograph: Wikidata items with no image whose articles have no photographs, English Wikipedia articles with no
photographs, and English articles with only one or two. Most-viewed first.

    gaps_collect.py   everything asked of Wikimedia (areas, items, articles, page facts)
    gaps_rank.py      the three lists and the impact figures (no network; tested in tests/test_gaps.py)
    gaps_output.py    CSV, JSON and a plain HTML page
    gaps_pdf.py       the PDF for the volunteer, in Reoa's style
    gaps_jobs.py      background searches for the dashboard (server.py: /api/gaps/...)
    gaps_client.py    the polite, cached API client
    find_gaps.py      the command line

`find_gaps(request, client, reoa_dir)` is the one entry point. It only reads; it never edits a wiki.
"""
from datetime import datetime, timezone

import gaps_collect as collect
import gaps_rank as rank


def _quiet(frac, stage):
    pass


# Rough share of a run spent in each stage: checking the articles takes most of a new area's time. The bar is only
# a guide: a cached area finishes in seconds, and a busy Wikimedia server slows one stage more than another.
STAGES = {"areas": (0.00, 0.05), "around": (0.05, 0.25), "extra": (0.25, 0.32), "classes": (0.32, 0.36),
          "en": (0.36, 0.78), "bn": (0.78, 0.94), "korikath": (0.94, 0.98)}


def _span(progress, stage, label):
    """A callback for one stage: tick(done, total) moves the bar across that stage's share."""
    lo, hi = STAGES[stage]
    progress(lo, label)
    return lambda done, total: progress(lo + (hi - lo) * done / max(total, 1), label)


def collect_records(request, client, reoa_dir, log=print, progress=_quiet):
    country = request.get("country", "Q902")
    tick = _span(progress, "areas", "Finding the areas")
    areas = []
    for i, a in enumerate(request["areas"]):
        areas.append(collect.resolve_area(client, a, country))
        tick(i + 1, len(request["areas"]))
    for a in areas:
        log(f"Area {a['name']!r}: {a['label']} ({a['qid'] or 'no item'}) at {a['lat']:.4f}, {a['lon']:.4f}, "
            f"radius {a['radius_km']} km, found by {a['found_by']}")

    items, article_dist = {}, {}
    tick = _span(progress, "around", "Finding places and articles in each area")
    for n, a in enumerate(areas):
        for qid, it in collect.items_around(client, a).items():
            if qid in items:  # in two areas: keep the nearer one, name both
                prev = items[qid]
                if a["name"] not in prev["area"]:
                    prev["area"] += " / " + a["name"]
                prev["dist_km"] = min(prev["dist_km"], it["dist_km"])
            else:
                items[qid] = it
        around, cut = collect.articles_around(client, a)
        if cut:
            log(f"  Note: over 500 English articles with coordinates within {a['radius_km']} km of {a['name']!r}; "
                f"Wikipedia returns the nearest 500, so the outer ring relies on Wikidata coordinates only")
        for title, d in around.items():
            if title not in article_dist or d < article_dist[title][0]:
                article_dist[title] = (d, a["name"])
        tick(n + 1, len(areas))
    log(f"Wikidata items with coordinates in the areas: {len(items):,}")

    # Articles found by their own coordinates whose item the Wikidata search didn't return
    _span(progress, "extra", "Matching articles to Wikidata")
    linked = {it["enwiki"] for it in items.values() if it["enwiki"]}
    extra_titles = [t for t in article_dist if t not in linked]
    qid_of = collect.items_of_titles(client, extra_titles) if extra_titles else {}
    new_qids = sorted(q for q in set(qid_of.values()) if q not in items)
    if new_qids:
        dist_of = {q: article_dist[t][0] for t, q in qid_of.items()}
        area_of = {q: article_dist[t][1] for t, q in qid_of.items()}
        for qid, it in collect.item_details(client, new_qids, "", dist_of).items():
            it["area"] = area_of.get(qid, "")
            items[qid] = it
    records = list(items.values())
    for t in extra_titles:  # articles with no Wikidata item at all
        if t not in qid_of:
            d, area = article_dist[t]
            records.append({"qid": None, "label": t, "enwiki": t, "area": area, "dist_km": d, "types": []})
    log(f"English articles found by coordinates: {len(article_dist):,} ({len(extra_titles):,} not linked from the "
        f"items above)")

    # Things that can't be photographed as such (people, events, electoral districts, ...), and, if the request
    # names any, the only kinds wanted. Both include subclasses.
    opts = {**rank.DEFAULTS, **(request.get("options") or {})}
    _span(progress, "classes", "Leaving out people, events and electoral areas")
    qids = {r["qid"] for r in records if r.get("qid")}
    excluded = collect.matching_classes(client, qids, opts["exclude_types"])
    wanted = collect.matching_classes(client, qids, opts["include_types"]) if opts["include_types"] else None
    for r in records:
        r["excluded"] = r.get("qid") in excluded or (wanted is not None and r.get("qid") not in wanted)
    log(f"Left out as not photographable or not wanted: {sum(r['excluded'] for r in records):,}")

    en_titles = [r["enwiki"] for r in records if r.get("enwiki") and not r["excluded"]]
    bn_titles = [r["bnwiki"] for r in records if r.get("bnwiki") and not r["excluded"]]
    en = collect.article_facts(client, collect.EN, en_titles,
                               tick=_span(progress, "en", f"Checking {len(en_titles):,} English articles")) if en_titles else {}
    # Bangla lead images too, so "read without an image" counts only articles that really show none
    bn = collect.article_facts(client, collect.BN, bn_titles,
                               tick=_span(progress, "bn", f"Checking {len(bn_titles):,} Bangla articles")) if bn_titles else {}
    for r in records:
        f = en.get(r.get("enwiki")) if r.get("enwiki") else None
        r["en_exists"] = bool(f) and not f["missing"]
        r["en_views"] = f["views_month"] if f else 0
        r["lead_image"] = f["lead_image"] if f else None
        r["photos"] = f["photos"] if f else None
        r["en_files"] = f["files"] if f else []
        b = bn.get(r.get("bnwiki")) if r.get("bnwiki") else None
        r["bn_exists"] = bool(b) and not b["missing"]
        r["bn_views"] = b["views_month"] if b else 0
        r["bn_lead_image"] = b["lead_image"] if b else None
        r["bn_photos"] = b["photos"] if b else None

    for r in records:
        r["korikath"], r["korikath_new_for_en"] = [], []
    return areas, records


def attach_korikath(records, lists, client, reoa_dir, opts, log=print):
    """Korikath photos of each listed subject, and nothing else: Korikath photos already used on the subject's
    English or Bangla article (from Reoa's usage data), and Korikath photos in the subject's Commons category or its
    direct subcategories. Only rows that made the lists are looked up: the order depends on views alone, so this
    keeps a large area from costing thousands of category requests."""
    photos, used_on, snap = collect.load_korikath(reoa_dir)
    log(f"Korikath photos known to Reoa: {len(photos):,} (crawl {snap})")
    shown = {(row["qid"], row["enwiki"]) for rows in lists.values() for row in rows}
    recs = [r for r in records if (r.get("qid"), r.get("enwiki")) in shown]
    in_cat = collect.category_files(client, [r.get("commonscat") for r in recs], depth=opts["category_depth"],
                                    max_subcats=opts.get("max_subcats", 10))
    for r in recs:
        on_pages = (used_on.get((collect.EN, r["enwiki"]), set()) if r.get("enwiki") else set()) | \
                   (used_on.get((collect.BN, r["bnwiki"]), set()) if r.get("bnwiki") else set())
        from_cat = in_cat.get(r.get("commonscat"), set()) & photos
        already = {collect.norm_file(x) for x in r["en_files"]}
        cands = [{"file": t, "source": "used on its Wikipedia article"} for t in sorted(on_pages)] + \
                [{"file": t, "source": "in its Commons category"} for t in sorted(from_cat - on_pages)]
        r["korikath"] = cands
        r["korikath_new_for_en"] = [c for c in cands if c["file"] not in already]
    log(f"Listed subjects with a Korikath photo ready: {sum(1 for r in recs if r['korikath']):,} of {len(recs):,}")
    return snap.replace(".json.gz", "")


def find_gaps(request, client, reoa_dir, log=print, progress=_quiet):
    """progress(fraction, stage) is called as the run goes on, with an approximate fraction from 0 to 1."""
    areas, records = collect_records(request, client, reoa_dir, log, progress)
    opts = {**rank.DEFAULTS, **(request.get("options") or {})}
    lists = rank.build_lists(records, opts)
    crawl = None
    if opts["suggest_existing"]:  # off for now: matching existing Korikath photos to subjects needs more work
        _span(progress, "korikath", "Looking for Korikath photos")
        crawl = attach_korikath(records, lists, client, reoa_dir, opts, log)
        lists = rank.build_lists(records, opts)  # same rows and order, now with their Korikath photos
    progress(0.98, "Ranking")
    return {
        "request": request,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "suggest_existing": bool(opts["suggest_existing"]),
        "reoa_crawl": crawl,
        "areas": areas,
        "impact": rank.impact(records, opts),
        "counts": {
            "records": len(records),
            "items_without_p18": sum(1 for r in records if r.get("qid") and not r.get("p18")),
            "en_articles": sum(1 for r in records if r.get("en_exists")),
            "en_without_lead_image": sum(1 for r in records if r.get("en_exists") and not r.get("photos")),
        },
        "api": {"requests": client.requests, "cache_hits": client.cache_hits},
        "lists": lists,
    }
