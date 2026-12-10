"""Move Reoa's data to another machine (the server, HOSTING_PLAN.md section 4), so it keeps every saved crawl,
the archive, the run records, the issued-report register and everything else it has learnt.

The code comes from git; this carries everything git doesn't: the data files and their metadata, snapshots/
(every saved crawl), archive/ (every recorded state, with its hash chain), runs/, reports/, published/
(the register of issued reports and their manifests), the gap finder's results, the donations register,
logs and config.json.

    python bundle.py create OUT.tar [--source FOLDER]
        Pack the data of FOLDER (default: this folder) into OUT.tar. Holds the crawl and views locks while
        packing, so no job changes a file half-way; a scheduled job that starts meanwhile skips its run.
        Checks the archive's hash chain first, and writes a manifest with every file's SHA-256.

    python bundle.py check BUNDLE.tar
        Check every file in the bundle against its manifest.

    python bundle.py restore BUNDLE.tar [--target FOLDER]
        Unpack into FOLDER (default: this folder). Every file is checked against the manifest before anything
        is put in place, and nothing that already exists is overwritten. Then run `python archive.py verify`.

Never packed: accounts.sqlite and secrets.json (the server's own accounts and mail password), lock and
temporary files, __pycache__.
"""

import argparse
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

BASE = Path(__file__).resolve().parent
MANIFEST = "REOA_BUNDLE_MANIFEST.json"
NEVER = {"accounts.sqlite", "accounts.sqlite-wal", "accounts.sqlite-shm", "secrets.json", "status.js",
         "views_status.js"}
NEVER_DIRS = {"__pycache__", ".git", "pdftest", "png"}
NEVER_SUFFIXES = (".lock", ".tmp", ".pyc")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def data_files(source):
    """Relative POSIX paths of every file git doesn't track (the data), minus what is never packed."""
    out = subprocess.run(["git", "-C", str(source), "ls-files", "--others", "--ignored", "--exclude-standard", "-z"],
                         capture_output=True, check=True).stdout.decode("utf-8")
    files = []
    for rel in filter(None, out.split("\0")):
        p = PurePosixPath(rel)
        if p.name in NEVER or p.name.endswith(NEVER_SUFFIXES) or NEVER_DIRS & set(p.parts[:-1]):
            continue
        if (source / rel).is_file():
            files.append(rel)
    return sorted(files)


def _lock(source, name):
    sys.path.insert(0, str(BASE))
    import tracker
    lock = tracker.try_lock(source / name)
    if lock is None:
        raise SystemExit(f"A job is running in {source} ({name} is held). Wait for it to finish, then try again.")
    return lock


def create(out, source):
    source = Path(source).resolve()
    out = Path(out).resolve()
    if out.exists():
        raise SystemExit(f"{out} already exists.")
    locks = [_lock(source, "crawl.lock"), _lock(source, "views.lock")]
    try:
        check = subprocess.run([sys.executable, str(source / "archive.py"), "verify"], cwd=source,
                               capture_output=True, text=True)
        if check.returncode != 0:
            raise SystemExit("The archive fails its own check, so it isn't packed:\n" + check.stdout + check.stderr)
        files = data_files(source)
        entries, total = [], 0
        for rel in files:
            size = (source / rel).stat().st_size
            entries.append({"path": rel, "size": size, "sha256": sha256_file(source / rel)})
            total += size
        commit = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        manifest = {"created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "source": str(source),
                    "code_commit": commit, "files": len(entries), "bytes": total, "entries": entries}
        data = json.dumps(manifest, indent=1).encode("utf-8")
        with tarfile.open(out, "w") as tar:
            info = tarfile.TarInfo(MANIFEST)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
            for e in entries:
                tar.add(source / e["path"], arcname=e["path"], recursive=False)
    finally:
        for lock in locks:
            lock.close()
    # The files were hashed and packed under the same locks; check the bundle as written.
    problems = check_bundle(out)
    if problems:
        raise SystemExit("The bundle doesn't match its manifest:\n  " + "\n  ".join(problems[:20]))
    print(f"Packed {len(entries):,} files ({total / 1e6:,.1f} MB) into {out}")
    print(f"Code commit at the source: {commit or 'unknown'}. Check out the same commit on the server.")


def _manifest(tar):
    try:
        return json.load(tar.extractfile(MANIFEST))
    except KeyError:
        raise SystemExit("This isn't a Reoa bundle (it has no manifest).")


def _safe(rel):
    p = PurePosixPath(rel)
    return not p.is_absolute() and ".." not in p.parts and rel == p.as_posix()


def check_bundle(path):
    problems = []
    with tarfile.open(path, "r") as tar:
        m = _manifest(tar)
        listed = {e["path"]: e for e in m["entries"]}
        members = {t.name: t for t in tar.getmembers() if t.name != MANIFEST}
        for name, t in members.items():
            if name not in listed:
                problems.append(f"{name}: in the bundle but not in its manifest")
            elif not t.isfile():
                problems.append(f"{name}: not a regular file")
        for rel, e in listed.items():
            if not _safe(rel):
                problems.append(f"{rel}: unsafe path")
                continue
            t = members.get(rel)
            if t is None:
                problems.append(f"{rel}: missing from the bundle")
                continue
            h = hashlib.sha256()
            f = tar.extractfile(t)
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
            if h.hexdigest() != e["sha256"] or t.size != e["size"]:
                problems.append(f"{rel}: content differs from the manifest")
    return problems


def restore(path, target):
    target = Path(target).resolve()
    problems = check_bundle(path)
    if problems:
        raise SystemExit("The bundle fails its check; nothing was restored:\n  " + "\n  ".join(problems[:20]))
    with tarfile.open(path, "r") as tar:
        m = _manifest(tar)
        clash = [e["path"] for e in m["entries"] if (target / e["path"]).exists()]
        if clash:
            raise SystemExit(f"{len(clash)} file(s) already exist in {target}, e.g. {clash[0]}. Nothing was restored; "
                             "restore into a fresh checkout.")
        with tempfile.TemporaryDirectory(dir=target, prefix=".restore-") as tmp:
            for e in m["entries"]:
                dest = Path(tmp) / e["path"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(e["path"]) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
                if sha256_file(dest) != e["sha256"]:
                    raise SystemExit(f"{e['path']} changed while unpacking; nothing was restored.")
            for e in m["entries"]:
                dest = target / e["path"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / e["path"]).replace(dest)
    print(f"Restored {m['files']:,} files ({m['bytes'] / 1e6:,.1f} MB) into {target}, packed {m['created_at']} "
          f"from code commit {m['code_commit'] or 'unknown'}.")
    print("Next: python archive.py verify")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Move Reoa's data to another machine.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("out")
    c.add_argument("--source", default=str(BASE))
    k = sub.add_parser("check")
    k.add_argument("bundle")
    r = sub.add_parser("restore")
    r.add_argument("bundle")
    r.add_argument("--target", default=str(BASE))
    a = ap.parse_args(argv)
    if a.cmd == "create":
        create(a.out, a.source)
    elif a.cmd == "check":
        problems = check_bundle(a.bundle)
        print("\n".join(problems) if problems else "The bundle matches its manifest.")
        sys.exit(1 if problems else 0)
    else:
        restore(a.bundle, a.target)


if __name__ == "__main__":
    main()
