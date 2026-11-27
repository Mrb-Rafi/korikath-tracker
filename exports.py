"""PDF copies of the dashboard's search and query results (data extracts).

Every list the dashboard lets you search, filter or query (top viewed files, files by uploader in a category,
uploaders, devices, categories, removed files, on-wiki usage changes) can be downloaded as CSV, made in the
browser, and as PDF, made here: the dashboard sends the rows it shows, in their current order, with the query
that produced them, and gets a PDF back (server.py, /api/export.pdf).

A data extract is not an issued report: it has no report ID, runs no checks and is not recorded in the register
(issuance.py). Its header says so, and gives the query, when it was made, the crawl it rests on and the SHA-256
of its rows, so two extracts can be compared. Names of uploaders who asked not to be named are withheld, as in
the reports.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import report
import tracker

MAX_ROWS = 5000  # a longer PDF is slow to print (and large); the CSV has every row
MAX_COLS = 14


def _text(v):
    return "" if v is None else str(v)


def _cell(v, col):
    """Cell HTML: Commons titles become links (shown without their namespace), numbers get separators."""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return report.fmt(v) if isinstance(v, int) else f"{v:,.2f}"
    s = _text(v)
    if s.startswith(("File:", "Category:")):
        return report.link(s)
    if s.startswith(("https://", "http://")):
        return f'<a href="{report.esc(s)}">{report.esc(s if len(s) < 60 else s[:57] + "…")}</a>'
    return report.esc(s)


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def render(spec, generated=None):
    """(page HTML, rows fingerprint, rows shown, rows in all) for an extract spec:
    {title, kicker?, filters: [[label, value]], columns, rows, notes?: [text]}."""
    generated = generated or datetime.now(timezone.utc).replace(microsecond=0)
    title = _text(spec.get("title")).strip()[:160] or "Data extract"
    columns = [_text(c) for c in (spec.get("columns") or [])][:MAX_COLS]
    rows = [list(r)[:len(columns)] for r in (spec.get("rows") or []) if isinstance(r, list)]
    withheld = report.opted_out()
    rows = [["(name withheld at the uploader's request)" if isinstance(v, str) and v in withheld else v for v in r] for r in rows]
    fingerprint = hashlib.sha256(json.dumps([columns, rows], ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
    total = len(rows)
    shown = rows[:MAX_ROWS]
    # A URL column is left out when the row also has the Commons title it points to (the title is a link).
    has_title = any(isinstance(v, str) and v.startswith(("File:", "Category:")) for r in shown[:50] for v in r)
    keep = [i for i, c in enumerate(columns) if not (has_title and "url" in c.lower())]
    num = {j for j, i in enumerate(keep) if shown and all(_is_number(r[i]) or r[i] in (None, "") for r in shown if i < len(r))
           and any(_is_number(r[i]) for r in shown if i < len(r))}
    head = [columns[i] for i in keep]
    body_rows = [[_cell(r[i] if i < len(r) else "", columns[i]) for i in keep] for r in shown]

    snap = tracker.latest_snapshot()
    crawl = None
    if snap is not None:
        try:
            crawl = datetime.strptime(snap.name.split(".")[0], "%Y-%m-%dT%H%M%SZ").strftime("%d %b %Y, %H:%M UTC")
        except ValueError:
            crawl = snap.name
    meta = [(k, report.esc(_text(v))) for k, v in (spec.get("filters") or []) if _text(v)]
    meta += [("Rows", report.fmt(total) + (f" (the first {report.fmt(MAX_ROWS)} are shown here; the CSV has them all)"
                                           if total > MAX_ROWS else "")),
             ("Generated", generated.strftime("%d %b %Y, %H:%M UTC")),
             ("Latest crawl", crawl or "none"),
             ("Rows SHA-256", f'<span class="mono">{fingerprint}</span>')]
    notes = "".join(f'<p class="sub">{report.esc(_text(n))}</p>' for n in (spec.get("notes") or []) if _text(n))
    notes += ('<p class="sub">Data extract made by Reoa from its saved data: the rows the dashboard showed for this '
              "query, in the same order. It is not an issued report (no report ID, no checks, not in the register); "
              "for figures to cite, use an issued PDF report.</p>")
    table = report.table(head, body_rows, num=num)
    css = report.CSS.replace('content: "Project Korikath statistics"', 'content: "Reoa data extract · not an issued report"')
    if len(head) > 6:
        css = css.replace("size: A4;", "size: A4 landscape;")
    kicker = _text(spec.get("kicker")) or "Project Korikath · data extract"
    meta_html = "".join(f"<b>{report.esc(k)}</b><span>{v}</span>" for k, v in meta)
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{report.esc(title)}</title>'
            f"{report.FONT_LINK}<style>{css}</style></head><body><header>{report.BRAND}"
            f"<div class=kicker>{report.esc(kicker)}</div><h1>{report.esc(title)}</h1>"
            f'<div class="meta">{meta_html}</div></header>{notes}<section>{table}</section></body></html>')
    return page, fingerprint, len(shown), total


def file_name(title, generated):
    return f"Korikath_{report.safe_name(title)[:80].strip('_')}_{report.file_stamp(generated)}.pdf"


def make_pdf(spec, out_dir):
    """Print the extract to a PDF in out_dir; returns its path."""
    generated = datetime.now(timezone.utc).replace(microsecond=0)
    page, _fp, _shown, _total = render(spec, generated)
    return report.html_to_pdf(page, Path(out_dir) / file_name(_text(spec.get("file") or spec.get("title")) or "extract", generated))
