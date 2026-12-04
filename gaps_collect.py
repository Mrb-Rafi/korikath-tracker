"""Collect everything about a request's areas: where they are, the Wikidata items and English Wikipedia articles in
them, and the facts the ranking needs (P18, lead image, photos in the article, page views, Korikath photos of the
subject).

Each function takes the Client and returns plain dicts, so the ranking can be tested without the network.


Part of Reoa's gap finder (the dashboard's Where to photograph page); see gaps_finder.py.
"""
import re

WD = "www.wikidata.org"
EN = "en.wikipedia.org"
BN = "bn.wikipedia.org"
COMMONS = "commons.wikimedia.org"
PHOTO_EXT = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".gif")
# A photograph in an article: JPEG, TIFF or WebP, or a PNG whose name doesn't say it is a logo, seal, map and so on.
# SVG and GIF are almost always logos, maps, icons and diagrams. Logos are often the only image at the top of an
# article (and non-free, so Wikipedia's "page image" skips them), so the top image alone can't tell whether an
# article needs a photo.
NOT_A_PHOTO = re.compile(r"logo|seal|emblem|flag|icon|map|symbol|coat[ _]of[ _]arms|insignia|signature|crest|badge",
                         re.IGNORECASE)


def is_photo(name):
    n = name.lower()
    if n.endswith((".jpg", ".jpeg", ".tif", ".tiff", ".webp")):
        return True
    return n.endswith(".png") and not NOT_A_PHOTO.search(n)


def _chunks(seq, n=50):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _claim_ids(claims, prop):
    return [c["mainsnak"].get("datavalue", {}).get("value", {}).get("id")
            for c in claims.get(prop, []) if c.get("mainsnak", {}).get("datavalue")]


DEFAULT_RADIUS_KM = 5.0


class AreaNotFound(Exception):
    """An area name that couldn't be placed. `candidates` lists near-misses to choose from."""

    def __init__(self, name, candidates):
        self.name, self.candidates = name, candidates
        lines = [f"Couldn't place the area {name!r}."]
        if candidates:
            lines.append("The searches found these, none usable as they are (if a Wikidata one is the right place, "
                         "put its Q-number in \"qid\"):")
            lines += [f"  {c}" for c in candidates[:8]]
        lines.append('Or give its position: "coords": "23.7380, 90.4140", a Google Maps link in "coords", '
                     'or "lat" and "lon".')
        super().__init__("\n".join(lines))


COORD_PATTERNS = (
    r"@(-?\d+\.\d+),\s*(-?\d+\.\d+)",          # Google Maps: .../@23.7380,90.4140,17z
    r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)",          # Google Maps place links
    r"[?&](?:q|query|ll)=(-?\d+\.\d+),\s*(-?\d+\.\d+)",  # ?q=23.7380,90.4140
    r"^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$",  # plain "23.7380, 90.4140"
)


def parse_coords(text):
    """'23.738, 90.414' or a Google Maps link -> (lat, lon), or None."""
    import re
    for pat in COORD_PATTERNS:
        m = re.search(pat, text or "")
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return lat, lon
    return None


def _entities(client, ids, props="claims|labels|descriptions"):
    ents = {}
    for chunk in _chunks(ids):
        ents.update(client.action(WD, action="wbgetentities", ids="|".join(chunk), props=props,
                                  languages="en|bn").get("entities", {}))
    return ents


def _label(e, qid):
    return (e.get("labels", {}).get("en") or e.get("labels", {}).get("bn") or {}).get("value", qid)


def _coord(claims):
    return next((c["mainsnak"]["datavalue"]["value"] for c in claims.get("P625", [])
                 if c.get("mainsnak", {}).get("datavalue")), None)


