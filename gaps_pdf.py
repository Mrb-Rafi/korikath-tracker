"""The gap finder's result as a PDF for the volunteer, in Reoa's style: Reoa's mark (brand.py), Swiss Mono black and
white, Archivo, A4, page numbers in the footer. Printed by report.html_to_pdf, as Reoa prints its reports.

The first page is written to motivate: how many places nearby have no picture, how often people read about them
anyway, and how often the volunteer's photos would be seen. Every figure is computed from the result (rank.impact);
the method is stated in small print on the same page.

The PDF is a worklist, not a Reoa statistics report: it isn't issued, checked or registered, and says so.
"""
import html

import brand
import gaps_output as report
import report as reoa_report


def _mark(reoa_dir=None):
    """Reoa's mark, from brand.py."""
    return brand.mark_svg()


def big(n):
    """A count as people say it: 1.2 million, 48,300, 312."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} million"
    if n >= 10_000:
        return f"{round(n, -2):,.0f}"
    return f"{n:,.0f}"


def approx(n):
    """An estimate rounded to two significant figures, as people say it: 2,100; 780,000; 1.2 million."""
    if n <= 0:
        return "0"
    from math import floor, log10
    digits = 2 - 1 - int(floor(log10(abs(n))))
    r = round(n, digits) if digits < 0 else round(n)
    return big(r)


def rate(im):
    """', roughly 3 times every minute' or ', about 40 times an hour', or nothing when it is under once an hour."""
    if im["views_minute"] >= 1:
        return f', roughly <b>{im["views_minute"]:g} times every minute</b>'
    hour = round(im["views_day"] / 24)
    return f', about <b>{hour} time{"s" if hour != 1 else ""} an hour</b>' if hour >= 1 else ""


def per_day(v):
    return "under 1" if v < 1 else f"{v:,.0f}"


FONT_LINK = ('<link rel="stylesheet" '
             'href="https://fonts.googleapis.com/css2?family=Archivo:wght@400;600;700;800;900&display=swap">')
CSS = """
@page { size: A4; margin: 16mm 14mm 18mm;
  @bottom-left { content: "Project Korikath · Where to photograph"; font: 600 7.5pt 'Archivo', 'Helvetica Neue', Arial, sans-serif; color: #000000; text-transform: uppercase; letter-spacing: .06em; }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 7.5pt 'Archivo', 'Helvetica Neue', Arial, sans-serif; color: #000000; } }
* { box-sizing: border-box; border-radius: 0 !important; }
body { margin: 0; color: #000000; font: 9.5pt/1.45 'Archivo', 'Helvetica Neue', Arial, 'Nirmala UI', 'Noto Sans Bengali', sans-serif;
  -webkit-print-color-adjust: exact; print-color-adjust: exact; }
a { color: #000000; text-decoration: underline; text-decoration-thickness: .5pt; text-underline-offset: 1.5pt; }
.brand { display: flex; align-items: center; gap: 5pt; font-weight: 800; font-size: 11pt; letter-spacing: .02em; line-height: 1; }
.brand .mark { width: 13pt; height: 13pt; flex: none; }
.kicker { font-weight: 700; letter-spacing: .12em; text-transform: uppercase; font-size: 7.5pt; margin-top: 8px; }

/* Page 1 */
.cover { display: flex; flex-direction: column; gap: 10px; }
.cover h1 { font-size: 22pt; font-weight: 900; line-height: 1.0; letter-spacing: -0.015em; margin: 6px 0 0;
  text-transform: uppercase; border-top: 3pt solid #000000; padding-top: 10px; }
.cover h1 .n { display: block; font-size: 54pt; line-height: .95; letter-spacing: -0.03em; }
.lede { font-size: 12pt; line-height: 1.35; margin: 0; max-width: 150mm; }
.lede b { font-weight: 800; }
.tiles { display: grid; grid-template-columns: repeat(3, 1fr); border-top: 1.5pt solid #000000; border-left: 1.5pt solid #000000; }
.tile { border-right: 1.5pt solid #000000; border-bottom: 1.5pt solid #000000; padding: 6px 9px 7px; }
.tile .value { font-size: 20pt; font-weight: 900; line-height: 1.05; letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }
.tile .label { font-size: 8.5pt; font-weight: 600; margin-top: 3px; line-height: 1.3; }
.promise { background: #000000; color: #ffffff; padding: 9px 12px 10px; }
.promise .k { font-size: 7.5pt; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; }
.promise .big { font-size: 17pt; font-weight: 900; line-height: 1.1; margin: 5px 0 6px; letter-spacing: -0.01em; }
.promise p { margin: 0; font-size: 9.5pt; line-height: 1.4; }
h2 { font-size: 9pt; font-weight: 700; text-transform: uppercase; letter-spacing: .12em; margin: 0 0 4px;
  border-top: 2pt solid #000000; padding-top: 5px; break-after: avoid; }
.steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 0; padding: 0; list-style: none; counter-reset: s; }
.steps li { counter-increment: s; font-size: 8.5pt; line-height: 1.35; }
.steps li::before { content: counter(s); display: block; font-size: 13pt; font-weight: 900; line-height: 1; margin-bottom: 3px; }
.fine { font-size: 6.5pt; color: #5c5c5c; line-height: 1.35; margin: 0; }

/* Lists */
section { margin: 0; break-before: page; }
.intro { color: #5c5c5c; margin: 0 0 6px; }
.sub { font-size: 8pt; display: block; color: #5c5c5c; }
table { width: 100%; border-collapse: collapse; font-size: 8.5pt; margin: 4px 0; table-layout: fixed; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th { text-align: left; font-weight: 700; font-size: 7pt; text-transform: uppercase; letter-spacing: .05em;
  border-bottom: 1.25pt solid #000000; padding: 3px 5px; }
td { border-bottom: .5pt solid #d4d4d4; padding: 3px 5px; vertical-align: top; overflow-wrap: anywhere; }
.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
th.num { white-space: normal; }
td.views { font-weight: 800; font-size: 10pt; }
.links a { margin-right: 6px; white-space: nowrap; }
.top td { font-size: 9pt; padding: 2.5px 5px; }
.top .what { color: #5c5c5c; font-size: 8pt; }
col.n { width: 5%; } col.subj { width: 45%; } col.views { width: 12%; } col.area { width: 18%; } col.open { width: 20%; }
"""


def _links(r, kcat):
    e = html.escape
    links = []
    if r.get("qid"):
        links.append(f'<a href="{e(report.wd_url(r["qid"]))}">Wikidata</a>')
    if r.get("enwiki"):
        links.append(f'<a href="{e(report.wiki_url("en.wikipedia.org", r["enwiki"]))}">English</a>')
    if r.get("bnwiki"):
        links.append(f'<a href="{e(report.wiki_url("bn.wikipedia.org", r["bnwiki"]))}">Bangla</a>')
    links.append(f'<a href="{e(report.upload_url(r.get("commonscat"), kcat))}">Upload</a>')
    return " ".join(links)


def _row(i, r, kcat):
    e = html.escape
    dist = f'{r["dist_km"]} km' if r.get("dist_km") is not None else ""
    return (f'<tr><td class="num">{i}</td><td><strong>{e(r["label"] or "")}</strong><span class="sub">{e(r["what"] or "")}</span></td>'
            f'<td class="num views">{per_day(r["views_day"])}</td><td>{dist}<span class="sub">{e(r["area"] or "")}</span></td>'
            f'<td class="links">{_links(r, kcat)}</td></tr>')


LIST_TEXT = {
    "list1": ("1. No photo on Wikidata", "Wikidata is the database behind Wikipedia. These entries have no image, "
              "and their Wikipedia articles have no photographs either. A photo here can appear in infoboxes in every "
              "language. Most-viewed first."),
    "list2": ("2. No photo on English Wikipedia", "These English articles have no photographs at all (a logo or map "
              "doesn't count). A photo here goes at the top, where it is shown on almost every visit. Most-viewed "
              "first."),
    "list3": ("3. Only one or two photos", "These articles have a photo or two but would benefit from more: other "
              "sides, the inside, details. Most-viewed first."),
}


def cover(result, reoa_dir):
    e = html.escape
    req, im = result["request"], result["impact"]
    kcat = req.get("upload_category", "Project Korikath")
    who = req.get("name", "")
    places = " and ".join(a["name"] for a in result["areas"])
    radius = max(a["radius_km"] for a in result["areas"])
    top = "".join(
        f'<tr><td class="num">{i}</td><td><strong>{e(t["label"])}</strong> <span class="what">{e(t["what"] or "")}</span></td>'
        f'<td class="num views">{per_day(t["views_day"])}</td><td>{t["dist_km"]} km</td>'
        f'<td class="links">{_links(t, kcat)}</td></tr>' for i, t in enumerate(im["top"], 1))
    return f"""<div class="cover">
<div><div class="brand">{_mark(reoa_dir)}<span>REOA</span></div>
<div class="kicker">Project Korikath · For {e(who)}</div></div>
<h1><span class="n">{im["subjects"]:,}</span>places near you have no photo on Wikipedia</h1>
<p class="lede">Around {e(places)}, their pages are opened <b>approximately {approx(im["views_day"])} times a day</b>{rate(im)},
and nobody sees a photo of them.</p>
<div class="tiles">
  <div class="tile"><div class="value">{approx(im["views_year"])}</div><div class="label">approximate visits a year to these pages, with no photo to see</div></div>
  <div class="tile"><div class="value">{im["items_without_p18"]:,} and {im.get("articles_without_photo", im.get("articles_without_lead", 0)):,}</div><div class="label">Wikidata entries with no image, and English articles with no photo (many places miss both)</div></div>
  <div class="tile"><div class="value">{im["near"]:,}</div><div class="label">of them within {im["walk_km"]:g} km, a short walk</div></div>
</div>
<div class="promise"><div class="k">If you photograph them</div>
<div class="big">Your photos would be seen approximately {approx(im["views_day"])} times a day: approximately {approx(im["views_year"])} times a year.</div>
<p>Once your photos are on these pages, they appear on almost every visit, to people in Dhaka and around the
world.</p></div>
<div><h2>Start with these five</h2>
<table class="top"><colgroup><col class="n"><col class="subj"><col class="views"><col class="area"><col class="open"></colgroup>
<thead><tr><th class="num">#</th><th>Place</th><th class="num">Views a day (approx.)</th><th>Distance</th><th>Open</th></tr></thead>
<tbody>{top}</tbody></table></div>
<div><h2>How it works</h2><ol class="steps">
<li><b>Go and photograph.</b> Pick a place from the lists. Shoot in daylight: the whole building or site, its name
board, and a few angles.</li>
<li><b>Upload to Wikimedia Commons.</b> Use the Upload link next to each place. It files your photo under
{e(kcat)}, so it counts as a Korikath photo.</li>
<li><b>We put it on the pages.</b> Project Korikath's editors add your photo to Wikidata and the Wikipedia
articles. You can do it yourself too.</li></ol></div>
<p class="fine">How these figures are worked out: places with coordinates within {radius:g} km of {e(places)}
(Wikidata and English Wikipedia), leaving out people, events and electoral areas. A place counts when its Wikidata
item has no image and its Wikipedia articles have no photographs, or when its English Wikipedia article has no
photographs at all; logos, maps and icons don't count as photographs. "Views" are the average daily page views over
the last 60 days of its English and Bangla Wikipedia articles, counting only articles with no photograph; a photo at
the top of an article is shown on almost every visit.{(" Not listed: " + format(im["p18_from_existing"], ",") + " more Wikidata entries have no image although their Wikipedia articles already have photos; an editor can use one of those.") if im.get("p18_from_existing") else ""} A year is 365 times the daily figure. All view figures are approximate: page views vary from week to week, and the totals are rounded.
Walking distance is measured from the centre of the nearest area. Made {e(result["generated_at"][:10])} by Reoa's
gap finder. This is a worklist, not an issued Reoa statistics report.</p>
</div>"""


def page(result, reoa_dir):
    e = html.escape
    req = result["request"]
    kcat = req.get("upload_category", "Project Korikath")
    sections = []
    for name, (title, note) in LIST_TEXT.items():
        rows = result["lists"][name]
        body = "".join(_row(i, r, kcat) for i, r in enumerate(rows, 1)) or '<tr><td colspan="5">Nothing found.</td></tr>'
        sections.append(
            f'<section><h2>{e(title)}</h2><p class="intro">{e(note)}</p>'
            '<table><colgroup><col class="n"><col class="subj"><col class="views"><col class="area"><col class="open">'
            '</colgroup><thead><tr><th class="num">#</th><th>Place</th><th class="num">Views a day (approx.)</th>'
            f'<th>Distance</th><th>Open</th></tr></thead><tbody>{body}</tbody></table></section>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(req.get("name", "Worklist"))}</title>
{FONT_LINK}<style>{CSS}</style></head><body>
{cover(result, reoa_dir)}
{"".join(sections)}
</body></html>"""


def write_pdf(result, out_path, reoa_dir=None):
    """Print the result to out_path as a PDF, with Reoa's own PDF printer (report.html_to_pdf)."""
    return reoa_report.html_to_pdf(page(result, reoa_dir), out_path)
