# Putting Reoa on Oracle Cloud: step by step

This guide takes Reoa from the PC to an Oracle Always Free server at your own subdomain (here `reoa.example.org`;
use yours). It follows HOSTING_PLAN.md. Times are UTC.

**Who does what**

- **🧑 You:** accounts, passwords, payments, DNS, anything in a web console.
- **🤖 Claude:** code changes, commits and the commands to type. Claude never sees your passwords.

**What is still missing:** the off-server backup copy (step 13) isn't built yet. Everything else Reoa needs is built
and tested on the `hosting` branch.

---

## Before you start

1. **🧑 Pick the subdomain**, e.g. `reoa.yourdomain.org`, and make sure you can edit your domain's DNS records.
2. **🧑 Set up Reoa's email** (see "Email for Reoa" at the end). You need:
   - the address Reoa sends from
   - the Gmail account it sends through
   - that account's **app password**
3. **🤖 Commit and push the `hosting` branch**, so the server can download the code. Reoa's FINAL reports require
   committed code. If the GitHub repository is private, the server needs read access (step 6 covers it).

## 1. Oracle account

1. **🧑 Sign up** at oracle.com/cloud/free.
   - **Home region:** pick one near Bangladesh with Ampere capacity, e.g. Singapore, Mumbai or Hyderabad. It can't be
     changed later.
   - **Card:** a card is needed for identity checks; Always Free use isn't charged.
2. **🧑 Upgrade to Pay As You Go:** Billing → Upgrade. This stops Oracle reclaiming the server as idle
   (HOSTING_PLAN.md section 3). Always Free resources stay free.
3. **🧑 Add a budget with an alert at $1:** Billing → Budgets. It's a safety net: if anything ever costs money, you hear
   about it at once.

## 2. The server

1. **🧑 Start creating it:** Compute → Instances → Create instance.
2. **🧑 Choose these settings:**

   | Setting | Value |
   |---|---|
   | Image | Canonical Ubuntu 24.04 (not the "Minimal" one) |
   | Shape | Ampere → VM.Standard.A1.Flex, 4 OCPUs and 24 GB memory (or 2 and 12, to keep half for other sites) |
   | Boot volume | 100 GB (up to 200 GB is free in total) |
   | SSH keys | upload your public key, or let Oracle make a pair and **save the private key** |
   | Public IPv4 address | yes |

   If Oracle says **"Out of capacity"**, try again later or in another availability domain. This is common.
3. **🧑 Reserve the public IP:**
   1. Open the instance → Attached VNICs → IPv4 addresses.
   2. Edit the address and choose a **reserved public IP**.

   The address then never changes, which DNS needs.

## 3. Open the web ports

The ports have to be opened in two places: Oracle's network, and the server's own firewall.

1. **🧑 In Oracle's network:** Instance → Subnet → Default security list → Add ingress rules. Add two rules, both with
   source `0.0.0.0/0` and protocol TCP: one for destination port **80**, one for **443**.
2. **🤖/🧑 On the server's firewall.** Log in from your PC first:

   ```
   ssh ubuntu@YOUR.IP.ADDRESS
   ```

   Then run:

   ```
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
   sudo netfilter-persistent save
   ```

## 4. Point the subdomain at the server

**🧑 Add the DNS record:** at your DNS provider, add an **A record** for `reoa` pointing to the reserved IP. It
usually takes effect within minutes. Check it from your PC with `nslookup reoa.yourdomain.org`.

## 5. Prepare the server

Run these on the server. They install:

- **Git**, to get Reoa's code
- **Python**, which Reoa runs on
- **Chromium**, which makes the PDFs
- **Noto fonts**, so Bengali prints correctly
- **Caddy**, the HTTPS front end

```
sudo timedatectl set-timezone UTC
sudo apt update && sudo apt -y upgrade
sudo apt -y install git python3 fonts-noto-core fonts-noto-ui-core chromium-browser
sudo apt -y install debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt -y install caddy
sudo adduser --disabled-password --gecos "" reoa
```