def resolve_area(client, area, country="Q902"):
    """An area from the request -> {name, qid, label, lat, lon, radius_km, found_by}.

    In order: "lat"/"lon" or "coords" (numbers or a Google Maps link); a Wikidata "qid"; a "name" searched on
    Wikidata in English and Bangla (items in the country with coordinates); the same name searched on English and
    Bangla Wikipedia, using the article's coordinates. If all fail, AreaNotFound lists near matches and asks for
    a position."""
    radius = float(area.get("radius_km", DEFAULT_RADIUS_KM))
    name = area.get("name", "")
    pos = (float(area["lat"]), float(area["lon"])) if "lat" in area and "lon" in area else parse_coords(
        area.get("coords", ""))
    if area.get("coords") and not pos:
        raise AreaNotFound(name or area["coords"], [f"Couldn't read coordinates from {area['coords']!r}"])
    if pos:
        return {"name": name or f"{pos[0]:.4f}, {pos[1]:.4f}", "qid": area.get("qid"), "label": name or "position",
                "lat": pos[0], "lon": pos[1], "radius_km": radius, "found_by": "coordinates"}

    candidates = []
    ids = [area["qid"]] if area.get("qid") else []
    if not ids and name:
        for lang in ("en", "bn"):
            r = client.action(WD, action="wbsearchentities", search=name, language=lang, uselang=lang,
                              type="item", limit="50")
            ids += [s["id"] for s in r.get("search", []) if s["id"] not in ids]
    ents = _entities(client, ids) if ids else {}
    for qid in ids:
        e = ents.get(qid, {})
        claims = e.get("claims", {})
        in_country = not country or country in _claim_ids(claims, "P17")
        coord = _coord(claims)
        if in_country and coord:
            return {"name": name or _label(e, qid), "qid": qid, "label": _label(e, qid), "lat": coord["latitude"],
                    "lon": coord["longitude"], "radius_km": radius, "found_by": "Wikidata"}
        desc = (e.get("descriptions", {}).get("en") or {}).get("value", "")
        why = "no coordinates" if in_country else "not in the country"
        candidates.append(f"{qid}  {_label(e, qid)}  ({desc or 'no description'}; {why})")

    # Fallback: an English or Bangla Wikipedia article with that name and coordinates, whose item is in the country
    if name and not area.get("qid"):
        for host in (EN, BN):
            hits = client.action(host, action="query", list="search", srsearch=name, srlimit="5",
                                 srnamespace="0").get("query", {}).get("search", [])
            titles = [h["title"] for h in hits]
            if not titles:
                continue
            pages = client.query_all(host, prop="coordinates|pageprops", ppprop="wikibase_item", coprimary="primary",
                                     titles="|".join(titles), redirects="1")
            pages.pop("#map", None)
            pages.pop("#redirects", None)
            found = {t: p for t, p in pages.items() if p.get("coordinates")}
            item_ents = _entities(client, [p["pageprops"]["wikibase_item"] for p in found.values()
                                           if p.get("pageprops", {}).get("wikibase_item")], props="claims")
            for t in titles:
                p = found.get(t)
                if not p:
                    candidates.append(f"{host}: {t}  (no coordinates)")
                    continue
                qid = p.get("pageprops", {}).get("wikibase_item")
                claims = item_ents.get(qid, {}).get("claims", {}) if qid else {}
                if country and country not in _claim_ids(claims, "P17"):
                    candidates.append(f"{host}: {t}  (not in the country)")
                    continue
                c = p["coordinates"][0]
                return {"name": name, "qid": qid, "label": t, "lat": c["lat"], "lon": c["lon"], "radius_km": radius,
                        "found_by": f"{host} article coordinates"}
    raise AreaNotFound(name or area.get("qid", "?"), candidates)


