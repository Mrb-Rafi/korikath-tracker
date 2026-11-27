"""Top viewed files: the most requested Korikath files for a chosen period, filtered by uploader, device,
category, kind of media, assessment and upload date, or ranked by uploader, device, brand or category.

"Views" are file requests from Wikimedia's media request statistics (views.json.gz), as on the dashboard's
File requests section: every load of the file, thumbnails included, all of them or only those not flagged as
automated. They are counted by the month, so periods are whole months, and, like every views total in Reoa,
they stop at the common cutoff (the last month every file has been counted through; methodology VIEWS_TOTALS).

Read from the saved data only (latest crawl, uploads, camera metadata, assessments, views), so no requests go
to Commons. The dashboard's "Top viewed files" section asks the local server (server.py) for this.

    python top_viewed.py                                   top 25 files of all time
    python top_viewed.py --year 2025 --limit 50
    python top_viewed.py --month 2026-09 --uploader "Mrb Rafi"
    python top_viewed.py --from 2025-01 --to 2025-06 --device "Canon EOS 200D" --csv out.csv
    python top_viewed.py --group uploader --year 2026     uploaders ranked by their files' requests
"""

import argparse
import csv
import sys
import urllib.parse
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import tracker  # noqa: E402
import user_files  # noqa: E402
from methodology import IMAGE_EXTS, MEDIA_KINDS, VIEWS_FROM  # noqa: E402

FIRST_MONTH = VIEWS_FROM[:4] + "-" + VIEWS_FROM[4:6]
GROUPS = {"file": "File", "uploader": "Uploader", "device": "Device", "brand": "Device brand",
          "kind": "Device type", "category": "Category", "month": "Month", "year": "Year"}
ASSESS = {"qi": "Quality image", "fp": "Featured picture", "vi": "Valued image", "fm": "Featured media"}
MEDIA = ("image", "video", "audio", "document", "other")
LIMITS = (10, 25, 50, 100, 250, 500, 1000)

_cache = {"key": None}


def _data():
    """Everything a query needs, loaded again only when one of the data files has changed."""
    snap_path = tracker.latest_snapshot()
    if snap_path is None:
        raise RuntimeError("There is no crawl yet. Run a crawl first.")
    paths = [tracker.UPLOADS_FILE, tracker.EXIF_FILE, tracker.VIEWS_FILE, tracker.MEDIATYPES_FILE, tracker.ASSESS_FILE]
    key = (snap_path.name, *[(p.stat().st_mtime if p.exists() else None) for p in paths])
    if _cache["key"] == key:
        return _cache
    snapshot = tracker.load_json(snap_path)
    uploads = tracker.load_json(tracker.UPLOADS_FILE, {})
    exif = tracker.load_json(tracker.EXIF_FILE, {}) or {}
    views = (tracker.load_json(tracker.VIEWS_FILE, {}) or {}).get("files") or {}
    mediatypes = tracker.load_json(tracker.MEDIATYPES_FILE, {}) or {}
    assessed = tracker.load_json(tracker.ASSESS_FILE, {}) or {}
    files = snapshot["files"]
    have = [pid for pid in files if pid in views]
    cutoff = tracker.views_cutoff([views[pid][1] for pid in have])
    info = {}
    for pid, f in files.items():
        e = exif.get(pid)
        device = tracker.device_of(e[0], e[1]) if e and (e[0] or e[1]) else (None, None, None)
        ext = tracker.extension(f["title"])
        media = "image" if ext in IMAGE_EXTS else MEDIA_KINDS.get(mediatypes.get(pid), "other")
        up_at, up_by = tracker.upload_info(uploads, pid)
        info[pid] = {"device": device[0], "brand": device[1], "kind": device[2], "media": media,
                     "uploaded": up_at, "uploader": up_by,
                     "assessed": {k for k in ASSESS if pid in (assessed.get(k) or {})}}
    _cache.clear()
    _cache.update(key=key, snapshot=snapshot, views=views, cutoff=cutoff, info=info, taken_at=snapshot["taken_at"])
    return _cache


def months_between(first, last):
    out, y, m = [], int(first[:4]), int(first[5:7])
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _month_label(m):
    return date(int(m[:4]), int(m[5:7]), 1).strftime("%b %Y")


