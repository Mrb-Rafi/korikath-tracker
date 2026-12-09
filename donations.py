"""Image donations: collections an organisation gives to Project Korikath, each kept under one parent category inside
the project's category tree. A donation's statistics are the project's own, limited to the files anywhere below its
parent category (definition D19), so they need no extra requests to Wikimedia and always agree with the project's
figures. Uploader statistics, the time from taking a photo to uploading it and devices are left out: in a donation
the uploader is whoever did the bulk upload, and the photos' camera data says little about the collection.

The register of donations is donations.json (data, archived by Reoa like every other data file):

    {"donations": [{"id": "d-...", "donor": "Organisation", "title": "...", "category": "Category:...",
                    "agreed": "YYYY-MM-DD", "reference": "...", "notes": "...", "added_at": "...", "updated_at": "..."}]}

    python donations.py                          list the donations and their file counts
    python donations.py add --donor "Org" --category "Category:..." [--title ..] [--agreed YYYY-MM-DD] [--reference ..] [--notes ..]
    python donations.py edit ID [--donor ..] [--category ..] ...
    python donations.py remove ID
    python report.py --donation ID               the donation's PDF report, for the donor
"""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import tracker  # noqa: E402

REGISTER = BASE / "donations.json"
FIELDS = ("donor", "title", "category", "agreed", "reference", "notes")
MAX_ROWS = 2000  # change and usage rows kept per donation in the dashboard (newest first); the counts are complete


# ---------------------------------------------------------------------------------------------------- register


def load(path=None):
    return (tracker.load_json(path or REGISTER, {}) or {}).get("donations", [])


def _save(items, path=None):
    path = Path(path or REGISTER)
    tracker.save_json(path, {"donations": items})
    try:  # keep its metadata current, as for every data file (provenance.py)
        import provenance
        provenance.refresh_if_stale([path], "donations register")
    except Exception as e:  # noqa: BLE001
        print(f"WARNING: could not update donations.json metadata: {e}", file=sys.stderr)


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean(fields):
    """Validated fields of a donation: {donor, title, category, agreed, reference, notes}. Raises ValueError."""
    out = {}
    for k in FIELDS:
        v = "" if fields.get(k) is None else str(fields[k])
        out[k] = v.strip() if k == "notes" else re.sub(r"\s+", " ", v).strip()  # notes keep their line breaks
    if not out["donor"]:
        raise ValueError("Enter the donor (the organisation that gave the media).")
    if not out["category"]:
        raise ValueError("Enter the donation's parent category.")
    out["category"] = tracker.normalize_category(out["category"])
    if out["agreed"]:
        try:
            date.fromisoformat(out["agreed"])
        except ValueError:
            raise ValueError("The date of the agreement must be a date like 2026-12-09.") from None
    for k, limit in (("donor", 200), ("title", 200), ("category", 255), ("reference", 200), ("notes", 4000)):
        if len(out[k]) > limit:
            raise ValueError(f"The {k} is too long (at most {limit} characters).")
    return out


def add(fields, path=None):
    items = load(path)
    d = clean(fields)
    if any(x["category"] == d["category"] for x in items):
        raise ValueError(f"{d['category']} is already registered as a donation.")
    stamp = _now()
    d = {"id": "d-" + hashlib.sha256(f"{d['category']}|{stamp}".encode()).hexdigest()[:8], **d,
         "added_at": stamp, "updated_at": stamp}
    items.append(d)
    _save(items, path)
    return d


def edit(did, fields, path=None):
    items = load(path)
    for i, x in enumerate(items):
        if x["id"] == did:
            d = clean({**x, **{k: v for k, v in fields.items() if k in FIELDS and v is not None}})
            if any(y["category"] == d["category"] and y["id"] != did for y in items):
                raise ValueError(f"{d['category']} is already registered as another donation.")
            items[i] = {**x, **d, "updated_at": _now()}
            _save(items, path)
            return items[i]
    raise KeyError(f"No donation with the ID {did}.")


def remove(did, path=None):
    items = load(path)
    keep = [x for x in items if x["id"] != did]
    if len(keep) == len(items):
        raise KeyError(f"No donation with the ID {did}.")
    _save(keep, path)


# ------------------------------------------------------------------------------------------------ the figures


def find_category(snapshot, title):
    title = tracker.normalize_category(title)
    for cid, c in snapshot["categories"].items():
        if c["title"] == title:
            return cid
    return None


def sub_snapshot(snapshot, root_cid):
    """The part of a crawl's snapshot below one category, in the snapshot's own shape: that category and every
    category below it (depth counted from it, parents outside it dropped), and every file filed in any of them
    (its categories outside the donation dropped). A file in several of them counts once (D19)."""
    cats = snapshot["categories"]
    children = {}
    for cid, c in cats.items():
        for par in c["parents"]:
            children.setdefault(par, []).append(cid)
    depth, queue = {root_cid: 0}, [root_cid]
    while queue:
        x = queue.pop(0)
        for ch in children.get(x, ()):
            if ch not in depth:
                depth[ch] = depth[x] + 1
                queue.append(ch)
    sub_cats = {cid: {**cats[cid], "depth": depth[cid],
                      "parents": [p for p in cats[cid]["parents"] if p in depth] if cid != root_cid else []}
                for cid in depth}
    files = {}
    for pid, f in snapshot["files"].items():
        mine = [c for c in f["categories"] if c in depth]
        if mine:
            files[pid] = {**f, "categories": mine}
    return {"root": cats[root_cid]["title"], "taken_at": snapshot["taken_at"], "files": files, "categories": sub_cats,
            "total_files": len(files), "total_categories": len(sub_cats)}


