"""The pages of a hosted Reoa that aren't the dashboard: log in, sign up, waiting for approval, passwords, the
person's account, admins' access page, and the public report check (/verify). Swiss Mono like the dashboard.

Every form posts with fetch and the X-Reoa header, which another website can't send without a CORS preflight
that the server never approves (the same protection the dashboard's buttons have).
"""

import html
import json
import urllib.parse

import brand

esc = html.escape

CSS = """
:root { --bg:#fff; --text:#000; --muted:#5c5c5c; --border:#d4d4d4; --rule:#000; --surface-2:#f0f0f0; --bad:#a00; }
@media (prefers-color-scheme: dark) { :root { --bg:#000; --text:#fff; --muted:#a6a6a6; --border:#3a3a3a; --rule:#fff;
  --surface-2:#1a1a1a; --bad:#f77; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:15px/1.5 "Archivo","Helvetica Neue",Helvetica,Arial,sans-serif; }
.wrap { max-width: 980px; margin: 0 auto; padding: 28px 20px 60px; }
.narrow { max-width: 440px; }
header { display:flex; justify-content:space-between; align-items:flex-end; border-bottom:2px solid var(--rule);
  padding-bottom:10px; margin-bottom:26px; gap:12px; flex-wrap:wrap; }
.brand { display:flex; align-items:center; gap:10px; font-size:26px; font-weight:800; letter-spacing:-.02em; margin:0;
  color:var(--text); text-decoration:none; }
.brand svg { width:26px; height:26px; }
h2 { font-size:13px; text-transform:uppercase; letter-spacing:.08em; border-bottom:1px solid var(--rule);
  padding-bottom:4px; margin:30px 0 12px; }
.sub { color:var(--muted); font-size:13px; }
label { display:block; font-size:13px; font-weight:600; margin:12px 0 4px; }
input[type=text], input[type=email], input[type=password], textarea { width:100%; font:inherit; padding:7px 9px;
  border:1px solid var(--rule); border-radius:0; background:var(--bg); color:var(--text); }
textarea { min-height: 90px; }
.btn { font:inherit; font-size:13px; padding:6px 14px; border:1px solid var(--rule); background:var(--bg);
  color:var(--text); cursor:pointer; text-decoration:none; display:inline-block; }
.btn.primary { background:var(--text); color:var(--bg); font-weight:700; }
.btn:disabled { opacity:.5; cursor:not-allowed; }
.row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-top:16px; }
.msg { margin-top:12px; min-height:1.5em; }
.msg.bad { color:var(--bad); }
a { color:var(--text); }
table { border-collapse:collapse; width:100%; font-size:13.5px; }
th, td { text-align:left; padding:7px 8px; border-bottom:1px solid var(--border); vertical-align:top; }
th { border-bottom:1px solid var(--rule); font-size:12px; text-transform:uppercase; letter-spacing:.06em; }
.tag { font-size:11px; text-transform:uppercase; letter-spacing:.06em; border:1px solid var(--rule); padding:1px 5px; }
.result { border:2px solid var(--rule); padding:14px 16px; margin-top:16px; }
.result.bad { border-color: var(--bad); }
.result b.big { font-size:20px; display:block; margin-bottom:6px; }
dl { display:grid; grid-template-columns: max-content 1fr; gap:4px 16px; margin:8px 0 0; }
dt { color:var(--muted); }
dd { margin:0; }
"""

JS_COMMON = """
const $ = (id) => document.getElementById(id);
async function post(url, data, raw) {
  const r = await fetch(url, {method: "POST", headers: raw ? {"X-Reoa": "1", "Content-Type": "application/pdf"}
                                                         : {"X-Reoa": "1", "Content-Type": "application/json"},
                              body: raw ? data : JSON.stringify(data || {})});
  let body = {};
  try { body = await r.json(); } catch (e) {}
  return {ok: r.ok, status: r.status, body};
}
function say(id, text, bad) { const m = $(id); m.textContent = text || ""; m.className = "msg" + (bad ? " bad" : ""); }
const escH = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}[c]));
"""


