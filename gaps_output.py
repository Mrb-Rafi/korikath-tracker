"""Write a result as CSV (one per list), JSON, and an HTML page a volunteer can open in any browser.

Part of Reoa's gap finder (the dashboard's Where to photograph page); see gaps_finder.py.
"""
import csv
import html
import json
import urllib.parse
from pathlib import Path

TITLES = {
    "list1": ("1. Wikidata items with no image", "The item has no image (P18) and its Wikipedia articles have no "
              "photographs. A photo here shows in infoboxes that read Wikidata, in every language."),
    "list2": ("2. English Wikipedia articles with no photo", "The article has no photographs at all (logos, maps "
              "and icons don't count). A photo goes at the top of the article or in its infobox."),
    "list3": ("3. English Wikipedia articles with few photos", "The article has one or two photographs; more can go "
              "further down."),
}
COLUMNS = ["score_views_month", "action", "label", "qid", "enwiki", "bnwiki", "what", "area", "dist_km",
           "en_views_month", "bn_views_month", "sitelinks", "photos_in_article", "korikath_photos", "korikath_files",
           "why", "hint"]


def approx(n):
    """An estimate rounded to two significant figures: 2,100; 780,000; 1.2 million."""
    from math import floor, log10
    if n <= 0:
        return "0"
    r = round(n, 1 - int(floor(log10(abs(n)))))
    return f"{r / 1e6:.1f} million" if r >= 1e6 else f"{r:,.0f}"


def wd_url(q):
    return f"https://www.wikidata.org/wiki/{q}"


def wiki_url(host, title):
    return f"https://{host}/wiki/" + urllib.parse.quote(title.replace(" ", "_"))


def file_url(name):
    return "https://commons.wikimedia.org/wiki/File:" + urllib.parse.quote(name.replace(" ", "_"))


def upload_url(subject_cat, korikath_cat):
    """Upload form with the subject's category and the Korikath category filled in."""
    cats = "|".join(c for c in (subject_cat, korikath_cat) if c)
    base = "https://commons.wikimedia.org/wiki/Special:UploadWizard"
    return base + ("?" + urllib.parse.urlencode({"categories": cats}) if cats else "")


