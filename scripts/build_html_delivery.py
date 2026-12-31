#!/usr/bin/env python3
"""Create the single-file V4.0 editing-guide HTML from one plan."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def run(name: str, *args: str) -> None:
    result = subprocess.run([sys.executable, str(Path(__file__).with_name(name)), *args])
    if result.returncode: raise SystemExit(result.returncode)

def main() -> None:
    parser = argparse.ArgumentParser(description="Build the single Qiushi V4.0 editing-guide HTML.")
    parser.add_argument("plan"); parser.add_argument("--evidence-dir", required=True); parser.add_argument("--output-dir", required=True)
    args = parser.parse_args(); plan = str(Path(args.plan).expanduser().resolve()); evidence = str(Path(args.evidence_dir).expanduser().resolve()); output = Path(args.output_dir).expanduser().resolve(); output.mkdir(parents=True, exist_ok=True)
    run("validate_editing_guide_plan.py", plan, "--evidence-dir", evidence)
    target = output / "秋拾短片诊断.html"
    run("build_editing_guide.py", plan, "--evidence-dir", evidence, "--output", str(target))
    print(f"V4 SHORT VIDEO DIAGNOSIS: READY — {target}")

if __name__ == "__main__": main()