Reoa runs as the `reoa` account, never as root.

## 6. Get the code

1. **🧑 If the GitHub repository is private,** give the server read-only access:
   1. Run `sudo -u reoa ssh-keygen -t ed25519`.
   2. Add `/home/reoa/.ssh/id_ed25519.pub` to the repository as a **Deploy key** (read-only), under GitHub → Settings →
      Deploy keys.
   3. Use the `git@github.com:` address below instead of `https://`.
2. **Clone the code:**

   ```
   sudo -u reoa git clone -b hosting https://github.com/Mrb-Rafi/korikath-tracker /home/reoa/reoa
   ```

Reoa lives in `/home/reoa/reoa`. Keep it in the home folder: Ubuntu's Chromium (a snap) can't read files elsewhere.

## 7. Move the data (the saved crawls, archive and registers)

The PC and the server must not both crawl, or the two archives split. So the PC stops first.

1. **🧑 On the PC, let the last scheduled job finish,** then turn off Reoa's scheduled tasks. In PowerShell:

   ```
   Get-ScheduledTask -TaskName 'Reoa*' | Disable-ScheduledTask
   ```

2. **🤖 Pack the data on the PC** (from the hosting copy, which reads your PC data without changing it):

   ```
   python bundle.py create E:\reoa_data.tar --source E:\korikath_stats_tool\korikath_tracker
   ```

   It checks the archive, packs everything with a fingerprint per file, and refuses if a job is running.
3. **🧑 Copy the bundle to the server:**

   ```
   scp E:\reoa_data.tar ubuntu@YOUR.IP.ADDRESS:/tmp/
   ```

4. **Unpack it on the server and check it:**

   ```
   sudo mv /tmp/reoa_data.tar /home/reoa/ && sudo chown reoa: /home/reoa/reoa_data.tar
   cd /home/reoa/reoa
   sudo -u reoa python3 bundle.py restore /home/reoa/reoa_data.tar
   sudo -u reoa python3 archive.py verify
   ```

   `archive.py verify` must say **Archive OK**. Keep the `.tar` on your PC as a copy of the state you moved.

## 8. Settings

1. **Turn on hosted mode** by adding a `hosting` section to `/home/reoa/reoa/config.json` (it came with the data):

   ```json
   "hosting": {"enabled": true, "bind": "127.0.0.1", "port": 8777,
               "public_url": "https://reoa.yourdomain.org", "behind_proxy": true}
   ```

2. **🧑 Create `/home/reoa/reoa/secrets.json`** with the mail account. Type the app password on the server yourself:

   ```json
   {"smtp": {"host": "smtp.gmail.com", "port": 587, "security": "starttls",
             "user": "the.gmail.account@gmail.com", "password": "the 16-letter app password",
             "from": "Reoa <reoa@yourdomain.org>"}}
   ```

3. **Make the mail settings readable only by Reoa:**

   ```
   sudo chown reoa: /home/reoa/reoa/secrets.json && sudo chmod 600 /home/reoa/reoa/secrets.json
   ```

## 9. Your super admin account

**🧑 Create it on the server.** It asks for your password twice:

```
cd /home/reoa/reoa
sudo -u reoa python3 accounts.py --create-superadmin "Your Name" you@example.org
```

## 10. Start Reoa and its schedule

```
cd /home/reoa/reoa
sudo python3 install.py --linux --user reoa
```

This starts the website (always on, restarted if it stops) and the timers:

- full crawl Monday and Thursday 00:30
- quick check with usage the other days 00:30
- quick check daily 16:30
- view counts 02:00 to 00:15
- PetScan on the 1st

It lists the timers at the end. Check them any time with `systemctl list-timers 'reoa-*'`.

## 11. HTTPS with Caddy

1. **Point Caddy at Reoa:** replace `/etc/caddy/Caddyfile` with:

   ```
   reoa.yourdomain.org {
       encode gzip
       reverse_proxy 127.0.0.1:8777
   }
   ```