def layout(title, body, script="", user=None, narrow=False):
    nav = ""
    if user:
        links = ['<a href="/">Dashboard</a>', '<a href="/account">Your account</a>']
        if user["role"] == "donor":
            links[0] = '<a href="/donor">Your donation</a>'
        if user["role"] in ("admin", "superadmin") and user["status"] == "approved":
            links.insert(1, '<a href="/admin/users">Access</a>')
        links.append('<a href="#" id="logoutLink">Log out</a>')
        nav = f'<nav class="sub">{" · ".join(links)}</nav>'
    logout = ('document.getElementById("logoutLink")?.addEventListener("click", async (e) => { e.preventDefault(); '
              'await post("/auth/logout"); location.href = "/login"; });') if user else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · Reoa</title><link rel="icon" href="/favicon.ico">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@400;600;700;800&display=swap">
<style>{CSS}</style></head>
<body><div class="wrap{' narrow' if narrow else ''}">
<header><a class="brand" href="/">{brand.mark_svg(ink="currentColor", paper="var(--bg)")}Reoa</a>{nav}</header>
<main>{body}</main></div>
<script>{JS_COMMON}{logout}{script}</script></body></html>"""


def login_page(note=""):
    body = f"""<h1>Log in</h1>
<p class="sub">Reoa, the statistics of Project Korikath, is open to approved members.</p>
{f'<p class="msg">{esc(note)}</p>' if note else ''}
<form id="f"><label for="email">Email</label><input type="email" id="email" autocomplete="username" required>
<label for="pw">Password</label><input type="password" id="pw" autocomplete="current-password" required>
<div class="row"><button class="btn primary" type="submit">Log in</button>
<a href="/forgot" class="sub">Forgot your password?</a></div><p class="msg" id="msg" role="status"></p></form>
<h2>No account yet?</h2><p><a class="btn" href="/signup">Ask for access</a></p>
<p class="sub">Checking a Reoa PDF report? <a href="/verify">Verify it here</a>, no account needed.</p>"""
    script = """$("f").addEventListener("submit", async (e) => {
  e.preventDefault(); say("msg", "Logging in…");
  const r = await post("/auth/login", {email: $("email").value, password: $("pw").value});
  if (r.ok) { const n = new URLSearchParams(location.search).get("next"); location.href = n && n.startsWith("/") && !n.startsWith("//") ? n : "/"; }
  else say("msg", r.body.error || "Couldn't log in.", true);
});"""
    return layout("Log in", body, script, narrow=True)


def signup_page():
    body = """<h1>Ask for access</h1>
<p class="sub">An admin reads every request. You can use Reoa once yours is approved; we'll email you.</p>
<form id="f"><label for="name">Your name</label><input type="text" id="name" maxlength="100" autocomplete="name" required>
<label for="email">Email</label><input type="email" id="email" maxlength="254" autocomplete="email" required>
<label for="pw">Password <span class="sub">(at least 10 characters)</span></label>
<input type="password" id="pw" minlength="10" maxlength="200" autocomplete="new-password" required>
<label for="reason">Why do you need access? <span class="sub">(your role in or around Project Korikath)</span></label>
<textarea id="reason" maxlength="1000" required></textarea>
<div class="row"><button class="btn primary" type="submit" id="go">Send request</button>
<a href="/login" class="sub">Back to log in</a></div><p class="msg" id="msg" role="status"></p></form>"""
    script = """$("f").addEventListener("submit", async (e) => {
  e.preventDefault(); $("go").disabled = true; say("msg", "Sending…");
  const r = await post("/auth/signup", {name: $("name").value, email: $("email").value, password: $("pw").value,
                                        reason: $("reason").value});
  if (r.ok) { $("f").innerHTML = "<p><b>Request sent.</b> An admin will look at it; you'll get an email when it's decided.</p>"; }
  else { $("go").disabled = false; say("msg", r.body.error || "Couldn't send the request.", true); }
});"""
    return layout("Ask for access", body, script, narrow=True)


def waiting_page(user):
    texts = {"pending": ("Your request is waiting for approval",
                         "An admin will look at it soon. You'll get an email when it's decided."),
             "rejected": ("Your request was not approved",
                          "If you think this is a mistake, contact the project's admins."),
             "disabled": ("Your access has been withdrawn",
                          "If you think this is a mistake, contact the project's admins.")}
    head, text = texts.get(user["status"], texts["pending"])
    note = f'<p class="sub">Note from the admin: {esc(user["note"])}</p>' if user.get("note") and user["status"] != "pending" else ""
    body = f"<h1>{esc(head)}</h1><p>{esc(text)}</p>{note}<p class='sub'>Signed in as {esc(user['email'])}.</p>"
    return layout(head, body, user=user, narrow=True)


def forgot_page():
    body = """<h1>Forgot your password?</h1>