ITEMS_AROUND = """
SELECT ?item (COALESCE(SAMPLE(?labelEn_), SAMPLE(?labelBn_)) AS ?label) (SAMPLE(?desc_) AS ?desc) (MIN(?dist_) AS ?dist)
       (SAMPLE(?image_) AS ?image) (SAMPLE(?enwiki_) AS ?enwiki) (SAMPLE(?bnwiki_) AS ?bnwiki)
       (SAMPLE(?sitelinks_) AS ?sitelinks) (SAMPLE(?commonscat_) AS ?commonscat) (SAMPLE(?ended_) AS ?ended)
       (GROUP_CONCAT(DISTINCT ?type_; separator="|") AS ?types)
       (GROUP_CONCAT(DISTINCT ?typeLabel_; separator="|") AS ?typeLabels)
WHERE {
  SERVICE wikibase:around {
    ?item wdt:P625 ?coord .
    bd:serviceParam wikibase:center "Point(%(lon)s %(lat)s)"^^geo:wktLiteral ;
                    wikibase:radius "%(radius)s" ;
                    wikibase:distance ?dist_ .
  }
  OPTIONAL { ?item rdfs:label ?labelEn_ . FILTER(LANG(?labelEn_) = "en") }
  OPTIONAL { ?item rdfs:label ?labelBn_ . FILTER(LANG(?labelBn_) = "bn") }
  OPTIONAL { ?item schema:description ?desc_ . FILTER(LANG(?desc_) = "en") }
  OPTIONAL { ?item wdt:P18 ?image_ }
  OPTIONAL { ?enwiki_ schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> }
  OPTIONAL { ?bnwiki_ schema:about ?item ; schema:isPartOf <https://bn.wikipedia.org/> }
  OPTIONAL { ?item wikibase:sitelinks ?sitelinks_ }
  OPTIONAL { ?item wdt:P373 ?commonscat_ }
  OPTIONAL { ?item wdt:P576 ?ended_ }
  OPTIONAL { ?item wdt:P31 ?type_ . OPTIONAL { ?type_ rdfs:label ?typeLabel_ . FILTER(LANG(?typeLabel_) = "en") } }
}
GROUP BY ?item
"""


def matching_classes(client, qids, classes):
    """The items among qids that are an instance of any of the classes or of a subclass of them (P31/P279*)."""
    if not qids or not classes:
        return set()
    found = set()
    vals = " ".join(f"wd:{c}" for c in classes)
    for chunk in _chunks(sorted(qids), 200):
        rows = client.sparql(
            "SELECT DISTINCT ?item WHERE { VALUES ?item { %s } VALUES ?cls { %s } ?item wdt:P31/wdt:P279* ?cls }"
            % (" ".join(f"wd:{q}" for q in chunk), vals))
        found |= {_val(r, "item").rsplit("/", 1)[1] for r in rows["results"]["bindings"]}
    return found


def _val(row, k):
    return row.get(k, {}).get("value")


def items_around(client, area):
    """Wikidata items with coordinates within the area's radius."""
    q = ITEMS_AROUND % {"lat": area["lat"], "lon": area["lon"], "radius": area["radius_km"]}
    rows = client.sparql(q)["results"]["bindings"]
    items = {}
    for r in rows:
        qid = _val(r, "item").rsplit("/", 1)[1]
        en = _val(r, "enwiki")
        bn = _val(r, "bnwiki")
        items[qid] = {
            "qid": qid,
            "label": _val(r, "label") or qid,
            "description": _val(r, "desc") or "",
            "dist_km": round(float(_val(r, "dist") or 0), 2),
            "area": area["name"],
            "p18": (_val(r, "image") or "").rsplit("/", 1)[-1] or None,
            "enwiki": _title_from_url(en) if en else None,
            "bnwiki": _title_from_url(bn) if bn else None,
            "sitelinks": int(_val(r, "sitelinks") or 0),
            "commonscat": _val(r, "commonscat"),
            "ended": bool(_val(r, "ended")),
            "types": [t.rsplit("/", 1)[1] for t in (_val(r, "types") or "").split("|") if t],
            "type_labels": [t for t in (_val(r, "typeLabels") or "").split("|") if t],
        }
    return items


def _title_from_url(url):
    import urllib.parse
    return urllib.parse.unquote(url.rsplit("/wiki/", 1)[1]).replace("_", " ")


