# Changelog

Every version of Reoa's code (tool version) and of what it counts (method version). Each entry says which
figures a change affects. Versions are recorded in every data file's metadata, every run record and every report.

## Tool 2.10.0 · Method M4 · unreleased (hosting branch)

- **Hosted mode** (`hosting.py`, HOSTING_PLAN.md): Reoa can run as a website on a server. Off unless config.json
  turns it on; on a PC nothing changes.
  - **Logins:** sign-up requests that admins approve or reject; roles member, admin and one super admin; donor
    logins that see only their own donation (`accounts.py`, `hosted.py`, `web_pages.py`).
  - **Admin-only:** crawls, donations and the gap finder's runs.
  - **Public:** only the login pages and `/verify`, which checks whether a PDF (or a report ID) was issued by Reoa.
  - **Emails** (`mailer.py`): sign-up requests to admins, decisions, password links, failed scheduled jobs.
  - **Schedule on a server** (`schedule.py`, `python install.py --linux`): systemd timers in place of Windows tasks.
    A Linux PC keeps the PC schedule (`linux.py`, `python3 install.py`, see 2.9.1 below).
  - **Moving the data** (`bundle.py`): every saved crawl, the archive and the registers, checked file by file.
- **Method M4:** view counts have their own rotation, `VIEWS_ROTATION_DAYS` (2 days), and the files waiting
  longest are updated first; files not reached in a run come first in the next.
  - **Paced runs:** `tracker.py --views --until HH:MM` spreads a run over a time window, at most 120 requests a
    minute, and pauses while a crawl runs.
  - **Figures affected:** none of the counts change, only how soon they are complete. File requests per file are at
    most a few days behind instead of up to a month, and the project's per-day totals are complete sooner.
  - **On a PC:** without `--until`, the daily views job now updates every file that is due (about half the files a
    day, several hours) instead of a thirtieth. Keep the PC version on M3 until the server takes over.

## Tool 2.9.3 · Method M3 · 2026-12-31

- **Scheduled crawls list:** the daily view-count job is now called "View counts"; it was listed as a second "Quick
  check". The Overview's "next" crawl no longer counts that job as one.

No figure changed.

## Tool 2.9.2 · Method M3 · 2026-12-31

- **View-count progress on more pages:** the progress bar of the daily view-count job, until now only on Reach → File requests,
  is also on the Overview and the Crawls page while the job runs.

No figure changed.

## Tool 2.9.1 · Method M3 · 2026-12-31

- **Reoa runs on Linux too**, with the same features, times and data files. `python3 install.py` adds the **Reoa**
  shortcut to the applications menu and the Desktop, and sets up the same three scheduled tasks as systemd user timers
  (`linux.py`). `run.sh` does what `run.bat` does. Nothing changes on Windows.

No figure changed.

## Tool 2.9.0 · Method M3 · 2026-12-09

- **Image donations** (new **Donations** page, `#/donations`): organisations' image donations, each kept under one
  parent category inside the Korikath tree.
  - **Register a donation** on the page (or `python donations.py add`): donor, parent category, and optionally its
    name, date of agreement, reference and notes. Notes stay in Reoa and are never printed. The register is
    `donations.json`, fingerprinted and archived like other data files.
  - **Each donation's figures** are Reoa's existing figures, limited to the files in its category and below it:
    - files, categories, size and growth
    - file requests and top files
    - on-wiki usage
    - quality, featured and valued images
    - the map and largest files
    - each crawl's changes, removed files and the usage log
  - **Left out:** uploader statistics, devices and the time from taking a photo to uploading it. In a donation they
    describe how the media were transferred, not the collection.
  - **Donation reports:** **Download PDF report** on a donation, or `python report.py --donation ID`, issues a
    report for the collaborator with ID `KRK-D-...`. It is validated, registered and archived like project and
    contributor reports.
