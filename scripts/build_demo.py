"""Generate a public preview only from a brand-new fictional roster.

Usage from the project root
    python3 scripts/build_demo.py --out build/demo
    python3 scripts/build_demo.py --starter --out build/Vault
Both commands require an empty output path. A live acts directory is never copied.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from examples.workflows import build_workflows  # noqa: E402
from mimh import vault  # noqa: E402


def publishable_preview(target,*,starter=False):
    target=Path(target).absolute()
    if target.is_symlink() or (target.exists() and (not target.is_dir() or any(target.iterdir()))):
        raise ValueError("Choose a new, empty output directory")
    with tempfile.TemporaryDirectory(prefix="florra-sample-") as scratch:
        base=Path(scratch)
        fixture=base/"synthetic"
        result=base/"preview"
        result.mkdir()
        # No user-configured roots, credentials or real notetaker folder during generation.
        with patch.dict(os.environ,{"MIMH_ACTS":str(fixture)},clear=True):
            if starter:
                vault.sync([],result,starter=True)
                root=result
            else:
                actors=build_workflows(fixture)
                if {a.slug for a in actors}!={"harbor-lights","june-park","atlas-choir"}:
                    raise ValueError("Unexpected sample roster")
                paths=[Path("roster.html"),Path("harbor-lights/portal.html")]
                for a in actors:
                    paths.extend([Path(a.slug)/"work/dashboard.html",Path(a.slug)/"artist-update.html"])
                for rel in paths:
                    (result/rel).parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(fixture/rel,result/rel)
                root=result/"Vault"
                shutil.copytree(fixture/"Vault",root)
        report=vault.check(root)
        if report["issues"]:
            raise ValueError(report["issues"])
        for p in result.rglob("*"):
            if p.is_symlink() or (p.is_file() and not (
                p.suffix in {".html",".base",".md"} or p.name in {"LICENSE",".gitignore"} or
                (p.suffix==".json" and p.parent.name==".obsidian"))):
                raise ValueError(f"Unexpected sample file {p.name}")
            if p.is_file() and str(base) in p.read_text(encoding="utf-8"):
                raise ValueError(f"Local path found in {p.name}")
        shutil.copytree(result,target,dirs_exist_ok=True)
    return vault.check(target if starter else target/"Vault")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--starter",action="store_true",help="blank vault only")
    args=parser.parse_args()
    data=publishable_preview(args.out,starter=args.starter)
    print(f"{data['notes']} notes · {data['bases']} Bases · {args.out}")