def _ts_month(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(tracker.UTC).strftime("%Y-%m")


def places(sub, geo, exif):
    """Locations and collection size (no devices or take-to-upload gaps: those say little about a donation)."""
    files = sub["files"]
    points, gps_only, checked = [], 0, 0
    for pid, f in files.items():
        if pid in exif:
            checked += 1
        c = geo.get(pid)
        if c:
            points.append([c[0], c[1], f["title"][5:]])
        elif (exif.get(pid) or [None, None, None])[2] is not None:
            gps_only += 1
    return {"files": len(files), "checked": checked, "geocoded": len(points), "gps_only": gps_only,
            "points": points, "size": tracker.size_summary(files, exif, {})}


def changes(sub, reports, removed_cols, removed_rows, removed_found):
    """What changed in the donation with each saved crawl: files that left it, joined it, moved inside or in and
    out of it, renamed files, and its categories' changes; and every file that has ever left it."""
    cat_titles = {c["title"] for c in sub["categories"].values()}
    pids = set(sub["files"])
    inside = lambda titles: bool(cat_titles.intersection(titles or ()))  # noqa: E731
    tests = {
        "files_removed": lambda x: inside(x.get("was_in")),
        "files_added": lambda x: x["pageid"] in pids or inside(x.get("now_in")),
        "files_moved": lambda x: inside(x.get("now_in")) or inside(x.get("removed_from")),
        "files_renamed": lambda x: x["pageid"] in pids,
        "categories_removed": lambda x: x["title"] in cat_titles or inside(x.get("was_under")),
        "categories_added": lambda x: x["title"] in cat_titles,
        "categories_moved": lambda x: x["title"] in cat_titles or inside(x.get("removed_from")),
        "categories_renamed": lambda x: x["title"] in cat_titles,
    }
    crawls = []
    for rep in reports:
        mine = {k: [x for x in rep["changes"].get(k, []) if t(x)] for k, t in tests.items()}
        crawls.append({"taken_at": rep["taken_at"], "compared_with": rep["compared_with"],
                       "counts": {k: len(v) for k, v in mine.items()},
                       "changes": {k: v[:500] for k, v in mine.items()} if any(mine.values()) else None})
    i = removed_cols.index("was_in_categories")
    rows, found = [], []
    for r, f in zip(removed_rows, removed_found):
        if inside(x.strip() for x in r[i].split(";")):
            rows.append(r)
            found.append(f)
    return {"crawls": crawls[::-1], "removed_files": {"columns": removed_cols, "rows": rows, "found": found}}


def usage(sub, usage_raw, uploads):
    """On-wiki usage of the donation's files, as for the project (tracker.usage_summary) but without uploaders, and
    the usage changes of its files from the usage log."""
    if not usage_raw:
        return None
    U = tracker.usage_summary(sub, usage_raw, uploads)
    for k in ("all", "content"):
        U[k].pop("by_uploader", None)
        U[k]["top_files"] = [[t, None, *rest] for t, _u, *rest in U[k]["top_files"]]
    titles = {f["title"] for f in sub["files"].values()}
    log = U.pop("log")
    keep = [i for i, r in enumerate(log["rows"]) if r[2] in titles]
    rows = [log["rows"][i] for i in keep]
    per_check = {}
    for r in rows:
        c = per_check.setdefault(r[0], [0, 0])
        c[0 if r[1] == "added" else 1] += 1
    checks = []
    for ck in U.pop("checks"):
        mine_a = [r for r in ck["added"] if r[2] in titles]
        mine_r = [r for r in ck["removed"] if r[2] in titles]
        n = per_check.get(tracker.csv_time(ck["checked_at"]), [len(mine_a), len(mine_r)])
        if n[0] or n[1]:
            checks.append({"checked_at": ck["checked_at"], "added_n": n[0], "removed_n": n[1], "added": mine_a, "removed": mine_r})
    U.pop("recent", None)
    U.pop("history", None)  # the project's totals per check; a donation's earlier totals aren't recorded
    U["log"] = {"columns": log["columns"], "rows": rows[::-1][:MAX_ROWS], "found": [log["found"][i] for i in keep][::-1][:MAX_ROWS],
                "total": len(rows)}
    U["checks"] = checks
    return U


def summary(d, full, ctx):
    """Every figure of one donation, from the saved data (ctx: the data files already loaded by build_payload)."""
    out = {k: d.get(k, "") for k in ("id", *FIELDS, "added_at", "updated_at")}
    cid = find_category(full, d["category"]) if full else None
    out["found"] = cid is not None
    if cid is None:
        return out
    sub = sub_snapshot(full, cid)
    uploads = ctx["uploads"]
    out["snapshot"] = tracker.tree_summary(sub)
    out["growth"] = tracker.growth_series(sub["files"], uploads) if uploads else None
    out["media"] = tracker.media_counts(sub["files"], ctx["mediatypes"])
    out["usage"] = usage(sub, ctx["usage_raw"], uploads)
    A = tracker.assessment_summary(sub, uploads, ctx["assess"], ctx["assess_history"]) if ctx["assess"] else None
    if A:
        A.pop("by_user", None)
        A.pop("history", None)  # the project's totals per check
        titles = {f["title"] for f in sub["files"].values()}
        for ck in A["checks"]:
            ck["promoted"] = [x for x in ck["promoted"] or [] if x[2] in titles]
            ck["removed"] = [x for x in ck["removed"] or [] if x[2] in titles]
            ck["promoted_n"], ck["removed_n"] = len(ck["promoted"]), len(ck["removed"])
        A["checks"] = [ck for ck in A["checks"] if ck["promoted"] or ck["removed"]]
        A["elsewhere"] = tracker.main_page_elsewhere(ctx["usage_raw"], sub["files"])
        # Which files: a donor will want to see them (the project's figures only count them).
        A["files"] = {k: sorted([[sub["files"][pid]["title"], ts] for pid, ts in ctx["assess"].get(k, {}).items()
                                 if pid in sub["files"]]) for k in tracker.ASSESS_CATS if k in ctx["assess"]}
    out["assessments"] = A
    V = tracker.views_summary(sub, uploads, ctx["views"], ctx["views_cutoff"]) if ctx["views"] else None
    if V:
        for k in ("by_user", "daily", "running"):  # daily totals exist for the whole project only
            V.pop(k, None)
        V["top_files"] = [[t, a, h] for t, a, h, _u in V["top_files"]]
    out["views"] = V
    out["places"] = places(sub, ctx["geo"], ctx["exif"]) if (ctx["geo"] or ctx["exif"]) else None
    out["activity"] = changes(sub, ctx["reports"], *ctx["removed"])
    first = [ts for ts in (tracker.upload_info(uploads, p)[0] for p in sub["files"]) if ts]
    out["uploaded"] = [min(first), max(first)] if first else None
    return out


def payload(full, uploads, usage_raw, views_cutoff, removed, views_data=None):
    """The donations part of the dashboard's data (tracker.build_payload). Never stops a build."""
    items = load()
    if not items:
        return {"items": []}
    ctx = {"uploads": uploads, "usage_raw": usage_raw, "views_cutoff": views_cutoff, "removed": removed,
           "mediatypes": tracker.load_json(tracker.MEDIATYPES_FILE, {}),
           "assess": tracker.load_json(tracker.ASSESS_FILE), "assess_history": tracker.load_json(tracker.ASSESS_HISTORY, []),
           "views": views_data if views_data is not None else tracker.load_json(tracker.VIEWS_FILE), "geo": tracker.load_json(tracker.GEO_FILE, {}) or {},
           "exif": tracker.load_json(tracker.EXIF_FILE, {}) or {},
           "reports": [tracker.load_json(p) for p in sorted(tracker.REPORT_DIR.glob("*.json"))]}
    return {"items": [summary(d, full, ctx) for d in items]}


# ---------------------------------------------------------------------------------------------- command line


def main():
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="The register of image donations (see the top of donations.py).")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("add", "edit"):
        p = sub.add_parser(name)
        if name == "edit":
            p.add_argument("id")
        for k in FIELDS:
            p.add_argument("--" + k, required=(name == "add" and k in ("donor", "category")))
    sub.add_parser("remove").add_argument("id")
    args = ap.parse_args()
    try:
        if args.cmd == "add":
            d = add(vars(args))
            print(f"Added {d['id']}: {d['donor']} ({d['category']}).")
        elif args.cmd == "edit":
            d = edit(args.id, vars(args))
            print(f"Updated {d['id']}: {d['donor']} ({d['category']}).")
        elif args.cmd == "remove":
            remove(args.id)
            print(f"Removed {args.id}. Its earlier states stay in the archive.")
        else:
            snap_path = tracker.latest_snapshot()
            full = tracker.load_json(snap_path) if snap_path else None
            items = load()
            if not items:
                print("No donations registered yet. Add one with: python donations.py add --donor ... --category ...")
            for d in items:
                cid = find_category(full, d["category"]) if full else None
                n = f"{sub_snapshot(full, cid)['total_files']:,} files" if cid else "category not in the project tree"
                print(f"{d['id']}  {d['donor']}  ·  {d['category']}  ·  {n}")
            return
    except (KeyError, ValueError) as e:
        raise SystemExit(str(e.args[0]))
    if os.environ.get("REOA_NO_REBUILD") != "1":
        tracker.build_dashboard()


if __name__ == "__main__":
    main()
