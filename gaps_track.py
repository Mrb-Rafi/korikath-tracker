"""What has the gap finder added to Project Korikath? Follow-up of every place the gap finder has suggested.

Every place in a search's lists (gaps/output/*/result.json) is a suggestion, made at that search's time. A place
suggested by several searches counts once, from its earliest search. A check looks at each place now:

  - its Wikidata image (P18), for places suggested because their Wikidata entry had no image (list 1)
  - the photographs in its English article, and in its Bangla article for list 1 places

and decides, with the rules in `outcome()`:

  filled with a Korikath photo   a Korikath photo is there now that wasn't when the place was suggested
  filled by someone else         the gap is closed, but not with a Korikath photo
  open                           still no photo

"New since the suggestion" is certain for a page that had no photographs when suggested: any photo on it now came
later. For a page that already had one or two (list 3), a Korikath photo counts only if Reoa's usage log shows it was
added after the suggestion, or the file was uploaded after it.

For every Korikath photo placed on an article, the views are the article's page views (user agents, Wikimedia's
pageviews API) from the day the photo appeared (the usage log's time, else the upload time, else the first check
that saw it) to yesterday. These are views of a page that shows the photo, not proof that each reader looked at it,
so they are approximate. Wikidata images count as images set, with no views of their own: where an infobox shows
the Wikidata image, the photo appears on that article and is counted there.

What this can show is that a gap was filled after it was suggested, not that the suggestion caused it.

Every finished search appends its suggestions to gaps/suggestions.jsonl (record_suggestions), which is never
rewritten, so running a search again doesn't move the date its places were first suggested. Results go to
gaps/tracking.json. Placements already seen keep their first-seen time across checks.

    python find_gaps.py --track      run a check (the dashboard's "Check now" does the same)

A check also runs by itself after every crawl that checks on-wiki usage (the daily quick check and the weekly full
crawl; tracker.follow_up_gaps), right after the usage log is brought up to date.
"""
import csv
import gzip
import json
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import gaps_collect as collect

BASE = Path(__file__).resolve().parent
GAPS = BASE / "gaps"
OUTPUT = GAPS / "output"
TRACKING = GAPS / "tracking.json"
LEDGER = GAPS / "suggestions.jsonl"
WD = "www.wikidata.org"


def _utc(s):
    """ISO time (with Z or offset) -> aware datetime, or None."""
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


# ---- What was suggested ------------------------------------------------------------------------------------------

KEEP = ("qid", "label", "enwiki", "bnwiki", "what", "area", "photos_in_article", "views_day")


def record_suggestions(result, stem, ledger=LEDGER):
    """Append a finished search's suggestions to the ledger (one JSON line per listed place)."""
    ledger = Path(ledger)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with open(ledger, "a", encoding="utf-8", newline="\n") as f:
        for lst in ("list1", "list2", "list3"):
            for row in (result.get("lists") or {}).get(lst, []):
                f.write(json.dumps({"at": result.get("generated_at"), "search": stem, "list": lst,
                                    "row": {k: row.get(k) for k in KEEP}}, ensure_ascii=False) + "\n")


def _ledger_rows(output_dir, ledger):
    """(time, search, list, row) for every suggestion. The ledger is started from the saved results the first time."""
    ledger = Path(ledger)
    if not ledger.exists():
        for f in sorted(Path(output_dir).glob("*/result.json")):
            try:
                record_suggestions(json.loads(f.read_text(encoding="utf-8")), f.parent.name, ledger)
            except (OSError, ValueError):
                continue
    found = []
    if ledger.exists():
        with open(ledger, encoding="utf-8") as f:
            for line in f:
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                found.append((x.get("at"), x.get("search"), x.get("list"), x.get("row") or {}))
    return found