<form id="f"><label for="email">Your account's email</label><input type="email" id="email" required>
<div class="row"><button class="btn primary" type="submit">Email me a link</button><a href="/login" class="sub">Back to log in</a></div>
<p class="msg" id="msg" role="status"></p></form>"""
    script = """$("f").addEventListener("submit", async (e) => {
  e.preventDefault();
  const r = await post("/auth/forgot", {email: $("email").value});
  say("msg", r.ok ? "If there is an account with this email, a link to set a new password is on its way. It works for 24 hours."
                  : (r.body.error || "Something went wrong."), !r.ok);
});"""
    return layout("Forgot your password", body, script, narrow=True)


def reset_page():
    body = """<h1>Set a new password</h1>
<form id="f"><label for="pw">New password <span class="sub">(at least 10 characters)</span></label>
<input type="password" id="pw" minlength="10" autocomplete="new-password" required>
<label for="pw2">Again</label><input type="password" id="pw2" minlength="10" autocomplete="new-password" required>
<div class="row"><button class="btn primary" type="submit">Set password</button></div><p class="msg" id="msg" role="status"></p></form>"""
    script = """$("f").addEventListener("submit", async (e) => {
  e.preventDefault();
  if ($("pw").value !== $("pw2").value) return say("msg", "The two passwords differ.", true);
  const r = await post("/auth/reset", {token: new URLSearchParams(location.search).get("token"), password: $("pw").value});
  if (r.ok) $("f").innerHTML = '<p><b>Password set.</b> <a href="/login">Log in</a> with it now.</p>';
  else say("msg", r.body.error || "Couldn't set the password.", true);
});"""
    return layout("Set a new password", body, script, narrow=True)


def account_page(user):
    admin = user["role"] in ("admin", "superadmin")
    notify = (f"""<h2>Emails</h2><label><input type="checkbox" id="notify"{' checked' if user['notify'] else ''}>
Email me when someone asks for access, and when a scheduled job fails twice in a row</label><p class="msg" id="nmsg" role="status"></p>""" if admin else "")
    role = {"superadmin": "Super admin", "admin": "Admin", "member": "Member", "donor": "Donor"}[user["role"]]
    body = f"""<h1>Your account</h1>
<dl><dt>Name</dt><dd>{esc(user['name'])}</dd><dt>Email</dt><dd>{esc(user['email'])}</dd>
<dt>Role</dt><dd>{role}</dd><dt>Member since</dt><dd>{esc(user['created_at'][:10])}</dd></dl>
<h2>Change your password</h2>
<form id="f" style="max-width:420px"><label for="old">Current password</label><input type="password" id="old" autocomplete="current-password" required>
<label for="pw">New password <span class="sub">(at least 10 characters)</span></label><input type="password" id="pw" minlength="10" autocomplete="new-password" required>
<div class="row"><button class="btn primary" type="submit">Change password</button></div>
<p class="msg" id="msg" role="status"></p></form>
<p class="sub">Changing your password logs you out everywhere, including here.</p>{notify}"""
    script = """$("f").addEventListener("submit", async (e) => {
  e.preventDefault();
  const r = await post("/auth/password", {old: $("old").value, password: $("pw").value});
  if (r.ok) location.href = "/login"; else say("msg", r.body.error || "Couldn't change it.", true);
});
$("notify")?.addEventListener("change", async () => {
  const r = await post("/auth/notify", {on: $("notify").checked});
  say("nmsg", r.ok ? "Saved." : "Couldn't save.", !r.ok);
});"""
    return layout("Your account", body, script, user=user)


def admin_page(user):
    body = """<h1>Access</h1>
<p class="sub" id="who"></p>
<h2>Waiting for a decision <span id="nPending"></span></h2><div id="pending"></div>
<h2>People with access</h2><div id="people"></div>
<h2>Donor logins</h2>
<p class="sub">A login for an image donation's donor: they see that donation's figures and its PDF report, nothing else.
They choose their own password from a link that works for 7 days. If no mail account is set up on the server, the link
is shown here for you to pass on.</p><div id="donors"></div>
<h2>Rejected and disabled</h2><div id="others"></div>
<h2>Recent decisions</h2><div id="audit"></div>
<p class="msg" id="msg" role="status"></p>"""
    script = f"""const ME = {json.dumps({"id": user["id"], "role": user["role"]})};