def write(result, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, rows in result["lists"].items():
        with open(out / f"{name}.csv", "w", newline="", encoding="utf-8-sig") as f:
            cols = COLUMNS if result.get("suggest_existing") else [c for c in COLUMNS if not c.startswith("korikath")]
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({**r, "korikath_files": " | ".join(r["korikath_files"])})
    (out / "report.html").write_text(page(result), encoding="utf-8")
    return out


def _links(r, korikath_cat):
    e = html.escape
    parts = []
    if r["qid"]:
        parts.append(f'<a href="{e(wd_url(r["qid"]))}">Wikidata</a>')
    if r["enwiki"]:
        parts.append(f'<a href="{e(wiki_url("en.wikipedia.org", r["enwiki"]))}">English</a>')
    if r["bnwiki"]:
        parts.append(f'<a href="{e(wiki_url("bn.wikipedia.org", r["bnwiki"]))}">Bangla</a>')
    if r["action"] == "shoot":  # every row, while existing-photo suggestions are off
        parts.append(f'<a href="{e(upload_url(r["commonscat"], korikath_cat))}">Upload</a>')
    return " · ".join(parts)


def _korikath_cell(r):
    e = html.escape
    if r["action"] == "shoot":
        return '<span class="act shoot">Shoot</span><span class="sub">No Korikath photo yet</span>'
    files = "".join(f'<a class="file" href="{e(file_url(f))}">{e(f)}</a><span class="sub">{e(s)}</span>'
                    for f, s in zip(r["korikath_files"], r["korikath_sources"]))
    more = r["korikath_photos"] - len(r["korikath_files"])
    return (f'<span class="act place">Place a Korikath photo</span>{files}'
            + (f'<span class="sub">and {more} more</span>' if more > 0 else ""))


def page(result):
    e = html.escape
    areas = ", ".join(f'{a["name"]} ({a["radius_km"]} km)' for a in result["areas"])
    kcat = result["request"].get("upload_category", "Project Korikath")
    kor = result.get("suggest_existing", False)
    im = result["impact"]
    sections = []
    for name, (title, note) in TITLES.items():
        rows = result["lists"][name]
        body = "\n".join(
            f'<tr><td class="n">{i}</td><td><strong>{e(r["label"] or "")}</strong>'
            f'<span class="sub">{e(r["what"] or "")}</span></td>'
            f'<td class="n">{r["views_day"]:,.0f}</td><td>{e(r["area"] or "")}<span class="sub">'
            f'{r["dist_km"] if r["dist_km"] is not None else ""} km</span></td>'
            + (f'<td class="kor">{_korikath_cell(r)}</td>' if kor else '') + f'<td class="links">{_links(r, kcat)}</td></tr>'
            for i, r in enumerate(rows, 1)) or '<tr><td colspan="6">Nothing found.</td></tr>'
        sections.append(f"""<section><h2>{e(title)}</h2><p>{e(note)}</p>
<div class="wrap"><table><thead><tr><th>#</th><th>Subject</th><th>Views a day (approx.)</th><th>Area</th>{'<th>Korikath photo</th>' if kor else ''}
<th>Open</th></tr></thead><tbody>{body}</tbody></table></div></section>""")
    c = result["counts"]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Where to photograph: {e(result["request"].get("name", "request"))}</title>
<style>
:root {{ --bg:#fff; --fg:#111; --muted:#5b5b58; --rule:#111; --faint:#e4e4e0; --accent:#c2410c }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#0f0f0f; --fg:#f1f1ee; --muted:#a6a6a0; --rule:#f1f1ee; --faint:#2a2a28; --accent:#fb923c; color-scheme:dark }} }}
body {{ background:var(--bg); color:var(--fg); font:15px/1.5 Arial, Helvetica, sans-serif; margin:0; padding:32px max(16px, 4vw) 64px }}
main {{ max-width:1100px; margin:0 auto; display:grid; gap:36px }}
header {{ border-top:6px solid var(--rule); padding-top:14px; display:grid; gap:6px }}
h1 {{ font-size:clamp(26px,4vw,38px); margin:0; line-height:1.1 }}
h2 {{ font-size:20px; margin:0 }}
section {{ border-top:2px solid var(--rule); padding-top:12px; display:grid; gap:10px }}
p {{ margin:0; max-width:75ch; color:var(--muted) }}
.wrap {{ overflow-x:auto }}
table {{ border-collapse:collapse; width:100%; min-width:760px; font-size:14px }}
th {{ text-align:left; font-size:11.5px; letter-spacing:.06em; text-transform:uppercase; color:var(--muted); border-bottom:2px solid var(--rule); padding:6px 10px 6px 0 }}
td {{ border-bottom:1px solid var(--faint); padding:8px 10px 8px 0; vertical-align:top }}
td.n {{ font-variant-numeric:tabular-nums; text-align:right; padding-right:16px }}
.sub {{ display:block; color:var(--muted); font-size:12.5px }}
a {{ color:var(--accent) }}
.links {{ white-space:nowrap }}
.act {{ font-weight:700; display:block }}
.act.place {{ color:var(--accent) }}
.kor .file {{ display:block; overflow-wrap:anywhere; font-size:13px }}
</style>
<main>
<header><div class="sub">Generated {e(result["generated_at"])} · Areas: {e(areas)}</div>
<h1>Where to photograph: {e(result["request"].get("name", ""))}</h1>
<p><strong>{im["subjects"]:,} places</strong> here are missing a picture on Wikipedia or Wikidata. Their pages are
opened <strong>approximately {approx(im["views_day"])} times a day</strong> (approximately {approx(im["views_year"])} a
year) without a picture to see. Photograph them and, once the photos are on the pages, they would be seen about that
often. Each list puts the most-viewed first; the Upload link files your
photo under {e(kcat)}.</p></header>
{"".join(sections)}
</main></html>
"""