def load_suggestions(output_dir=OUTPUT, ledger=LEDGER):
    """{key: subject} for every place ever suggested. The baseline comes from the earliest search that listed the
    place: which pages had no photographs then, and which had one or two."""
    found = _ledger_rows(output_dir, ledger)
    found.sort(key=lambda x: x[0] or "")
    subjects = {}
    for when, stem, lst, row in found:
        key = row.get("qid") or ("en:" + (row.get("enwiki") or ""))
        s = subjects.get(key)
        if s is None:
            s = subjects[key] = {
                "key": key, "label": row.get("label"), "qid": row.get("qid"), "enwiki": row.get("enwiki"),
                "bnwiki": row.get("bnwiki"), "what": row.get("what"), "area": row.get("area"),
                "suggested_at": when, "first_search": stem, "searches": [],
                # baseline, from the earliest search
                "wd_gap": False, "en_none": False, "bn_none": False, "en_few": False,
            }
        if stem not in s["searches"]:
            s["searches"].append(stem)
        if when != s["suggested_at"]:
            continue  # later searches add their name, but not their baseline
        if lst == "list1":
            s["wd_gap"] = s["en_none"] = True
            s["bn_none"] = bool(row.get("bnwiki"))
        elif lst == "list2":
            s["en_none"] = True
        elif lst == "list3":
            s["en_few"] = True
    for s in subjects.values():
        if s["en_none"]:
            s["en_few"] = False
    return subjects


# ---- Deciding what changed (pure; tested in tests/test_gaps.py) ----------------------------------------------------

def outcome(subject, now, korikath, uploaded_at, added_at, first_seen, checked_at):
    """The state of one suggested place now.

    subject      from load_suggestions
    now          {"p18": [files], "en_exists", "en_photos", "en_files": [files], "bn_exists", "bn_photos",
                  "bn_files": [files]}, file names normalized (collect.norm_file)
    korikath     set of Korikath photo names
    uploaded_at  {file: datetime of upload}
    added_at     {(wiki host, page title, file): datetime the usage log saw it added}
    first_seen   {(page id, file): datetime an earlier check first saw it}
    checked_at   datetime of this check

    Returns {status, closed: [what], placements: [{page, wiki, title, file, new_upload, at, source}]}."""
    t0 = _utc(subject["suggested_at"])
    closed, placements = [], []

    def when(wiki, title, f, page_id):
        """When a Korikath photo appeared on a page: the usage log, else its upload (if after the suggestion),
        else the first check that saw it."""
        logged = added_at.get((wiki, title, f))
        if logged and logged >= t0:
            return logged, "usage log"
        up = uploaded_at.get(f)
        if up and up >= t0:
            return up, "upload date"
        return first_seen.get((page_id, f)) or checked_at, "first seen by a check"

    def place(page_id, wiki, title, f):
        at, source = when(wiki, title, f, page_id)
        up = uploaded_at.get(f)
        placements.append({"page": page_id, "wiki": wiki, "title": title, "file": f, "at": _iso(at), "source": source,
                           "new_upload": bool(up and up >= t0)})

    # Wikidata image, for places suggested because it had none
    if subject["wd_gap"] and now.get("p18"):
        closed.append("wikidata")
        for f in now["p18"]:
            if f in korikath:
                place("wd:" + subject["qid"], WD, subject["qid"], f)

    for lang, host, title_key in (("en", collect.EN, "enwiki"), ("bn", collect.BN, "bnwiki")):
        title = subject.get(title_key)
        if not title or not now.get(f"{lang}_exists"):
            continue
        files = now.get(f"{lang}_files") or []
        mine = [f for f in files if f in korikath]
        page_id = f"{lang}:{title}"
        if subject.get(f"{lang}_none"):
            # the page had no photographs when suggested: any photo now is new
            if now.get(f"{lang}_photos"):
                closed.append(lang)
                for f in mine:
                    place(page_id, host, title, f)
        elif lang == "en" and subject.get("en_few"):
            # it had one or two: count a Korikath photo only with proof it came later
            for f in mine:
                logged = added_at.get((host, title, f))
                up = uploaded_at.get(f)
                if (logged and logged >= t0) or (up and up >= t0):
                    place(page_id, host, title, f)
            if any(p["page"] == page_id for p in placements):
                closed.append(lang)

    status = "korikath" if placements else ("others" if closed else "open")
    return {"status": status, "closed": closed, "placements": placements}


