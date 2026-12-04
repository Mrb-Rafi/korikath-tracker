"""Gap finder from the command line: where can a volunteer add photos that many people will see?

The same as the dashboard's Where to photograph page. Give it a request file with the volunteer's areas; it lists,
most-viewed first, the places that need a new photograph:
  1. Wikidata items with no image whose Wikipedia articles have no photographs
  2. English Wikipedia articles with no photographs
  3. English Wikipedia articles with only one or two

    python find_gaps.py gaps/requests/shantinagar_puran_dhaka.json
    python find_gaps.py gaps/requests/shantinagar_puran_dhaka.json --refresh   ignore the 7-day cache
    python find_gaps.py gaps/requests/shantinagar_puran_dhaka.json --pdf       also save the volunteer's PDF
    python find_gaps.py gaps/output/shantinagar_puran_dhaka/result.json --from-result --pdf
                                                                               PDF of an earlier search, no new requests
    python find_gaps.py --track          follow up every earlier suggestion: which places now have a Korikath
                                         photo, and the views since (gaps_track.py)

Results go to gaps/output/<request name>/, as from the dashboard. Read-only: it never edits a wiki.
"""
import argparse
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import gaps_collect  # noqa: E402
import gaps_finder  # noqa: E402
import gaps_jobs  # noqa: E402
import gaps_output  # noqa: E402
from gaps_client import Client  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("request", nargs="?", help="request file (JSON)")
    ap.add_argument("--track", action="store_true",
                    help="follow up every earlier suggestion instead of searching (gaps_track.py)")
    ap.add_argument("--out", help="output folder (default: gaps/output/<request name>)")
    ap.add_argument("--refresh", action="store_true", help="fetch everything again, ignoring the cache")
    ap.add_argument("--pdf", action="store_true", help="also save the worklist as a PDF for the volunteer")
    ap.add_argument("--from-result", action="store_true",
                    help="the file given is a result.json from an earlier search: rebuild its outputs without asking "
                         "Wikimedia again (use with --pdf)")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.track:
        import gaps_track
        rec = gaps_track.check(Client(gaps_jobs.CACHE, ttl_days=0.25, refresh=args.refresh), trigger="command line")
        t = rec["totals"]
        print()
        print(f"Suggested places: {t['suggested']:,}. With a Korikath photo now: {t['korikath']:,} "
              f"({t['article_usages']:,} article uses, {t['wikidata_images']:,} Wikidata images, {t['new_photos']:,} "
              f"photos uploaded after the suggestion). Filled by others: {t['others']:,}. Still open: {t['open']:,}.")
        print(f"Views of those pages since the photos appeared: approximately {gaps_output.approx(t['views_since'])}; "
              f"approximately {gaps_output.approx(t['views_day_now'])} a day from now on.")
        print(f"Saved to {gaps_track.TRACKING}")
        return 0
    if not args.request:
        ap.error("give a request file, or --track")

    data = json.loads(Path(args.request).read_text(encoding="utf-8"))
    request = data["request"] if args.from_result else data
    stem = Path(args.request).parent.name if args.from_result else Path(args.request).stem
    out_dir = Path(args.out) if args.out else gaps_jobs.OUTPUT / stem
    if args.from_result:
        result = data
    else:
        client = Client(gaps_jobs.CACHE, refresh=args.refresh)
        try:
            result = gaps_finder.find_gaps(request, client, BASE)
        except gaps_collect.AreaNotFound as e:
            print(f"\n{e}\n\nAdd the position to the area in {args.request} and run again.", file=sys.stderr)
            return 2
    out = gaps_output.write(result, out_dir)
    if not args.from_result:
        import gaps_track
        gaps_track.record_suggestions(result, stem)  # kept for good, so the follow-up knows when it was suggested
    if args.pdf:
        import gaps_pdf
        print(f"PDF: {gaps_pdf.write_pdf(result, out / gaps_jobs.pdf_name(result, stem))}")
    if args.from_result:
        return 0

    im = result["impact"]
    print(f"\n{im['subjects']:,} places with no photo; their pages are opened approximately "
          f"{gaps_output.approx(im['views_day'])} times a day without one. {im['near']:,} are within {im['walk_km']:g} km.")
    for name, rows in result["lists"].items():
        print(f"\n{gaps_output.TITLES[name][0]} ({len(rows)} shown)")
        for i, r in enumerate(rows[:10], 1):
            print(f"  {i:>2}. {r['views_day']:>7,.0f} a day  {r['label']}  [{r['qid'] or '-'}]  {r['dist_km']} km")
    print(f"\nAPI requests: {result['api']['requests']}, from cache: {result['api']['cache_hits']}")
    print(f"Written to {out}  (report.html, list1.csv, list2.csv, list3.csv, result.json)")


if __name__ == "__main__":
    sys.exit(main())