- **Method M3** adds definition **D19** (a donation's files) and limitation **L18**:
  - donations are defined by category
  - changes are matched by category
  - usage changes are matched by the file's current name

No existing figure changed: a donation's figures are the project's own, computed on part of the tree. Treating
the whole project as one donation reproduces every project figure (tested).

## Tool 2.8.0 · Method M2 · 2026-12-04

- **What the gap finder has added** (Where to photograph → What it has added, `#/photograph/impact`): a follow-up
  of every place the gap finder has suggested.
  - **Check now** looks at each place's Wikidata image and article photos now. Each place is either:
    - **filled with a Korikath photo** that wasn't there when it was suggested
    - **filled by someone else's photo**
    - **still open**
  - It counts:
    - Korikath photos placed on articles
    - Wikidata images set
    - photos uploaded after the suggestion
    - **views since placed:** the articles' page views from the day each photo appeared, from the pageviews API,
      so approximate
    - **views a day** from now on

    By search, with a table of every photo placed. Also `python find_gaps.py --track` (`gaps_track.py`).
  - **It runs by itself after every crawl that checks on-wiki usage** (the daily quick check and the weekly full
    crawl), once the crawl has released its lock. A problem with it is logged and never fails the crawl.
  - **What counts:**
    - **Pages that had no photos when suggested:** any photo now is new.
    - **Pages that had one or two:** a Korikath photo needs proof it came later (the usage log, or its upload
      date).
    - Each place counts once, from its first suggestion.
    - It shows what was filled after a suggestion, not that the suggestion caused it.
- **Every finished search is recorded for good** in `gaps/suggestions.jsonl`, so running a search again doesn't move
  the date its places were first suggested. Searches made before this version are recorded from their saved results,
  so they count from their latest run (4 December 2026).
- **Small areas:** the summary gives views per hour when they are under one a minute, instead of "0 times every
  minute".

No figure changed.

## Tool 2.7.0 · Method M2 · 2026-12-04

- **Where to photograph** (new page, `#/photograph`): the gap finder. Give it a volunteer's areas, as a name, a
  Wikidata ID, or a position or Google Maps link, each with a radius. It lists the nearby places that need a new
  photograph, most-viewed first:
  1. Wikidata entries with no image whose Wikipedia articles have no photographs
  2. English Wikipedia articles with no photographs
  3. English articles with only one or two

  The page shows a summary for the volunteer, and makes a PDF for them in Reoa's style plus each list as CSV.
  Searches run in the background with an approximate progress bar and can be reopened later. Also
  `python find_gaps.py` (`gaps_*.py`).
  - **What counts:**
    - **Places:** those with coordinates within the radius, leaving out people, events and electoral areas.
    - **Photographs:** logos, maps, icons and flags don't count.
    - **Views:** 60-day averages of English and Bangla page views, so they are shown as approximate.
  - **What it isn't:**
    - It only reads; it never edits a wiki.
    - Its data in `gaps/` is working data: not statistics, not archived, not in git.
    - The PDF is a worklist, not an issued report.
- The dashboard now has six pages; the tab bar ends with **Where to photograph**.
- The server's idle shutdown waits while a gap finder search runs.

No figure changed.

## Tool 2.6.1 · Method M2 · 2026-11-27

- **Jump links and tabs work on every click:** clicking a link to the section already in the address (e.g. Reach →
  File requests again after scrolling away) did nothing, since the address didn't change. It now goes back to that
  section, on every page.

No figure changed.

## Tool 2.6.0 · Method M2 · 2026-11-27

- **Top viewed files** (Reach → Top viewed files, `#/reach/top-viewed`): the most viewed (most requested) files for
  all time, a year, a month or a range of months, filtered by uploader, device, device brand or type, category,
  kind of media, assessment and upload date, or the uploaders, devices, brands, types, categories, months or years
  ranked by their files' requests. Periods stop at the common views cutoff, as every views total does. The address
  holds the query. Also `python top_viewed.py` (`top_viewed.py`).
- **Every search and query result downloads as CSV and PDF:** top viewed files, files by uploader in a category and
  everyone who uploaded to it, all uploaders, devices, categories, removed files and on-wiki usage changes. The PDF
  is a data extract (`exports.py`): it states its query, rows, time, crawl and the SHA-256 of its rows, and that it
  is not an issued report (no report ID, no checks, not in the register). At most 5,000 rows per PDF; the CSV has
  them all.
- The "Files by uploader in a category" CSV is unchanged apart from its file name, which now also holds the time.
- **Top subheadings name only Project Korikath:** the project PDF report's heading no longer says "Wikimedia
  Commons · Project Korikath", and the dashboard's subtitle shows "Project Korikath" (still linking to its category)
  instead of "Category:Project Korikath". The data-source notes in the reports' appendices still name Commons.

No figure changed.

## Tool 2.5.0 · Method M2 · 2026-11-18

**The tool is now called Reoa**, a Bangla word for a short yearly summary drawn from the ledger: income and
spending, what is owed and what is due. It was called Korikath Tracker. Project Korikath, the Commons project it counts,
keeps its name.

- **Everywhere the tool names itself:** dashboard title and page titles, the "Built by" line, PDF reports ("Made
  with Reoa ..."), `--version`, messages, help texts and documentation.
- **Shortcut and scheduled tasks:** run `python install.py` once. It makes the **Reoa** shortcut and the
  "Reoa (...)" tasks, and removes the old "Korikath Tracker" shortcuts and tasks.
- **The name** is explained in the README, at the top of `tracker.py`, and on the dashboard (Activity → Data
  status, and as the title's tooltip).
- **Logo and icon:** a column of amounts in a ledger closed by a double rule, the bookkeeper's sign for a final
  total. It is drawn on a 16 x 16 grid in black and white (defined once, in `brand.py`), and appears next to the
  dashboard title, as the browser tab icon, at the top of the first page of every PDF report, as the shortcut
  icon (`reoa.ico`, replacing the sunburst `korikath.ico`) and as `logo.svg` in the README.
- **User agent** in `config.example.json`: `Reoa/1.0 (...)`.
- Code file names (`tracker.py` etc.), data files, report IDs and PDF file names are unchanged.

No figure changed.

## Tool 2.4.1 · Method M2 · 2026-11-09

- **The PDF reports use Swiss Mono too**, matching the dashboard:
  - **Type and layout:** Archivo type with uppercase headings and labels, black rules, ruled grids of key figures,
    and no rounded corners.
  - **Status and checks:** FINAL is a solid black badge and PROVISIONAL an outlined one. Failed checks are inverted
    black, and checks not run are struck through.
  - **Charts:** black and grey.

  Photographs stay in colour.
- Wording: "file requests counted after that" (it said "views"). The wording test now catches that phrase.

## Tool 2.4.0 · Method M2 · 2026-11-09

**The dashboard has a new look: Swiss Mono.**

- **Colour:** black, white and greys only. Dark mode is the exact inverse, white on black. Emphasis comes from weight,
  size, rules and solid fills, never colour:
  - the Removed box has an inverted black heading bar
  - removed and deleted badges are solid black, added ones are outlined
  - a category a file left is struck through
- **Type and layout:** Archivo type with uppercase headings. Boxes give way to black rules, and there are no rounded
  corners.
- **Charts:** black and grey; the category tree map uses greys.

No content, page or figure changed.

## Tool 2.3.1 · Method M2 · 2026-11-09

- **Overview order:** key figures first, then the growth charts, then the Removed box, then Latest.
- The "Uses on other wikis" chart shows four plain dates ("25 Oct", "30 Oct", ...) instead of crowded,
  overlapping labels.

## Tool 2.3.0 · Method M2 · 2026-11-09

**The dashboard is reorganised** from 8 pages into 5, reached from a tab bar at the top:

| Page | What is on it |
|---|---|
| **Overview** | The Removed box, then cumulative charts (files, file requests, uploaders, quality / featured / valued, collection size, uses on other wikis), each linking to its page; key figures; latest changes |
| **Collection** | Media over time, category tree, map, devices and metadata |
| **Reach** | On-wiki usage and file requests |
| **Uploaders** | Uploaders, one uploader's page, files by uploader in a category |
| **Activity** | Changes, the on-wiki usage change log, crawls and data status |

Sections have their own addresses, e.g. `#/activity/crawls`, `#/reach/file-requests`, `#/uploaders/files?c=…&u=…`.
Every chart and table is unchanged; only where it appears changed.

## Tool 2.2.2 · Method M2 · 2026-11-05

- **Page addresses follow the new names:**
  - `#/file-requests` (was `#/views`)
  - `#/uploaders` and `#/uploaders?u=Name` (was `#/contributors`)
  - `#/uploader-files?c=…&u=…` (was `#/user-files`)

  The old addresses now open the overview.

## Tool 2.2.1 · Method M2 · 2026-11-05

- **The dashboard uses the same wording as the PDF reports:**
  - "File requests" for views, and "Not flagged as automated" for by people
  - "Uploaders" for contributors
  - "Most requested" for most viewed
  - "Files by uploader" for files by contributor

  Only the visible text changed: page addresses (`#/views`, `#/contributors?u=Name`) stay, so saved links keep
  working. "OpenStreetMap contributors" stays, as that is OpenStreetMap's required credit.
- A test keeps the old wording out of the dashboard.

## Tool 2.2.0 · Method M2 · 2026-11-05

No change to what is counted (the method stays M2). The PDF report becomes a document readers can rely on and check:

- **Every report is issued.** It has a report ID (`KRK-P-20261105-0815Z-352ffc6d`; `C` for an uploader report), a
  status (FINAL or PROVISIONAL) and a fingerprint, and is recorded in the register of issued reports
  (`published/register.jsonl`, hash-chained; `published/register.csv` for publishing). Its manifest
  (`published/manifests/<ID>.json`, a few KB) records the archive state of its inputs, the fingerprints of its figures,
  page and PDF, the checks, the image credits and the versions. **The PDF itself is not stored.**
- **Checks before issue** (`validate.py`):
  - errors: the snapshot is consistent, totals add up, view totals are recomputed independently, every data file
    matches its metadata, the rules match the method version, the archive is intact
  - freshness: the code is committed, there was a full crawl in the last 8 days and a crawl in the last 3, the
    datasets cover at least 99% of files and are current, an issuer is named
  - cross-checks: an independent count with PetScan (monthly, `python validate.py --petscan`), a live spot check of
    30 random files, a recent full re-read of the assessment categories

  Any failed error or freshness check makes the report PROVISIONAL: it gets a watermark, the reasons on its cover and
  `_PROVISIONAL` in its file name.
- **Commands:**
  - `python report.py --verify FILE.pdf` checks whether a PDF was issued and gives its status, including SUPERSEDED.
  - `python report.py --rebuild ID` regenerates a report from its archive state, with the code recorded in it, and
    compares figures and page.
  - `python report.py --supersede OLD --by NEW --reason "..."` records a correction, written to `published/ERRATA.md`.
  - `python report.py --register` lists issued reports.
- **New pages in the PDF:**
  - a cover with report ID, status, fingerprint, issuer, versions and how to verify
  - "1. How to rely on this report"
  - "2. Checks before issue"
  - a source line under every section (its data, as of when, how complete, definitions, API)
  - appendices A–H: methods, definitions, limitations (with what they amount to in this report), provenance, method
    versions and corrections, licences, credits and privacy, glossary, how to verify

  The footer of every page carries the report ID and status.
- **Images:** every thumbnail shows its author and licence from Commons. Files without them, or marked as showing
  identifiable people (personality rights), are not reproduced. `config.json` → `thumbnails`: `safe` (default), `all`
  or `none`.
- **Privacy:** `config.json` → `contributor_opt_out` lists uploaders who asked not to be named. They are counted in
  every total, named nowhere in reports, and get no uploader report.
- **Neutral wording:** "file requests" (not "views"), "not flagged as automated" (not "by people"), "uploaders" (not
  "contributors"). A test rejects promotional or overstated words in the report code.
- New `config.json` keys: `issuer` (name, role, contact), `report_licence` (default CC BY 4.0),
  `public_register_url`, `thumbnails`, `contributor_opt_out`.
- Tests: `tests/test_reports.py`.

## Tool 2.1.0 · Method M2 · 2026-11-05

**Method M2 (changes to what is counted):**

- **File requests ("views") are totalled to one common cutoff.** Totals cover complete months from January 2015 to
  the last month that *every* counted file has been counted through (the daily updates reach different files on
  different days). Requests counted after the cutoff are shown apart as partial, and never added. Before, each file's
  total ran to its own last update, so the project total mixed different end dates. This affects:
  - all view totals: project, per category, per file and per uploader, in the dashboard and both PDF reports
  - the yearly table in the report

  On 5 Nov 2026 the cutoff is September 2026. 948,504 requests counted in October and November are left out until
  every file has been counted through October.
- **A thirtieth of the files is re-checked every day** (every file once a month):
  - its original upload time and uploader, since accounts get renamed and early versions get hidden or restored
  - its current size; a file overwritten with a new version has its camera data and size looked up again
  - lookups that found nothing before are retried at every run, instead of never again

**Tool 2.1.0 (changes to the program):**

- **"Data used" table** in the PDF report and on the dashboard's Crawls page: how current each dataset is ("as of",
  UTC) and how many of the crawl's files it covers. The dashboard also shows which tool version, method version and
  code commit built it.
- **Reports compute every figure from the data files directly** (`tracker.build_payload`). Before, they read the
  copy embedded in `dashboard.html`, which could be older than the data.
- **PDFs are no longer stored in the archive.** Only their SHA-256 fingerprint is kept, with the data state they
  were built from, together with a fingerprint of all the figures in the report. `python archive.py find <pdf>` still
  says whether the tracker issued a PDF and from which data.
- **Crawls record when they started and finished** (`crawl_started_at`, `crawl_finished_at` in the snapshot and in
  `history.json`).
- **Label fix:** assessment dates are labelled "in the category since", not "promoted" (limitation L12).
- Tests for all of the above (`tests/test_figures.py`).

## Tool 2.0.0 · Method M1 · 2026-11-05

The first versioned release. Everything before it is "version 1" (unversioned, 23 Oct – 4 Nov 2026).

**Method M1 (changes to what is counted):**

- **All times are UTC.** Before this, times were shown in Bangladesh Standard Time (UTC+6), labelled "BST". Days and
  months used for grouping are now UTC days and months. This affects:
  - uploads per day and month (the growth charts)
  - promotions per month
  - contributors' first and latest upload and their active months
  - "new in the last 30 days"
  - the take-to-upload gap
  - the views job's day boundary

  A file uploaded between 00:00 and 06:00 Bangladesh time now falls on the previous day (and, at a month's start, in
  the previous month). Totals are unchanged.
- **One methodology register.** Every rule and threshold now lives in `methodology.py` (definitions D01–D18,
  limitations L01–L17), unchanged in value. The only change is that the who-made-it lookup's limits moved there too.

**Tool 2.0.0 (changes to the program):**

- `version.py`: tool version, method version, code commit and build information, recorded everywhere.
- Every data file has a metadata sidecar (`<file>.meta`, JSON): what it is, its format version, the tool and method
  version, when and by which run it was written, how complete it is, and the SHA-256 of the data file it describes.
- Every job writes a run record in `runs/` (what ran, when, with which code, how many requests, whether it finished,
  what it read and wrote), linked to its archive state.
- `usage_log.csv` and `removed_files.csv` times are UTC (`2026-11-04 04:59 UTC`); the old "BST (UTC+6)" texts were
  converted once. The archive keeps the original files.
- PDF file names end in UTC time, e.g. `Korikath_statistics_report_2026-11-05_0523Z.pdf`.

## Before 2.0.0 (unversioned)

- 2026-11-04: who made each change (`attribution.py`): user and diff or log link for category and usage changes.
- 2026-11-04: data archive (`archive.py`): every state of every data file, with a hash-chained register.
- 2026-11-04: "Files by contributor" page (`user_files.py`).
- 2026-10-23 – 2026-11-03: crawler, dashboard, usage, views, assessments, devices, PDF reports.