const ROLE = {{superadmin: "Super admin", admin: "Admin", member: "Member"}};
const day = (t) => t ? t.slice(0, 10) : "";
function canChange(u) {{
  if (u.role === "superadmin" || u.id === ME.id) return false;
  return u.role !== "admin" || ME.role === "superadmin";
}}
function showLink(r) {{
  if (r.ok && r.body.link) {{
    prompt("No mail account is set up, so nothing was emailed. Pass this link to them (it works for 7 days):", r.body.link);
  }} else if (r.ok && r.body.emailed) {{
    say("msg", "A link to choose their password was emailed to them.");
  }}
}}
async function act(action, id, extra) {{
  const r = await post("/api/admin/users", Object.assign({{action, id}}, extra || {{}}));
  say("msg", r.ok ? "" : (r.body.error || "Couldn't do that."), !r.ok);
  showLink(r);
  load();
}}
document.addEventListener("submit", async (e) => {{
  const f = e.target.closest("form.donor-new");
  if (!f) return;
  e.preventDefault();
  const r = await post("/api/admin/users", {{action: "create-donor", donation: f.dataset.donation,
                                             name: f.elements.name.value, email: f.elements.email.value}});
  say("msg", r.ok ? "" : (r.body.error || "Couldn't make the login."), !r.ok);
  showLink(r);
  if (r.ok) load();
}});
function buttons(u) {{
  if (!canChange(u)) return "";
  const b = (a, label, primary) => `<button class="btn${{primary ? " primary" : ""}}" data-a="${{a}}" data-id="${{u.id}}">${{label}}</button>`;
  let out = "";
  if (u.status === "pending") out += b("approve", "Approve", true) + " " + b("reject", "Reject");
  if (u.role === "donor") {{
    out += u.status === "approved" ? b("donor-link", "Send new link") + " " + b("disable", "Disable") : b("enable", "Give access");
    return `<div class="row" style="margin:0">${{out}}</div>`;
  }}
  if (u.status === "approved") {{
    if (ME.role === "superadmin") out += u.role === "admin" ? b("member", "Remove admin") : b("admin", "Make admin");
    out += " " + b("reset", "Send password link") + " " + b("disable", "Disable");
  }}
  if (u.status === "disabled" || u.status === "rejected") out += b("enable", "Give access");
  return `<div class="row" style="margin:0">${{out}}</div>`;
}}
function table(list, cols) {{
  if (!list.length) return '<p class="sub">None.</p>';
  return `<div style="overflow-x:auto"><table><tr>${{cols.map(c => `<th>${{c[0]}}</th>`).join("")}}<th></th></tr>` +
    list.map(u => `<tr>${{cols.map(c => `<td>${{c[1](u)}}</td>`).join("")}}<td>${{buttons(u)}}</td></tr>`).join("") + "</table></div>";
}}
async function load() {{
  const r = await fetch("/api/admin/users");
  if (!r.ok) return say("msg", "Couldn't load the accounts.", true);
  const d = await r.json();
  const person = (u) => `<b>${{escH(u.name)}}</b><br><span class="sub">${{escH(u.email)}}</span>`;
  const pend = d.users.filter(u => u.status === "pending");
  $("nPending").textContent = pend.length ? `(${{pend.length}})` : "";
  $("pending").innerHTML = table(pend, [["Person", person], ["Why they need access", u => escH(u.reason)], ["Asked", u => day(u.created_at)]]);
  const donorsOf = (id) => d.users.filter(u => u.role === "donor" && u.donation === id);
  $("donors").innerHTML = d.donations.length ? d.donations.map(dn => `<div style="margin:0 0 22px">
    <b>${{escH(dn.donor)}}</b> · ${{escH(dn.title || dn.category)}} <span class="sub">${{escH(dn.id)}}</span>
    ${{table(donorsOf(dn.id), [["Person", person], ["State", u => u.status === "approved" ? "can log in" : escH(u.status)],
                              ["Last login", u => day(u.last_login) || '<span class="sub">never</span>']])}}
    <form class="row donor-new" data-donation="${{escH(dn.id)}}" style="margin-top:6px">
      <input type="text" name="name" placeholder="Their name" maxlength="100" required style="max-width:200px">
      <input type="email" name="email" placeholder="Their email" maxlength="254" required style="max-width:240px">
      <button class="btn" type="submit">Make a login</button></form></div>`).join("")
    : '<p class="sub">No donations are registered yet.</p>';
  const orphans = d.users.filter(u => u.role === "donor" && !d.donations.some(dn => dn.id === u.donation));
  if (orphans.length) $("donors").innerHTML += `<p class="sub">Logins of donations no longer registered:</p>` +
    table(orphans, [["Person", person], ["Donation", u => escH(u.donation)], ["State", u => escH(u.status)]]);
  $("people").innerHTML = table(d.users.filter(u => u.status === "approved" && u.role !== "donor"),
    [["Person", person], ["Role", u => `<span class="tag">${{ROLE[u.role]}}</span>`], ["Since", u => day(u.decided_at || u.created_at)],
     ["Last login", u => day(u.last_login) || '<span class="sub">never</span>']]);
  $("others").innerHTML = table(d.users.filter(u => u.role !== "donor" && (u.status === "rejected" || u.status === "disabled")),
    [["Person", person], ["State", u => u.status], ["When", u => day(u.decided_at)], ["Note", u => escH(u.note)]]);
  $("audit").innerHTML = d.audit.length ? `<div style="overflow-x:auto"><table><tr><th>When (UTC)</th><th>What</th><th>By</th><th>About</th><th>Note</th></tr>` +
    d.audit.map(e => `<tr><td>${{escH(e.at.replace("T", " ").replace("Z", ""))}}</td><td>${{escH(e.action)}}</td><td>${{escH(e.actor_name || "")}}</td>` +
      `<td>${{escH(e.target_name || "")}}</td><td>${{escH(e.detail)}}</td></tr>`).join("") + "</table></div>" : '<p class="sub">None yet.</p>';
}}
document.addEventListener("click", (e) => {{
  const b = e.target.closest("button[data-a]");
  if (!b) return;
  const a = b.dataset.a, id = Number(b.dataset.id);
  if (a === "reject" || a === "disable") {{
    const note = prompt(a === "reject" ? "Reason for rejecting (optional; it's emailed to them):" : "Reason (optional; kept in the log):");
    if (note === null) return;
    return act(a, id, {{note}});
  }}
  if (a === "admin" && !confirm("Make this person an admin? Admins can start crawls, change donations and decide access requests.")) return;
  act(a, id);
}});
load();"""
    return layout("Access", body, script, user=user)


def _commons(title):
    return "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe=":/(),'")


def _n(x):
    return f"{x:,}" if isinstance(x, (int, float)) else "–"


def _size(b):
    if not isinstance(b, (int, float)):
        return "–"
    for unit, div in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if b >= div:
            return f"{b / div:,.1f} {unit}"
    return f"{b:,} bytes"


ASSESS_LABELS = {"qi": "Quality images", "fp": "Featured pictures", "vi": "Valued images", "fm": "Featured media",
                 "potd": "Picture of the day", "motd": "Media of the day"}


def donor_page(user, d, crawl_at=None):
    """A donor's view of their donation: the same figures the dashboard's donation page shows, as one page, and
    its PDF report. Notes and the agreement reference are the project's own and never shown here."""
    if not d:
        body = ("<h1>Your donation</h1><p>This donation is no longer in Reoa's register, or its figures haven't been "
                "built yet. Contact Project Korikath.</p>")
        return layout("Your donation", body, user=user)
    head = esc(d.get("title") or d.get("donor") or "Your donation")
    meta = [f"Donated by <b>{esc(d.get('donor', ''))}</b>"]
    if d.get("agreed"):
        meta.append(f"agreement of {esc(d['agreed'])}")
    meta.append(f'<a href="{esc(_commons(d["category"]))}">{esc(d["category"])}</a> on Wikimedia Commons')
    report = (f'<div class="row"><button class="btn primary" id="pdf" data-id="{esc(d["id"])}">Download the donation\'s '
              f'PDF report</button><span class="sub" id="pdfMsg" aria-live="polite"></span></div>')
    parts = [f"<h1>{head}</h1><p>{' · '.join(meta)}</p>",
             f'<p class="sub">Figures from Reoa\'s crawl of {esc((crawl_at or "")[:16].replace("T", " "))} UTC. '
             f"Reoa counts every file in the donation's category and the categories below it.</p>", report]
    if not d.get("found"):
        parts.append(f"<p><b>{esc(d['category'])} isn't in Project Korikath's category tree as of the latest crawl.</b> "
                     "Its figures appear once it is.</p>")
        return layout("Your donation", "".join(parts), _PDF_JS, user=user)
    S, P, V, U, A = (d.get(k) or {} for k in ("snapshot", "places", "views", "usage", "assessments"))
    media = d.get("media") or {}
    up = d.get("uploaded") or []
    kinds = ", ".join(f"{_n(v)} {k}" for k, v in media.items() if v)
    parts.append(f"""<h2>The collection</h2><dl>
<dt>Files</dt><dd><b>{_n(S.get('total_files'))}</b>{f' ({esc(kinds)})' if kinds else ''}</dd>
<dt>Categories</dt><dd>{_n(S.get('total_categories'))}</dd>
<dt>Size</dt><dd>{_size((P.get('size') or {}).get('total'))}</dd>
<dt>Uploaded</dt><dd>{esc(up[0][:10]) + ' to ' + esc(up[1][:10]) if len(up) == 2 else '–'}</dd>
<dt>On a map</dt><dd>{_n(P.get('geocoded'))} files with a location</dd></dl>""")
    if V:
        months = (V.get("months") or [])[-12:]
        rows = "".join(f"<tr><td>{esc(m[0])}</td><td>{_n(m[1])}</td><td>{_n(m[2])}</td></tr>" for m in reversed(months))
        top = "".join(f'<tr><td><a href="{esc(_commons(t[0]))}">{esc(t[0][5:] if t[0].startswith("File:") else t[0])}</a></td>'
                      f"<td>{_n(t[1])}</td></tr>" for t in (V.get("top_files") or [])[:10])
        parts.append(f"""<h2>How often the files are seen</h2>
<p><b>{_n(V.get('all'))}</b> file requests from {esc(V.get('totals_from') or '')} to {esc(V.get('cutoff_month') or '')}
(<b>{_n(V.get('human'))}</b> not flagged as automated). A request is a file loaded anywhere: in an article, on Commons, on
another site, as a thumbnail; not the same as a person looking. From Wikimedia's media request statistics.</p>
{f'<div style="overflow-x:auto"><table><tr><th>Month</th><th>File requests</th><th>Not automated</th></tr>{rows}</table></div>' if rows else ''}
{f'<h3 class="sub" style="margin-top:18px">Most requested files</h3><div style="overflow-x:auto"><table><tr><th>File</th><th>File requests</th></tr>{top}</table></div>' if top else ''}""")
    allu = U.get("all") or {}
    wikis = "".join(f"<tr><td>{esc(w[0])}</td><td>{_n(w[1])}</td><td>{_n(w[2])}</td></tr>" for w in (allu.get("by_wiki") or [])[:12])
    parts.append(f"""<h2>Where the files are used</h2>
<p><b>{_n(allu.get('files_used'))}</b> files are used <b>{_n(allu.get('usages'))}</b> times on <b>{_n(allu.get('pages'))}</b>
pages of <b>{_n(allu.get('wikis'))}</b> Wikimedia wikis (Wikipedia in many languages, Wikidata and others), as of
{esc((U.get('checked_at') or '')[:10]) or 'the latest check'}.</p>
{f'<div style="overflow-x:auto"><table><tr><th>Wiki</th><th>Uses</th><th>Files</th></tr>{wikis}</table></div>' if wikis else ''}""")
    counts = A.get("counts") or {}
    rec = "".join(f"<dt>{esc(ASSESS_LABELS.get(k, k))}</dt><dd>{_n(v)}</dd>" for k, v in counts.items())
    if rec:
        parts.append(f"<h2>Recognition on Commons</h2><dl>{rec}</dl>")
    crawls = ((d.get("activity") or {}).get("crawls") or [])[:8]
    if crawls:
        rows = "".join(f"<tr><td>{esc(c['taken_at'][:16].replace('T', ' '))}</td><td>{_n(c['counts'].get('files_added'))}</td>"
                       f"<td>{_n(c['counts'].get('files_removed'))}</td></tr>" for c in crawls)
        parts.append(f"""<h2>Recent changes</h2><div style="overflow-x:auto"><table><tr><th>Crawl (UTC)</th><th>Files added</th>
<th>Files removed</th></tr>{rows}</table></div>""")
    parts.append('<p class="sub" style="margin-top:30px">The PDF report has every figure, with its method and sources, '
                 "and can be checked by anyone at <a href=\"/verify\">/verify</a>.</p>")
    return layout("Your donation", "".join(parts), _PDF_JS, user=user)