def period_of(q, cutoff):
    """(first month, last month, label) of the period asked for, clipped to the months that can be totalled."""
    if not cutoff:
        raise ValueError("No month has been counted for every file yet, so there are no view totals yet.")
    p = (q.get("period") or "all").lower()
    if p == "year":
        y = str(q.get("year") or "").strip()
        if not (len(y) == 4 and y.isdigit()):
            raise ValueError("Choose a year.")
        first, last, label = f"{y}-01", f"{y}-12", y
    elif p == "month":
        m = str(q.get("month") or "").strip()[:7]
        if len(m) != 7:
            raise ValueError("Choose a month.")
        first, last, label = m, m, _month_label(m)
    elif p == "range":
        first, last = str(q.get("from") or FIRST_MONTH)[:7], str(q.get("to") or cutoff)[:7]
        if first > last:
            raise ValueError("The start month must be on or before the end month.")
        label = f"{_month_label(first)} – {_month_label(last)}"
    else:
        first, last, label = FIRST_MONTH, cutoff, "All time"
    clipped_first, clipped_last = max(first, FIRST_MONTH), min(last, cutoff)
    if clipped_first > clipped_last:
        raise ValueError(f"No complete view counts for {label}: counts run from {_month_label(FIRST_MONTH)} to "
                         f"{_month_label(cutoff)} (the last month every file has been counted through).")
    note = None
    if (clipped_first, clipped_last) != (first, last):
        note = (f"Counted {_month_label(clipped_first)} – {_month_label(clipped_last)}: view counts start in "
                f"{_month_label(FIRST_MONTH)} and run to {_month_label(cutoff)}, the last month every file has been "
                "counted through.")
    return clipped_first, clipped_last, label, note


def file_url(title):
    return "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe=":/")


def _norm(s):
    return " ".join(str(s or "").replace("_", " ").split()).lower()


