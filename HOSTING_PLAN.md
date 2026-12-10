# Hosting plan: Reoa on Oracle Cloud (Always Free)

Status: **being built** on the `hosting` branch, in a separate copy (`E:/korikath_stats_tool/reoa_hosting`), so the
PC version keeps running unchanged. Hosted mode is off unless config.json turns it on (hosting.py).

| Part | State |
|---|---|
| Hosted-mode switch, address and port (`hosting.py`, `server.py`) | built, tested |
| Accounts, sign-up, approval, roles, super admin (`accounts.py`, `hosted.py`, `web_pages.py`) | built, tested |
| Admin-only actions; members' dashboard hides them | built, tested |
| Public report check `/verify` | built, tested |
| Emails: sign-up requests, decisions, password links (`mailer.py`) | built, tested with a stand-in mail server |
| Moving the data: saved crawls, archive, runs, register (`bundle.py`) | built, tested on the real data |
| Crawl schedule on the server (`schedule.py`, `install.py --linux`), emails after two failures in a row (`notify.py`) | built, tested (units generated; not yet run on a real server) |
| View counts filling the free hours, method M4 (section 1a) | built, tested |
| Donor logins (section 2a) | built, tested |
| Server setup: Caddy, Chromium, backups | not started |

Goal: Reoa runs on an Oracle Always Free server at our own domain. It crawls on its own schedule. Only
approved members can see it, and only admins can change anything.

---

## 1. Crawl schedule

On the PC, crawls run when the PC is switched on: a full crawl on Mondays, a quick check on the other days (both
at 9:00) and view counts daily. A server is always on, so it can run checks more often and spread them across the day.

How long each job takes now (from `runs/`):

| Job | Typical length |
|---|---|
| Quick check | ~6 min |
| Quick check + on-wiki usage | ~30 min |
| Full crawl + on-wiki usage | ~1 h |
| View counts (1/30 of the files a day) | ~55 min |

Schedule (decided; times in UTC). The jobs are spread evenly over the 24 hours, one every 8 hours, so our requests
to Wikimedia never bunch up:

| UTC | Job | Days |
|---|---|---|
| 00:30 | Quick check + usage | every day except full-crawl days |
| 00:30 | **Full crawl + usage** | Monday, Thursday |
| 16:30 | Quick check (no usage) | every day |
| 04:30 on the 1st | `validate.py --petscan` (independent count) | monthly |
| all other hours | **View counts** (see 1a) | every day |

Why this way:
- **Crawls 16 and 8 hours apart:** the longest crawl (~1 h) ends long before the next one starts, so at most one
  crawl is ever sending requests.
- **Off the hour:** each start time gets a random delay of up to 10 minutes (`RandomizedDelaySec=10min`), so we don't
  start at the same moment as the many other bots that run on the hour.
- **Full crawls on Monday and Thursday:** the full crawl replaces the 00:30 quick check on those days, so the two
  never compete for the lock. Monday and Thursday split the week into gaps of 3 and 4 days.
- **Usage check once a day:** it runs with the 00:30 job. It is the slow part, and on-wiki usage changes slowly.
- **Load per request is unchanged:** the crawler already sends one request at a time (never in parallel), with
  `maxlag=5`, backs off when Wikimedia is busy and identifies itself with a User-Agent. Running more often adds
  more runs a day, not a heavier load at any moment.

### 1a. View counts fill the time between crawls

**Now:**
- The views job runs once a day for ~55 min and updates 1/30 of the files, about 3,200 of 96,500.
- Every file is brought up to date once a month, so a file's view counts can be up to ~32 days behind.
- Wikimedia's view statistics (the Analytics API) allow 200 requests a minute and ask for one at a time. Reoa
  stays at or below 180.
- Each file takes 2 requests (all views, human views).

**The limit on what extra time can buy:**
- **New data:** Wikimedia adds one new day of counts per file per day, published a day or two late. Checking a file
  more than once a day gets nothing new.
- **Checking every file every day:** that would take ~193,000 requests a day, about 18 hours at 180/minute. It fits
  in the day, but it would hold Wikimedia's API near its limit almost all day, which is the opposite of easing the
  load on Wikimedia.

**Plan: every file every 2 days, spread over all the free hours at a slower pace.**