def totals(subjects):
    """Sums over all suggested places (each once)."""
    t = {"suggested": len(subjects), "korikath": 0, "others": 0, "open": 0, "wikidata_images": 0,
         "article_usages": 0, "new_photos": 0, "views_since": 0, "views_day_now": 0}
    new_files = set()
    for s in subjects.values():
        st = s.get("now_state", {})
        t[st.get("status", "open")] += 1
        for p in st.get("placements", []):
            if p["wiki"] == WD:
                t["wikidata_images"] += 1
            else:
                t["article_usages"] += 1
            if p["new_upload"]:
                new_files.add(p["file"])
        t["views_since"] += s.get("views_since", 0)
        t["views_day_now"] += s.get("views_day_now", 0)
    t["new_photos"] = len(new_files)
    t["views_day_now"] = round(t["views_day_now"])
    return t


# ---- Reading the world now --------------------------------------------------------------------------------------

def _korikath_uploads():
    """{normalized file name: upload time} for every Korikath file, from Reoa's data."""
    snaps = sorted((BASE / "snapshots").glob("*.json.gz"))
    if not snaps:
        return {}
    with gzip.open(snaps[-1], "rt", encoding="utf-8") as f:
        files = json.load(f)["files"]
    up = {}
    p = BASE / "uploads.json.gz"
    if p.exists():
        with gzip.open(p, "rt", encoding="utf-8") as f:
            up = json.load(f)
    out = {}
    for pid, x in files.items():
        when = _utc((up.get(pid) or [None])[0])
        if when:
            out[collect.norm_file(x["title"])] = when
    return out


