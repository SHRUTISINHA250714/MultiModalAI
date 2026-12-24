"""Run every test script; exits with an error if any fails.  Usage: python tests/run_all.py"""
import subprocess
import sys
from pathlib import Path

here = Path(__file__).parent
failed = []
for t in sorted(here.glob("test_*.py")):
    print(f"\n===== {t.name} =====", flush=True)
    if subprocess.run([sys.executable, str(t)]).returncode != 0:
        failed.append(t.name)
print("\nFAILED: " + ", ".join(failed) if failed else "\nAll test files passed.")
sys.exit(1 if failed else 0)
