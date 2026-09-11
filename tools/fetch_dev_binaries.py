r"""Fetch and verify pinned development binaries (BL-120 AP-4).

Reads tools/bin/manifest.toml, downloads each Windows x64 asset into tools/bin/, verifies its
SHA-256 against the manifest, extracts the executable from an archive where needed, and deletes
the archive. A binary already present with the recorded exe_sha256 is skipped, so a re-run is
cheap and needs no network.

    .venv\Scripts\python.exe tools\fetch_dev_binaries.py            fetch + verify
    .venv\Scripts\python.exe tools\fetch_dev_binaries.py --check    verify only, no network

EXIT 0 = every binary present and verified. EXIT 1 = --check found one missing. EXIT 2 = a
SHA-256 mismatch. A mismatch is never repaired automatically: the file is left where it is and
the run stops, because a wrong digest means the asset is not the one that was audited.

The binaries are gitignored; only this script and manifest.toml are tracked. Runtime binaries
belong under Gepetto/EC/Tools/, never here (PL ruling 2026-09-10).
"""
import hashlib
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

BIN = Path(__file__).resolve().parent / "bin"

def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()

def _verify(entry):
    """(ok, message) for the executable currently on disk."""
    exe = BIN / entry["exe"]
    if not exe.is_file():
        return False, "MISSING"
    got = _sha256(exe)
    if got != entry["exe_sha256"]:
        return False, "MISMATCH exe sha256=%s..." % got[:16]
    return True, "OK"

def _fetch(entry):
    """Download, verify the archive digest, extract. Returns an error string or None."""
    url = entry["url"]
    tmp = BIN / url.rsplit("/", 1)[-1]
    request = urllib.request.Request(url, headers={"User-Agent": "gepetto-dev-binaries"})
    with urllib.request.urlopen(request, timeout=300) as response:
        tmp.write_bytes(response.read())
    got = _sha256(tmp)
    if got != entry["sha256"]:
        return "DOWNLOAD MISMATCH %s expected=%s... got=%s..." % (tmp.name, entry["sha256"][:16], got[:16])
    member = entry.get("archive_member")
    if member:
        with zipfile.ZipFile(tmp) as archive:
            (BIN / entry["exe"]).write_bytes(archive.read(member))
        tmp.unlink()
    elif tmp.name != entry["exe"]:
        tmp.replace(BIN / entry["exe"])
    return None

def main():
    check_only = "--check" in sys.argv
    entries = tomllib.loads((BIN / "manifest.toml").read_text(encoding="utf-8"))["binary"]
    rc = 0
    for entry in entries:
        ok, message = _verify(entry)
        if ok:
            print("  %-12s %-8s OK (verified)" % (entry["name"], entry["version"]))
            continue
        if check_only:
            print("  %-12s %-8s %s" % (entry["name"], entry["version"], message))
            rc = max(rc, 2 if message.startswith("MISMATCH") else 1)
            continue
        error = _fetch(entry)
        if error:
            print("  %-12s %s" % (entry["name"], error))
            return 2
        ok, message = _verify(entry)
        print("  %-12s %-8s %s" % (entry["name"], entry["version"], "OK (fetched)" if ok else message))
        if not ok:
            return 2
    return rc

if __name__ == "__main__":
    sys.exit(main())