def _usage_added():
    """{(wiki host, page title, file): when it was added} from Reoa's usage log (earliest addition)."""
    out = {}
    p = BASE / "usage_log.csv"
    if not p.exists():
        return out
    with open(p, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("change") != "added":
                continue
            when = _utc(r.get("changed_at_utc")) or _utc((r.get("checked_at") or "").replace(" UTC", "Z").replace(" ", "T"))
            if not when:
                continue
            key = (r["wiki"], (r["page"] or "").replace("_", " "), collect.norm_file(r["file"]))
            if key not in out or when < out[key]:
                out[key] = when
    return out


def _p18(client, qids):
    out = {}
    for i in range(0, len(qids), 50):
        ents = client.action(WD, action="wbgetentities", ids="|".join(qids[i:i + 50]), props="claims").get("entities", {})
        for q, e in ents.items():
            out[q] = [collect.norm_file(c["mainsnak"]["datavalue"]["value"]) for c in e.get("claims", {}).get("P18", [])
                      if c.get("mainsnak", {}).get("datavalue")]
    return out


def page_views_since(client, host, title, since, until):
    """User page views of an article from `since` to `until` (dates, inclusive), from the pageviews API."""
    if since > until:
        return 0
    project = host.replace(".org", "")
    art = urllib.parse.quote(title.replace(" ", "_"), safe="")
    url = (f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/{project}/all-access/user/{art}/daily/"
           f"{since:%Y%m%d}00/{until:%Y%m%d}00")
    try:
        d = client.fetch_json(url, {})
    except Exception:  # no views recorded (404) or the API refused: count nothing rather than guess
        return 0
    return sum(i.get("views", 0) for i in d.get("items", []))


def has_suggestions():
    return LEDGER.exists() or any(OUTPUT.glob("*/result.json"))


def after_crawl(log=print):
    """The check that follows each crawl with a usage check (tracker.follow_up_gaps)."""
    from gaps_client import Client
    return check(Client(GAPS / "cache", ttl_days=0.25), log=log, trigger="after the crawl")


def check(client, log=print, progress=lambda f, s: None, trigger="Check now"):
    """Check every suggested place now, and save gaps/tracking.json. Returns the saved record. `trigger` says what
    started it ("Check now", "after the crawl", "command line"); the page shows it with the time."""
    checked_at = datetime.now(timezone.utc)
    subjects = load_suggestions()
    log(f"Suggested places to check: {len(subjects):,}")
    previous = {}
    if TRACKING.exists():
        try:
            previous = json.loads(TRACKING.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = {}
    first_seen = {}
    for s in (previous.get("subjects") or {}).values():
        for p in (s.get("now_state") or {}).get("placements", []):
            first_seen[(p["page"], p["file"])] = _utc(p.get("at"))

    progress(0.05, "Reading Korikath's files and usage log")
    korikath, _, snap = collect.load_korikath(BASE)
    uploaded = _korikath_uploads()
    added = _usage_added()

    progress(0.10, "Checking Wikidata images")
    qids = sorted({s["qid"] for s in subjects.values() if s["qid"] and s["wd_gap"]})
    p18 = _p18(client, qids) if qids else {}

    en_titles = sorted({s["enwiki"] for s in subjects.values() if s["enwiki"]})
    bn_titles = sorted({s["bnwiki"] for s in subjects.values() if s["bnwiki"] and s["bn_none"]})
    span = lambda lo, hi, label: (lambda done, total: progress(lo + (hi - lo) * done / max(total, 1), label))  # noqa: E731
    en = collect.article_facts(client, collect.EN, en_titles, tick=span(0.15, 0.55, "Checking English articles")) if en_titles else {}
    bn = collect.article_facts(client, collect.BN, bn_titles, tick=span(0.55, 0.70, "Checking Bangla articles")) if bn_titles else {}

    def files(f):
        return [collect.norm_file(x) for x in (f or {}).get("files", [])]

    for s in subjects.values():
        fe, fb = en.get(s["enwiki"]) if s["enwiki"] else None, bn.get(s["bnwiki"]) if s["bnwiki"] else None
        now = {"p18": p18.get(s["qid"], []) if s["qid"] else [],
               "en_exists": bool(fe) and not fe["missing"], "en_photos": (fe or {}).get("photos") or 0, "en_files": files(fe),
               "bn_exists": bool(fb) and not fb["missing"], "bn_photos": (fb or {}).get("photos") or 0, "bn_files": files(fb)}
        s["now_state"] = outcome(s, now, korikath, uploaded, added, first_seen, checked_at)
        s["views_day_now"] = 0
        s["views_since"] = 0

    # Views of the articles that now show a Korikath photo: since it appeared, and a day from now on
    pages = {}
    for s in subjects.values():
        for p in s["now_state"]["placements"]:
            if p["wiki"] == WD:
                continue
            at = _utc(p["at"])
            k = (s["key"], p["wiki"], p["title"])
            pages[k] = min(pages.get(k, at), at)
    yesterday = (checked_at - timedelta(days=1)).date()
    for n, ((key, wiki, title), at) in enumerate(sorted(pages.items())):
        progress(0.70 + 0.28 * n / max(len(pages), 1), "Counting views since each photo appeared")
        s = subjects[key]
        s["views_since"] += page_views_since(client, wiki, title, at.date(), yesterday)
        f = (en if wiki == collect.EN else bn).get(title) or {}
        s["views_day_now"] += (f.get("views_month") or 0) / 30
    for s in subjects.values():
        s["views_day_now"] = round(s["views_day_now"], 1)

    by_search = {}
    for s in subjects.values():
        for stem in s["searches"]:
            b = by_search.setdefault(stem, {"stem": stem, "suggested": 0, "korikath": 0, "others": 0, "open": 0,
                                            "views_since": 0})
            b["suggested"] += 1
            b[s["now_state"]["status"]] += 1
            if stem == s["first_search"]:
                b["views_since"] += s["views_since"]  # views counted once, under the search that first suggested
    names, first_run = {}, {}
    for f in OUTPUT.glob("*/result.json"):
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
            names[f.parent.name] = r["request"].get("name", f.parent.name)
        except (OSError, ValueError, KeyError):
            pass
    for at, stem, _, _ in _ledger_rows(OUTPUT, LEDGER):  # each search's own first run, from the ledger
        if at and (stem not in first_run or at < first_run[stem]):
            first_run[stem] = at
    for b in by_search.values():
        b["name"], b["generated_at"] = names.get(b["stem"], b["stem"]), first_run.get(b["stem"])

    record = {"checked_at": _iso(checked_at), "trigger": trigger, "reoa_crawl": snap.replace(".json.gz", ""),
              "totals": totals(subjects),
              "by_search": sorted(by_search.values(), key=lambda b: b.get("generated_at") or "", reverse=True),
              "subjects": subjects,
              "api": {"requests": client.requests, "cache_hits": client.cache_hits}}
    GAPS.mkdir(exist_ok=True)
    TRACKING.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    t = record["totals"]
    log(f"Done: {t['korikath']:,} of {t['suggested']:,} suggested places now have a Korikath photo "
        f"({t['article_usages']:,} article uses, {t['wikidata_images']:,} Wikidata images); "
        f"{t['others']:,} filled by others; approximately {t['views_since']:,} views since.")
    return record