def articles_around(client, area):
    """English Wikipedia articles whose own coordinates fall within the radius (catches articles whose Wikidata
    item has no coordinates)."""
    radius_m = min(10000, int(area["radius_km"] * 1000))
    d = client.action(EN, action="query", list="geosearch", gscoord=f"{area['lat']}|{area['lon']}",
                      gsradius=str(radius_m), gslimit="500", gsnamespace="0")
    found = {g["title"]: round(g["dist"] / 1000, 2) for g in d.get("query", {}).get("geosearch", [])}
    # geosearch returns at most 500, nearest first; past that the outer ring is cut off (the Wikidata search
    # still covers it for articles whose item has coordinates)
    return found, len(found) >= 500


def items_of_titles(client, titles):
    """English Wikipedia title -> Wikidata id."""
    out = {}
    for chunk in _chunks(titles):
        pages = client.query_all(EN, prop="pageprops", ppprop="wikibase_item", titles="|".join(chunk),
                                 redirects="1")
        for t, p in pages.items():
            if not t.startswith("#") and p.get("pageprops", {}).get("wikibase_item"):
                out[t] = p["pageprops"]["wikibase_item"]
    return out


def item_details(client, qids, area_name, dist_of):
    """Items found through an article but not by the Wikidata search: fetch the same fields."""
    items = {}
    for chunk in _chunks(qids):
        ents = client.action(WD, action="wbgetentities", ids="|".join(chunk), props="claims|labels|descriptions|sitelinks",
                             languages="en|bn", sitefilter="enwiki|bnwiki").get("entities", {})
        for qid, e in ents.items():
            if "missing" in e:
                continue
            claims = e.get("claims", {})
            p18 = next((c["mainsnak"]["datavalue"]["value"] for c in claims.get("P18", [])
                        if c.get("mainsnak", {}).get("datavalue")), None)
            cat = next((c["mainsnak"]["datavalue"]["value"] for c in claims.get("P373", [])
                        if c.get("mainsnak", {}).get("datavalue")), None)
            sl = e.get("sitelinks", {})
            items[qid] = {
                "qid": qid,
                "label": (e.get("labels", {}).get("en") or e.get("labels", {}).get("bn") or {}).get("value", qid),
                "description": (e.get("descriptions", {}).get("en") or {}).get("value", ""),
                "dist_km": dist_of.get(qid, 0.0),
                "area": area_name,
                "p18": p18.replace(" ", "_") if p18 else None,
                "enwiki": (sl.get("enwiki") or {}).get("title"),
                "bnwiki": (sl.get("bnwiki") or {}).get("title"),
                "sitelinks": None,  # filled below from a cheap count
                "commonscat": cat,
                "ended": bool(claims.get("P576")),
                "types": _claim_ids(claims, "P31"),
                "type_labels": [],
            }
    # Sitelink counts without downloading every sitelink: one SPARQL query for the lot
    if items:
        values = " ".join(f"wd:{q}" for q in items)
        rows = client.sparql(f"SELECT ?item ?n WHERE {{ VALUES ?item {{ {values} }} ?item wikibase:sitelinks ?n }}")
        for r in rows["results"]["bindings"]:
            items[_val(r, "item").rsplit("/", 1)[1]]["sitelinks"] = int(_val(r, "n"))
    return items