def query(q):
    """Run a query. q is a dict of strings (the dashboard's URL parameters):

      period  all | year | month | range      year=YYYY, month=YYYY-MM, from=YYYY-MM, to=YYYY-MM
      count   all | human (not flagged as automated); what the ranking sorts by
      group   file | uploader | device | brand | kind | category | month | year
      limit   number of rows, or "all"
      uploader, device, brand, kind, media, assessed (qi|fp|vi|fm|any), category (+ sub=0 for only its own files),
      uploaded_from, uploaded_to (YYYY-MM-DD, UTC)

    Returns {title, filters: [[label, value]], columns, rows, matched, with_views, totals: [all, human],
    period: [first, last], cutoff, note, taken_at}."""
    D = _data()
    snapshot, views, info = D["snapshot"], D["views"], D["info"]
    first, last, label, note = period_of(q, D["cutoff"])
    count = 1 if (q.get("count") or "all") == "human" else 0
    group = q.get("group") or "file"
    if group not in GROUPS:
        raise ValueError(f"Unknown grouping: {group}")
    filters = [["Period", label], ["Counting", "Requests not flagged as automated" if count else "All file requests"]]

    ids = list(snapshot["files"])
    if (q.get("category") or "").strip():
        cid = user_files.find_category(snapshot, q["category"])
        sub = str(q.get("sub", "1")) != "0"
        ids, _n = user_files.files_in_category(snapshot, cid, sub)
        filters.append(["Category", snapshot["categories"][cid]["title"][9:] + (" and its subcategories" if sub else " (only files directly in it)")])
    for field, name in (("uploader", "Uploader"), ("device", "Device"), ("brand", "Device brand"), ("kind", "Device type")):
        want = _norm(q.get(field))
        if want:
            ids = [p for p in ids if _norm(info[p][field]) == want]
            filters.append([name, info[ids[0]][field] if ids else q[field].strip()])
    media = (q.get("media") or "").lower()
    if media in MEDIA:
        ids = [p for p in ids if info[p]["media"] == media]
        filters.append(["Kind of media", media])
    assessed = (q.get("assessed") or "").lower()
    if assessed in ASSESS:
        ids = [p for p in ids if assessed in info[p]["assessed"]]
        filters.append(["Assessment", ASSESS[assessed]])
    elif assessed == "any":
        ids = [p for p in ids if info[p]["assessed"]]
        filters.append(["Assessment", "Any (quality, featured or valued)"])
    up_from, up_to = (q.get("uploaded_from") or "")[:10], (q.get("uploaded_to") or "")[:10]
    if up_from or up_to:
        ids = [p for p in ids if info[p]["uploaded"] and (not up_from or info[p]["uploaded"][:10] >= up_from)
               and (not up_to or info[p]["uploaded"][:10] <= up_to)]
        filters.append(["Uploaded", f"{up_from or 'any time'} to {up_to or 'today'} (UTC)"])

    months = set(months_between(first, last))
    per_file, per_month = {}, {}
    for pid in ids:
        v = views.get(pid)
        if not v:
            continue
        a = h = 0
        for m, (x, y) in v[2].items():
            if m in months:
                a += x
                h += y
                if group in ("month", "year"):
                    k = m if group == "month" else m[:4]
                    row = per_month.setdefault(k, [0, 0, set()])
                    row[0] += x
                    row[1] += y
                    if x:
                        row[2].add(pid)
        per_file[pid] = (a, h)
    totals = [sum(x[0] for x in per_file.values()), sum(x[1] for x in per_file.values())]
    files = snapshot["files"]

    if group == "file":
        columns = ["Rank", "File", "Uploader", "Device", "Uploaded (UTC)", "File requests", "Not flagged as automated", "File URL"]
        ranked = sorted((p for p in per_file if per_file[p][count]), key=lambda p: (-per_file[p][count], -per_file[p][1 - count], files[p]["title"]))
        rows = [[i, files[p]["title"], info[p]["uploader"] or "", info[p]["device"] or "", (info[p]["uploaded"] or "")[:10],
                 per_file[p][0], per_file[p][1], file_url(files[p]["title"])]
                for i, p in enumerate(ranked, 1)]
    elif group in ("month", "year"):
        columns = ["Rank", GROUPS[group], "File requests", "Not flagged as automated", "Files requested"]
        ranked = sorted(per_month.items(), key=lambda kv: (-kv[1][count], kv[0]))
        rows = [[i, _month_label(k) if group == "month" else k, r[0], r[1], len(r[2])] for i, (k, r) in enumerate(ranked, 1) if r[count]]
    else:
        buckets = {}
        if group == "category":
            # A file counts towards every category it is in, directly or below (like "Most requested categories").
            cats = snapshot["categories"]
            below = tracker.category_subtrees(snapshot)
            wanted = set(per_file)
            for cid, fset in below.items():
                inside = wanted.intersection(fset)
                if inside:
                    buckets[cats[cid]["title"][9:]] = list(inside)
        else:
            for p in per_file:
                buckets.setdefault(info[p][group] or "(not in the file's metadata)" if group != "uploader" else info[p][group] or "(unknown)", []).append(p)
        columns = ["Rank", GROUPS[group], "File requests", "Not flagged as automated", "Files", "Most requested file"]
        stats = []
        for k, ps in buckets.items():
            a, h = sum(per_file[p][0] for p in ps), sum(per_file[p][1] for p in ps)
            if (a, h)[count]:
                top = max(ps, key=lambda p: (per_file[p][count], files[p]["title"]))
                stats.append([k, a, h, len(ps), files[top]["title"]])
        stats.sort(key=lambda r: (-r[1 + count], r[0].lower()))
        rows = [[i, *r] for i, r in enumerate(stats, 1)]

    limit = str(q.get("limit") or "25")
    matched = len(rows)
    if limit != "all":
        rows = rows[:max(1, min(int(limit) if limit.isdigit() else 25, 100000))]
    what = "files" if group == "file" else {"uploader": "uploaders", "device": "devices", "brand": "device brands",
                                            "kind": "device types", "category": "categories", "month": "months", "year": "years"}[group]
    title = f"Top viewed {what}" + ("" if group == "file" else " (by their files' requests)")
    return {"title": title, "group": group, "filters": filters, "columns": columns, "rows": rows, "matched": matched,
            "files_matched": len(ids), "with_views": len(per_file), "totals": totals, "period": [first, last],
            "cutoff": D["cutoff"], "note": note, "taken_at": D["taken_at"], "count": "human" if count else "all"}


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--year")
    ap.add_argument("--month", help="YYYY-MM")
    ap.add_argument("--from", dest="from_", metavar="YYYY-MM")
    ap.add_argument("--to", metavar="YYYY-MM")
    ap.add_argument("--human", action="store_true", help="rank by requests not flagged as automated")
    ap.add_argument("--group", choices=list(GROUPS), default="file")
    ap.add_argument("--limit", default="25", help='number of rows, or "all"')
    for f in ("uploader", "device", "brand", "kind", "category", "media", "assessed", "uploaded_from", "uploaded_to"):
        ap.add_argument("--" + f.replace("_", "-"), dest=f)
    ap.add_argument("--csv", help="also save the result to this CSV file")
    a = ap.parse_args()
    q = {k: v for k, v in vars(a).items() if v and k not in ("from_", "human", "csv")}
    q["period"] = "year" if a.year else "month" if a.month else "range" if (a.from_ or a.to) else "all"
    if a.from_:
        q["from"] = a.from_
    if a.human:
        q["count"] = "human"
    try:
        r = query(q)
    except (KeyError, ValueError, RuntimeError) as e:
        sys.exit(e.args[0])
    print(r["title"])
    for k, v in r["filters"]:
        print(f"  {k}: {v}")
    if r["note"]:
        print("  " + r["note"])
    print(f"  {r['matched']:,} rows; showing {len(r['rows']):,}\n")
    for row in r["rows"]:
        print("  ".join(f"{v:,}" if isinstance(v, int) else str(v) for v in row[:7]))
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(r["columns"])
            w.writerows(r["rows"])
        print(f"\nSaved {a.csv}")


if __name__ == "__main__":
    main()