_PDF_JS = """$("pdf")?.addEventListener("click", async () => {
  const b = $("pdf"); b.disabled = true; say("pdfMsg", "Making the report (up to a minute)…");
  try {
    const r = await fetch("/api/report.pdf?donation=" + encodeURIComponent(b.dataset.id));
    if (!r.ok) { let e = {}; try { e = await r.json(); } catch (x) {} throw new Error(e.error || ("server answered " + r.status)); }
    const name = (/filename\\*=UTF-8''([^;]+)/.exec(r.headers.get("Content-Disposition") || "") || [])[1];
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = name ? decodeURIComponent(name) : "Reoa_donation_report.pdf";
    a.click();
    say("pdfMsg", "");
  } catch (e) { say("pdfMsg", "Couldn't make the report: " + e.message, true); }
  b.disabled = false;
});"""


def verify_page():
    body = """<h1>Verify a Reoa report</h1>
<p>Check whether a PDF report was issued by Reoa, the statistics tool of Project Korikath, and whether it is still
current. Every issued report's fingerprint (SHA-256) is recorded in Reoa's register when it is made.</p>
<h2>Check the PDF file <span class="sub" style="text-transform:none;letter-spacing:0">(the surest check)</span></h2>
<p class="sub">The file is only fingerprinted, then thrown away; it isn't kept.</p>
<div class="row"><input type="file" id="file" accept="application/pdf,.pdf"><button class="btn primary" id="goFile">Check the file</button></div>
<h2>Or look up a report ID</h2>
<p class="sub">The ID is on the report's cover, e.g. KRK-P-20261105-1413Z-9a5386f2. This tells you whether that report
was issued and its status, but not whether your copy is unchanged: check the file for that.</p>
<div class="row"><input type="text" id="rid" maxlength="60" placeholder="KRK-…" style="max-width:340px"><button class="btn primary" id="goId">Look it up</button></div>
<div id="out" aria-live="polite"></div>"""
    script = """function show(r) {
  if (!r.ok) { $("out").innerHTML = `<div class="result bad"><b class="big">Couldn't check</b>${escH(r.body.error || "Try again later.")}</div>`; return; }
  const d = r.body;
  if (!d.issued) { $("out").innerHTML = `<div class="result bad"><b class="big">Not issued by Reoa</b>${escH(d.message)}</div>`; return; }
  const rows = [["Report ID", d.report_id], ["Kind", d.type + " report"], ["Subject", d.subject], ["Status", d.status],
                ["Issued", d.generated_at.replace("T", " ").replace("Z", " UTC")], ["Issuer", d.issuer], ["SHA-256", d.sha256]]
               .filter(x => x[1]);
  const sup = d.superseded ? `<p><b>Superseded</b> by ${escH(d.superseded.by)} on ${escH(d.superseded.at.slice(0, 10))}: ${escH(d.superseded.reason)}</p>` : "";
  const head = d.superseded ? "Issued by Reoa, since superseded" : d.status === "FINAL" ? "Issued by Reoa: FINAL" : "Issued by Reoa: PROVISIONAL";
  $("out").innerHTML = `<div class="result${d.superseded ? " bad" : ""}"><b class="big">${escH(head)}</b>${escH(d.message)}` +
    `<dl>${rows.map(x => `<dt>${escH(x[0])}</dt><dd>${escH(x[1])}</dd>`).join("")}</dl>${sup}</div>`;
}
$("goId").addEventListener("click", async () => {
  if (!$("rid").value.trim()) return;
  $("out").innerHTML = '<p class="sub">Checking…</p>';
  show(await post("/verify/id", {report_id: $("rid").value.trim()}));
});
$("goFile").addEventListener("click", async () => {
  const f = $("file").files[0];
  if (!f) return;
  if (f.size > 20 * 1024 * 1024) { show({ok: false, body: {error: "That file is larger than 20 MB; Reoa's reports are much smaller."}}); return; }
  $("out").innerHTML = '<p class="sub">Checking…</p>';
  show(await post("/verify/pdf", await f.arrayBuffer(), true));
});"""
    return layout("Verify a report", body, script, narrow=False)
