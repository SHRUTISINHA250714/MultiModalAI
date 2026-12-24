"""Run every test script; exits with an error if any fails.  Usage: python tests/run_all.py"""
import os
import subprocess
import sys
from pathlib import Path

here = Path(__file__).parent
on_github = os.getenv("GITHUB_ACTIONS") == "true"
failed = []
for t in sorted(here.glob("test_*.py")):
    print(f"\n===== {t.name} =====", flush=True)
    p = subprocess.run([sys.executable, str(t)], capture_output=True, text=True,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                       encoding="utf-8", errors="replace")
    out = p.stdout + p.stderr
    print(out, flush=True)
    if p.returncode != 0:
        failed.append(t.name)
        if on_github:  # show the failing checks on the run's summary page
            lines = [l for l in out.splitlines() if l.startswith("FAIL") or "Error" in l]
            lines += out.strip().splitlines()[-15:]
            msg = "%0A".join(l.replace("%", "%25").replace("\r", "") for l in lines[-40:])
            print(f"::error title={t.name} failed::{msg}", flush=True)
print("\nFAILED: " + ", ".join(failed) if failed else "\nAll test files passed.")
sys.exit(1 if failed else 0)
