#!/usr/bin/env python3
"""Dropping the scanned archives never fails publish.

    python3 tests/drop_archives_never_fails.py

publish's last step deletes the scanned archives once every push has
succeeded. It runs after the images are pushed, so a failure there only marks
publish failed -- and a failed publish skips publish-charts, so the release
ships images and no charts. That happened to every Polaris release from
v0.254.2: the artifact lookup `id=$(gh api ...)` failed, and GitHub's
`bash -e` ended the step before the `if` that should have said so.

This cuts the step's own script out of container-ci.yml and runs it the way
GitHub does (`bash --noprofile --norc -eo pipefail`), with a fake `gh` on
PATH, and checks:

  * the lookup fails     -> exit 0, the "Could not delete" notice;
  * the lookup is empty  -> exit 0, the notice;
  * the delete fails     -> exit 0, the notice;
  * both succeed         -> exit 0, "Dropped <name>" for every archive;
  * the step is continue-on-error, so nothing it trips on fails the job.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "container-ci.yml").read_text())
NAME = "Drop the scanned archives"
FAILURES = []

STEP = next((s for s in WF["jobs"]["publish"]["steps"] if s.get("name") == NAME), None)
if STEP is None:
    sys.exit(f"FAIL: container-ci.yml has no step {NAME!r} in publish")

# A fake gh: the lookup prints LOOKUP_OUT and exits LOOKUP_RC; the delete
# exits DELETE_RC. Every call is logged, so the test can see what was asked.
FAKE_GH = """#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
if [ "${2:-}" = "-X" ]; then exit "${DELETE_RC:-0}"; fi
[ -z "${LOOKUP_OUT:-}" ] || echo "$LOOKUP_OUT"
exit "${LOOKUP_RC:-0}"
"""


def run(case, lookup_rc, lookup_out, delete_rc, want):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        for name in ("image-linux-amd64", "image-linux-arm64"):
            (tmp / "scanned" / name).mkdir(parents=True)
        script = tmp / "step.sh"
        script.write_text(STEP["run"])
        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp),
            "GITHUB_REPOSITORY": "example/repo",
            "GITHUB_RUN_ID": "1",
            "GH_LOG": str(tmp / "gh.log"),
            "LOOKUP_RC": str(lookup_rc),
            "LOOKUP_OUT": lookup_out,
            "DELETE_RC": str(delete_rc),
        }
        r = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],
            env=env, capture_output=True, text=True,
        )
        out = r.stdout + r.stderr
        if r.returncode != 0:
            FAILURES.append(f"{case}: exited {r.returncode}\n{out}")
        elif want not in out:
            FAILURES.append(f"{case}: expected {want!r}\n{out}")
        else:
            print(f"ok  {case}")


run("lookup fails", 1, "", 0, "::notice::Could not delete image-linux-amd64")
run("lookup finds nothing", 0, "", 0, "::notice::Could not delete image-linux-amd64")
run("delete fails", 0, "42", 1, "::notice::Could not delete image-linux-amd64")
run("both succeed", 0, "42", 0, "Dropped image-linux-arm64")

if STEP.get("continue-on-error") is not True:
    FAILURES.append(f"{NAME!r} must be continue-on-error: it runs after the push, "
                    "and a failure skips publish-charts")
else:
    print("ok  continue-on-error")

if FAILURES:
    print("\n".join(f"FAIL: {f}" for f in FAILURES))
    sys.exit(1)
print("Dropping the scanned archives never fails publish.")
