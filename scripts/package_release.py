"""Build three local ZIPs from the committed checkout. Nothing is published.

Run after committing the release with
    python3 scripts/package_release.py --out build/release
Use a new output folder. Review the staged source and fictional demo before committing.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mimh import __version__  # noqa: E402
from scripts.build_demo import publishable_preview  # noqa: E402

PROJECT = "music-industry-management-harness"
VAULT = "Florra-Manager-Vault"
PRIVATE = {".env", ".mimh", ".git", ".venv", ".vault-id", "act.json", "acts", "demo-acts",
           ".local", "post-reports.json", "fan-pages", "Releases", "Website Preview", "Claude Handoff",
           "private-roster", "royalty-reviews", "handoffs", ".DS_Store", "__pycache__",
           # the desks' private folders, wherever the roster lives: fan list, tour files, rights packs, money
           "fans", "tour", "rights", "_money", "remittance", "invoices"}


def _entry(path, timestamp, *, directory=False, executable=False):
    # Some versions of Apple unzip treat Git's DOS-tagged entries as legacy text,
    # even with the UTF-8 flag. Use Unix metadata for *every* file and folder.
    name = path.rstrip("/") + ("/" if directory else "")
    z = ZipInfo(name, date_time=timestamp)
    z.create_system = 3
    z.external_attr = ((0o40755 if directory else 0o100755 if executable else 0o100644) << 16)
    if directory:
        z.external_attr |= 0x10
    else:
        z.compress_type = ZIP_DEFLATED
    return z


def repackage(source, dest, name, *, subtree=""):
    """Prefix the contents, preserving Unicode and executable bits on extraction."""
    packed = io.BytesIO()
    with ZipFile(source) as raw, ZipFile(packed, "w") as target:
        entries = [z for z in raw.infolist() if z.filename.startswith(subtree) and z.filename != subtree]
        if not entries:
            raise ValueError(f"Empty archive section {subtree}")
        target.writestr(_entry(name, entries[0].date_time, directory=True), b"")
        for z in entries:
            path = PurePosixPath(z.filename.removeprefix(subtree))
            if (path.is_absolute() or ".." in path.parts or "\\" in str(path)
                    or PRIVATE.intersection(path.parts) or path.suffix in {
                        ".sqlite3", ".db", ".sqlite", ".log", ".jsonl", ".env", ".ics", ".pyc", ".eml", ".bundle", ".whl", ".zip"}
                    or (z.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError(f"Review unexpected release path {path}")
            entry = _entry(f"{name}/{path}", z.date_time, directory=z.is_dir(),
                           executable=bool((z.external_attr >> 16) & 0o111))
            target.writestr(entry, raw.read(z))
    with Path(dest).open("xb") as fp:
        fp.write(packed.getvalue())


def package(out, *, tree="HEAD"):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    out = Path(out).absolute()
    if Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve() != ROOT:
        raise ValueError("Build only from the harness repository root")
    if out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise ValueError("Choose a new, empty release folder")
    raw = git("archive", "--format=zip", tree)
    with ZipFile(io.BytesIO(raw)) as check:
        if f'version = "{__version__}"' not in check.read("pyproject.toml").decode():
            raise ValueError("Commit the version and package changes together")
    out.mkdir(parents=True, exist_ok=True)
    repackage(io.BytesIO(raw), out / f"{PROJECT}-{__version__}.zip", PROJECT)
    repackage(io.BytesIO(raw), out / f"{VAULT}.zip", VAULT, subtree="docs/demo/Vault/")
    with tempfile.TemporaryDirectory() as temp:
        starter = Path(temp) / f"{VAULT}-Starter"
        publishable_preview(starter, starter=True)
        with ZipFile(out / (starter.name + ".zip"), "x", compression=ZIP_DEFLATED) as z:
            for p in [starter, *sorted(starter.rglob("*"))]:
                z.write(p, p.relative_to(starter.parent).as_posix())
    checksums = []
    for path in sorted(out.glob("*.zip")):
        with ZipFile(path) as z:
            if z.testzip() is not None:
                raise ValueError(f"Unreadable ZIP entry in {path.name}")
        checksums.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name)
    (out / "SHA256SUMS.txt").write_text("\n".join(checksums) + "\n", encoding="utf-8")
    print("\n".join(checksums))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    package(parser.parse_args().out)