def article_facts(client, host, titles, with_images=True, tick=None):
    """Per article: monthly views (60-day average x 30), lead image (page image), and the number of photos used.

    Photos are files with photo extensions; icons are mostly SVG and are not counted."""
    facts = {}
    props = "pageviews|pageimages|images" if with_images else "pageviews"
    chunks = list(_chunks(titles))
    for n, chunk in enumerate(chunks):
        if tick:
            tick(n, len(chunks))
        params = {"prop": props, "pvipdays": "60", "titles": "|".join(chunk), "redirects": "1"}
        if with_images:
            params.update(piprop="name", imlimit="max")
        pages = client.query_all(host, **params)
        alias = pages.pop("#map", {})
        redirects = pages.pop("#redirects", {})
        for t, p in pages.items():
            views = [v for v in (p.get("pageviews") or {}).values() if v is not None]
            facts[t] = {
                "missing": "missing" in p,
                "views_month": round(sum(views) / len(views) * 30) if views else 0,
                "lead_image": p.get("pageimage"),
                "photos": sum(1 for i in p.get("images", []) if is_photo(i["title"])),
                "files": sorted({i["title"].split(":", 1)[1] for i in p.get("images", [])}),
            }
        for src, dst in alias.items():  # titles asked for under another spelling, or that redirect
            hops = [src]
            while dst in alias:
                hops.append(dst)
                dst = alias[dst]
            if any(h in redirects for h in hops):
                # The title is only a redirect to another article: the subject has no article of its own, and the
                # target's views and images belong to that other subject
                facts[src] = {"missing": True, "redirect_to": dst, "views_month": 0, "lead_image": None,
                              "photos": None, "files": []}
            elif dst in facts:
                facts[src] = facts[dst]
    return facts


def norm_file(name):
    """'File:Foo_bar.jpg' or 'foo bar.jpg' -> 'Foo bar.jpg' (how titles compare)."""
    name = name.split(":", 1)[1] if name.lower().startswith(("file:", "image:")) else name
    name = name.replace("_", " ").strip()
    return name[:1].upper() + name[1:]


def load_korikath(reoa_dir=None):
    """From Reoa's saved data (read-only): the Korikath photos, and which pages use which Korikath file.

    Returns (photos, used_on): photos is a set of normalized file names (photo formats only, so maps and diagrams
    are never suggested as photos); used_on maps (wiki host, page title with spaces) -> set of file names."""
    import gzip
    import json
    from pathlib import Path
    d = Path(reoa_dir) if reoa_dir else Path(__file__).resolve().parent
    snaps = sorted((d / "snapshots").glob("*.json.gz"))
    if not snaps:
        raise FileNotFoundError(f"No Reoa crawl in {d / 'snapshots'}; set reoa_dir in the request")
    with gzip.open(snaps[-1], "rt", encoding="utf-8") as f:
        files = json.load(f)["files"]
    title_of = {pid: norm_file(x["title"]) for pid, x in files.items()}
    photos = {t for t in title_of.values() if t.lower().endswith(PHOTO_EXT)}
    used_on = {}
    usage = d / "usage.json.gz"
    if usage.exists():
        with gzip.open(usage, "rt", encoding="utf-8") as f:
            for pid, uses in json.load(f)["files"].items():
                t = title_of.get(pid)
                if t in photos:
                    for wiki, ns, page in uses:
                        used_on.setdefault((wiki, page.replace("_", " ")), set()).add(t)
    return photos, used_on, snaps[-1].name


def _list_all(client, host, list_name, **params):
    out, cont = [], {}
    while True:
        d = client.action(host, action="query", list=list_name, **params, **cont)
        out += d.get("query", {}).get(list_name, [])
        if "continue" not in d:
            return out
        cont = d["continue"]


def category_files(client, categories, depth=1, max_subcats=10):
    """Commons category -> the files in it and in its subcategories down to `depth` (at most `max_subcats`
    subcategories per category, so a huge tree can't run away)."""
    out = {}
    for cat in sorted({c for c in categories if c}):
        found, level = set(), ["Category:" + cat]
        for d in range(depth + 1):
            nxt = []
            for c in level:
                members = _list_all(client, COMMONS, "categorymembers", cmtitle=c,
                                    cmtype="file|subcat" if d < depth else "file", cmlimit="max")
                found |= {norm_file(m["title"]) for m in members if m["ns"] == 6}
                nxt += [m["title"] for m in members if m["ns"] == 14][:max_subcats]
            level = nxt
        out[cat] = found
    return out