| | Now (PC) | Server |
|---|---|---|
| Files updated per day | 1/30 (~3,200) | 1/2 (~48,000) |
| How far behind a file can be | ~32 days | ~3–4 days |
| Requests per day | ~6,400 | ~97,000 (+ new files' histories) |
| Pace | up to 180/min, for ~1 h | **~75–90/min**, spread over ~21 h |
| Running time | ~55 min | about 21 h a day, in the gaps between crawls |

How it works:
- **Pacing:** instead of going as fast as allowed, the job works out its pace from what is left and how much time is
  left in its window. If the work is ahead, it slows down; it never goes above **120/min** (60% of the limit), even
  when it is behind.
- **Window:** from about 02:00 to 00:15 the next night (UTC), except around the 16:30 quick check. When a crawl starts
  (a scheduled one or an admin's button), the views job **pauses** until the crawl has finished, then continues where
  it left off. It already saves as it goes, so stopping at any point loses nothing.
- **Leftover work:** whatever isn't finished by the end of the window carries over to the next day. New files'
  one-time histories come first, as now.
- **The project's daily totals:** these become complete within ~3–4 days instead of a month, so the dashboard's "views
  per day" chart is no longer partial for most of the last month.

Code changes:
- **New setting:** `VIEWS_ROTATION_DAYS = 2` in `methodology.py`, separate from `ROTATION_DAYS`. The 30-day re-checks of
  locations, sizes and cached entries (which use the Commons API) stay as they are.
- **New option:** `tracker.py --views --until HH:MM`, with the adaptive pace and the pause during crawls.
- **Method version:** this changes how current the view figures are, so it becomes a new method version (M3 → M4).
  The PDF reports' methods text (`report.py`, "each day 1/30 of the files") changes to match.
- **Same API, same User-Agent, still one request at a time:** only the number of requests per day changes, and the
  rate stays well under the limit.

### 1b. How the schedule is run

How: **systemd timers** in place of Windows scheduled tasks. `Persistent=true` makes up a run missed while
the server was down, the existing `crawl.lock` stops two crawls overlapping, and logs go to `logs/scheduled.log`
as now. `install.py` gets a Linux branch that writes the timers. The Windows branch stays as it is.

## 2. Accounts, sign-up and admin approval

### Roles and states
- **Roles:**

  | Role | Can do |
  |---|---|
  | `member` | see everything, download reports |
  | `admin` | also run admin actions; approve, reject or disable members |
  | `superadmin` | also make members admins, remove admins, and do anything else an admin can |

- **One super admin:** you, created on the server from the command line
  (`python accounts.py --create-superadmin NAME EMAIL`). It can't be created, granted or removed from the web, and
  an admin can't disable or demote the super admin.
- **Admin changes:** granting or removing admin is for the super admin only, and it is logged.
- **Account states:** `pending` → `approved` (or `rejected`), later `disabled` if access is withdrawn.

### Flow
1. A visitor opens the site and sees only the **Log in / Sign up** page.
2. **Sign up** asks for name, email, password and "why do you need access" (a short note for the admins).
   The account is created as `pending`.
3. The admins are told about the request in two ways:
   - **By email:** every admin gets one, with the name, email, reason and a link to the request. An admin can
     turn these emails off in their own settings.
   - **In the dashboard:** an **Access requests** page for admins, with a count badge on the tab bar.
4. An admin clicks **Approve** or **Reject** (optional reason). Each decision is logged with who made it and when.
5. The applicant gets an email with the decision. Approved people can log in and use everything that isn't
   admin-only. A pending person who logs in sees "Your request is waiting for approval".
6. Admins can disable a member or reset a member's password. Only the super admin can make someone an admin.

### Email
- **How mail is sent:** through an outgoing mail account with Python's built-in `smtplib`. For example, a Gmail
  account used only for Reoa, with an app password.
- **Mail settings:** server, port, user and password go in a settings file on the server (`secrets.json`, readable
  only by the Reoa user). That file is never committed to git and never shown in the dashboard.
- **When sending fails:** the request still appears in the dashboard and the failure is logged, so no request is lost.
- **Mails sent:** new sign-up request (to admins), approved or rejected (to the applicant), password reset (to the
  person) and a scheduled crawl failing twice in a row (to admins).

### What sits behind what

| Needs login (any approved member) | Admin only |
|---|---|
| Dashboard and every page, data files, `/api/*` reads | Start crawl (quick or full) |
| Download PDF reports and contributor reports | Add, edit or remove donations (`POST /api/donations`) |
| PDF copies of search results (`/api/export.pdf`) | Start gap-finder runs (`/api/gaps/run`), tracking (`/api/gaps/track`) |
| Gap-finder results and CSVs | Approve, reject or disable accounts; manage admins |
| | Issuing operations: supersede a report, run validation |
| | Grant or remove admin (**super admin only**) |

### The one public page: report verification
Everything is behind login except the login and sign-up pages and **`/verify`**. That page lets a donor or anyone
else who received a Reoa PDF check it without an account:
- **What it accepts:** either a report ID (`KRK-P-...`) or the PDF itself (up to 20 MB). For a PDF, its SHA-256
  is computed on the server and the file is discarded straight away, never stored.
- **What it shows:** whether the report was issued by Reoa, its ID, its status (FINAL / PROVISIONAL / superseded, with
  the ID of the report that replaces it), its issue date and its issuer. That is the same answer
  `report.py --verify` gives.
- **What it never shows:** any statistics, file lists, contributor data or other part of the dashboard.
- **Abuse limit:** a small number of checks per minute from each address.

### How it's built (standard library only, as now)
- **Storage:** `accounts.sqlite` (Python's built-in `sqlite3`), outside the web-served folder. Tables: users,
  sessions, audit log.
- **Passwords:** `hashlib.scrypt` with a per-user salt. Plain passwords are never stored or logged.
- **Sessions:** a random token in a `Secure; HttpOnly; SameSite=Lax` cookie, expiring after 14 days of no use.
  Logging out deletes it on the server.
- **Every request is checked** in `server.py` before anything else runs, including `dashboard.html` and the data
  files, not only the API.
- **Abuse limits:** a short delay and lockout after repeated failed logins, a cap on sign-ups per hour, and a cap of one
  PDF at a time per person (PDFs are heavy).
- **CSRF:** every POST must carry the `X-Reoa` header (another site can't send it without a CORS preflight, which Reoa
  never approves) and, when the browser sends one, an `Origin` matching the site; the cookie is also `SameSite=Lax`.
- **HTTPS:** Caddy in front of Reoa, with automatic certificates for our domain. Reoa itself still listens only on
  `127.0.0.1`.

### 2a. Donor logins
Each image donation can have logins for its donor (one or several people at the organisation).
- **Who makes them:** an admin, on the Access page under **Donor logins**: the person's name and email, then **Make a
  login**. Their username is their email.
- **Their password:** they choose it themselves from a link emailed to them, which works for 7 days. Without a mail
  account on the server, the link is shown to the admin to pass on. **Send new link** makes a fresh one.
- **What a donor sees:** only `/donor`, their donation's page: the collection, how often the files are seen, where
  they are used, recognition on Commons and recent changes, the same figures as the dashboard's donation page; and
  **Download the donation's PDF report**. Notes and the agreement reference are never shown to them.
- **What a donor can't do:** see the dashboard, other donations, data files, other reports or any admin page. The
  server refuses all of it, not only the page.
- **Taking it away:** admins can disable a donor login (its sessions end at once) or give access again. A donor
  login can't be made an admin.

## 3. Will the scheduled crawls stop Oracle from reclaiming the server?

**Probably not on their own.** Oracle reclaims an Always Free server it considers idle. Its documentation defines
idle as CPU use at the 95th percentile below **20%** over 7 days. (Older reports also mention network and memory
thresholds. To be checked against the current documentation before setup.)

- **The 95th-percentile test:** to pass it, the CPU must be above 20% for more than 5% of the week, about
  **8.4 hours**.
- **Our CPU use is low:** with view counts filling the free hours (section 1a), something runs nearly all day, but
  it is mostly waiting for Wikimedia's servers, at about 1–2 requests a second. One Python process doing that uses
  only a few percent of CPU. On a 4-CPU server, even a fully busy single process is at most 25% of the machine.
  Running all day doesn't make the server busy in Oracle's sense.
- **PDF reports** use more CPU, but only for 5–15 seconds each.

Options:
1. **Upgrade the account to Pay-As-You-Go (recommended).** Reclaiming applies to free-trial and Always Free-only
   accounts. On Pay-As-You-Go, Always Free resources stay free, and you are charged only if you create something
   beyond the free limits. Set a budget alert of $1 as a safety net.
2. Choose a smaller server (1 CPU, 6 GB). The same work is then a larger share of the CPU. This helps, but may
   still not reach 20%.
3. Running fake load just to look busy: not recommended. It works against the spirit of the free tier and wastes
   resources.

Check: during the first week, watch the instance's CPU graph in the Oracle console to see where we actually are.

## 4. Other setup items

- **Chromium on the server** for PDFs (`report.py` already looks for `chromium`).
- **Code from git:** the issuing checks require the code to be committed, so the server gets the code with a
  `git clone` and updates with `git pull`.
- **`config.json` issuer:** set on the server.
- **Moving the data:** copy the data (~476 MB) from the PC once. After that, the server is the only machine
  that crawls; the PC stops its scheduled tasks so the two archives don't split.
- **Backups:** a nightly compressed copy of the data files and `accounts.sqlite`, kept 14 days, plus a weekly copy
  off the server (Oracle Object Storage, also free up to 20 GB).
- **Domain:** an `A` record pointing to a reserved public IP. Open ports 80 and 443 in both the VCN security list and
  the server's firewall (`iptables`).
- **Health:** the existing `/api/ping`, plus an alert to admins if a scheduled crawl fails twice in a row.

## Decisions (10 Dec 2026)

- **A. Sign-up notifications:** both email and a dashboard badge (section 2).
- **B. PDF verification:** public, at `/verify`. It is the only page without a login, and it shows nothing beyond the
  verification result (section 2).
- **C. Admins:** the project owner is the only super admin and adds other admins (section 2).
- **D. Schedule:** UTC, with jobs spread evenly over the day to spread the load on Wikimedia (section 1).

## Still needed before setup

- An outgoing mail account for Reoa, and its app password (you enter it on the server; it isn't sent through chat).
- An Oracle account upgraded to Pay-As-You-Go, with a budget alert (section 3).
- The subdomain to use, and access to its DNS settings.
