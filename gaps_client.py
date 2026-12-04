"""A polite client for Wikimedia APIs, with an on-disk cache so repeated requests for the same area cost nothing.

One request at a time, an identified user agent (Reoa's, from config.json), and back-off on 429 and 5xx answers, as
Wikimedia's API etiquette asks for read-only clients. Part of Reoa's gap finder; see gaps_finder.py.
"""
import gzip
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
FALLBACK_USER_AGENT = "Reoa/1.0 (https://commons.wikimedia.org/wiki/Commons:Project_Korikath)"


def reoa_user_agent():
    """The user agent Reoa uses everywhere (config.json), so Wikimedia sees one identified tool."""
    try:
        return json.loads((BASE / "config.json").read_text(encoding="utf-8")).get("user_agent") or FALLBACK_USER_AGENT
    except (OSError, ValueError):
        return FALLBACK_USER_AGENT


USER_AGENT = None  # resolved when a Client is made


class Client:
    def __init__(self, cache_dir, user_agent=None, ttl_days=7, min_interval=0.2, refresh=False):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent or reoa_user_agent()
        self.ttl = ttl_days * 86400
        self.min_interval = min_interval
        self.refresh = refresh
        self.last = 0.0
        self.requests = 0
        self.cache_hits = 0

    def _cache_path(self, key):
        return self.cache_dir / (hashlib.sha1(key.encode()).hexdigest() + ".json.gz")

    def fetch_json(self, url, params, post=False):
        """GET (or POST) url with params and return the parsed JSON, from the cache when it is fresh."""
        params = dict(sorted(params.items()))
        key = url + "?" + urllib.parse.urlencode(params)
        path = self._cache_path(key)
        if not self.refresh and path.exists() and time.time() - path.stat().st_mtime < self.ttl:
            self.cache_hits += 1
            with gzip.open(path, "rt", encoding="utf-8") as f:
                return json.load(f)
        data = self._request(url, params, post)
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(data, f)
        return data

    def _request(self, url, params, post):
        body = urllib.parse.urlencode(params).encode()
        for attempt in range(8):
            wait = self.last + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            req = urllib.request.Request(url if post else url + "?" + body.decode(), data=body if post else None,
                                         headers={"User-Agent": self.user_agent, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.load(resp)
                self.requests += 1
            except urllib.error.HTTPError as e:
                text = e.read()[:2000].decode("utf-8", "replace")
                if "MalformedQuery" in text or "QueryEvaluation" in text or "Exception" in text and e.code == 400:
                    raise RuntimeError(f"{url}: the query was rejected: {text[-600:]}") from None
                if e.code == 500 and "SPARQL-QUERY" in text and "TimeoutException" not in text:
                    raise RuntimeError(f"{url}: the query failed: {text[-600:]}") from None
                if e.code in (429, 500, 502, 503, 504):
                    retry = e.headers.get("Retry-After")
                    time.sleep(int(retry) if retry and retry.isdigit() else 10 * (attempt + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                print(f"  network error ({e}); retrying", file=sys.stderr)
                time.sleep(10 * (attempt + 1))
                continue
            err = data.get("error") if isinstance(data, dict) else None
            if err and err.get("code") == "maxlag":
                time.sleep(5 * (attempt + 1))
                continue
            if err:
                raise RuntimeError(f"{url}: {err.get('code')}: {err.get('info')}")
            return data
        raise RuntimeError(f"{url} kept failing; try again later")

    # Shortcuts -----------------------------------------------------------------------------------------------

    def action(self, host, **params):
        """MediaWiki action API (POST, so long title lists fit).

        No maxlag: it is meant for edits and bulk bots, and on Wikidata it also trips whenever the query service lags,
        which would stall a read-only tool for minutes. Requests stay one at a time with a pause between them."""
        params.update(format="json", formatversion="2")
        return self.fetch_json(f"https://{host}/w/api.php", params, post=True)

    def query_all(self, host, **params):
        """Action API query with every continuation followed; returns the merged list of pages (by title)."""
        pages, cont = {}, {}
        while True:
            d = self.action(host, action="query", **params, **cont)
            q = d.get("query", {})
            for p in q.get("pages", []):
                merged = pages.setdefault(p.get("title"), {})
                for k, val in p.items():
                    if isinstance(val, list):
                        merged.setdefault(k, []).extend(val)
                    elif isinstance(val, dict):
                        merged.setdefault(k, {}).update(val)
                    else:
                        merged[k] = val
            # "#map" holds every title change (spelling and redirects); "#redirects" only the real redirects
            for k in ("normalized", "redirects"):
                for m in q.get(k, []) or []:
                    pages.setdefault("#map", {})[m["from"]] = m["to"]
                    if k == "redirects":
                        pages.setdefault("#redirects", {})[m["from"]] = m["to"]
            if "continue" not in d:
                return pages
            cont = d["continue"]

    def sparql(self, query):
        """Wikidata Query Service."""
        return self.fetch_json("https://query.wikidata.org/sparql", {"query": query, "format": "json"}, post=True)