2. **Reload Caddy:**

   ```
   sudo systemctl reload caddy
   ```

Caddy gets the certificate by itself within a minute (it needs step 4 done and ports 80 and 443 open).

## 12. Check that everything works

1. **Website:** open `https://reoa.yourdomain.org`. You should get the login page. Log in as super admin and you
   should see the dashboard with the account bar on top.
2. **Mail:**

   ```
   sudo -u reoa python3 -c "import mailer; mailer.send('you@example.org', 'Reoa test', 'Mail works.', wait=True)"
   ```

   It should arrive, and `logs/mail.log` should say `sent`.
3. **PDF:** download the project PDF report. If it fails, run `journalctl -u reoa-web -n 50` on the server and tell
   Claude what it says. Chromium on Ubuntu (a snap) may need a small setting change.
4. **Verify page:** open `https://reoa.yourdomain.org/verify` in a private window and check that PDF there.
5. **Sign-up:** ask for access from a private window with another email. You should get the email about the request.
   Approve it on **Access**.
6. **Donor login:** on **Access → Donor logins**, make one for a test address and follow the emailed link.
7. **Checks:** run `sudo -u reoa python3 validate.py`. A report made now should be FINAL once the code is committed and
   the data is current.
8. **First crawl:** the next morning, check `logs/scheduled.log`, or the Activity page.

## 13. Backups

1. **🧑 Back up the whole disk** with Oracle's backup policy: Block Storage → Boot volumes → your volume → assign
   the **Bronze** backup policy. Always Free includes 5 volume backups.
2. **🤖 Off-server copy:** a weekly copy to Oracle Object Storage. Not built yet; ask for it when ready.

## 14. After the first week

- **🧑 Look at the CPU graph:** Instance → Metrics. With Pay As You Go it doesn't matter for reclaiming, but it shows
  how much room is left for other sites.
- **🧑 Retire the PC as a crawler:** its scheduled tasks stay disabled. The PC can still open the website like
  everyone else.
- **Updating Reoa later:** **🤖** pushes the change, then on the server run:

  ```
  cd /home/reoa/reoa && sudo -u reoa git pull && sudo systemctl restart reoa-web
  ```

---

## Email for Reoa: Gmail "Send mail as" with forwarding

This works. Reoa sends through Gmail's SMTP server, logged in with a Gmail account and an app password, with your
domain's address as the sender.

1. **Use a Gmail account made only for Reoa**, not your personal one. An app password opens the whole mailbox
   (mail can be read with it, not only sent), and it will sit on the server. With a separate account, a leak exposes
   nothing else.
2. **Forward Reoa's address to that Gmail:** in your domain's settings (your registrar's email forwarding, or
   Cloudflare Email Routing), forward `reoa@yourdomain.org` to it. Gmail needs this once to verify the address, and
   replies from people then reach you.
3. **Add the address in Gmail:** Settings → Accounts → **Send mail as** → Add another email address. Enter
   `reoa@yourdomain.org`, tick **Treat as an alias**, and confirm with the code that arrives through the forwarding.
   Without this, Gmail replaces Reoa's From address with the Gmail address.
4. **Make the app password:** turn on 2-Step Verification for the account, then go to myaccount.google.com →
   Security → **App passwords** → make one named "Reoa". You'll get 16 letters; they go into `secrets.json` in step 8.
5. **Help delivery:** in your domain's DNS, the SPF record (a TXT record starting `v=spf1`) should include Google,
   e.g. `v=spf1 include:_spf.google.com ~all`. Keep any `include:` your forwarding service asks for.
   - **DMARC:** if the domain has a DMARC record, keep it at `p=none` for now. Mail sent through free Gmail under
     your own domain isn't signed (DKIM) for that domain, so a strict DMARC policy could send it to spam or block it.
6. **Limits:** Gmail allows about 500 emails a day, far more than Reoa sends. Oracle blocks outgoing port 25, but
   Reoa uses 587, which works.
