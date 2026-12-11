#!/usr/bin/env python3
"""container-ci's `test-target` job: it runs only when a listed path changed,
never on a release, never builds the shipped stage, and a failing test fails it.

The job's own steps are cut out of container-ci.yml and run here, so the copy
tested is the copy that ships:

  * "Did a listed path change" runs in a real git repository whose HEAD is a
    merge commit, the shape GitHub checks out for a pull request. A change on
    the BASE side must not count; only what the pull request changes does.
  * "The test stage is not the shipped one" runs against Dockerfiles that get
    the stage order wrong in each way it can be wrong.
  * With --build, "Build the test stage" builds tests/fixtures/container-test-target
    twice: as is, which must pass, and with BREAK_THE_TEST=yes, which must
    FAIL. A passing build alone proves nothing: if `--target` were dropped, the
    shipped stage would build instead, run no test, and pass. --build needs
    docker with buildx; self-test runs it, locally it is optional.

Run: python3 tests/container_test_target.py [--build]   (needs PyYAML)
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "container-ci.yml").read_text())
FIXTURE = ROOT / "tests" / "fixtures" / "container-test-target"
FAILURES = []


def check(name, ok, detail=""):
    print(f"    [{'ok' if ok else 'FAIL'}] {name}{'' if ok else f' -- {detail}'}")
    if not ok:
        FAILURES.append(name)


def step(name):
    for s in WF["jobs"]["test-target"]["steps"]:
        if s.get("name") == name:
            assert "${{" not in s["run"], f"{name!r} reads an expression; pass it through env"
            return s["run"]
    sys.exit(f"FAIL: container-ci.yml has no step {name!r} in test-target")


DECIDE = step("Did a listed path change")
GUARD = step("The test stage is not the shipped one")
BUILD = step("Build the test stage")


def bash(script, cwd, **env):
    with tempfile.NamedTemporaryFile("r", delete=False) as out:
        path = out.name
    try:
        p = subprocess.run(["bash", "-c", script], cwd=cwd, capture_output=True, text=True,
                           env=dict(os.environ, GITHUB_OUTPUT=path, **env))
        got = dict(l.split("=", 1) for l in Path(path).read_text().splitlines() if "=" in l)
    finally:
        os.unlink(path)
    return p, got


# --- the job's wiring ------------------------------------------------------
print("wiring")
on = WF.get("on", WF.get(True))["workflow_call"]
inputs = on["inputs"]
job = WF["jobs"]["test-target"]
check("test-target and test-paths are off by default",
      inputs["test-target"]["default"] == "" and inputs["test-paths"]["default"] == "")
check("the check name is fixed, whatever the stage is called", job.get("name") == "test-target",
      repr(job.get("name")))
check("never on a run that publishes or carries a version",
      "!inputs.publish" in job["if"] and "inputs.version == ''" in job["if"], job["if"])
check("holds contents: read and nothing more", job.get("permissions") == {"contents": "read"},
      repr(job.get("permissions")))
needs = lambda j: WF["jobs"][j].get("needs") or []
check("neither build-scan nor publish waits for it",
      "test-target" not in needs("build-scan") and "test-target" not in needs("publish"))
co = next(s for s in job["steps"] if "actions/checkout@" in str(s.get("uses")))
check("checks out the merge commit's parents", (co.get("with") or {}).get("fetch-depth") == 2)
check("the workflow says what it did, as an output",
      "jobs.test-target.outputs.result" in on["outputs"]["test-target"]["value"])


# --- which runs build the stage --------------------------------------------
def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
                            GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null"))


def write(repo, rel, text="x\n"):
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def pull_request(tmp, pr_files, base_files=(), merge=True):
    """A repo whose HEAD is what GitHub checks out for a pull request: a merge
    of the PR branch into a base that has moved on with `base_files`."""
    repo = Path(tmp) / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for rel in ("mcp-server/Dockerfile", "mcp-server/src/app.py", "mcp-server/viewer/src/a.ts",
                "mcp-server/viewer-old/b.ts", "README.md"):
        write(repo, rel)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "checkout", "-q", "-b", "pr")
    for rel in pr_files:
        write(repo, rel, "changed by the pull request\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "pr")
    git(repo, "checkout", "-q", "main")
    for rel in base_files:
        write(repo, rel, "changed on the base\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "base moved on")
    if merge:
        git(repo, "merge", "-q", "--no-ff", "-m", "merge", "pr")
    else:
        git(repo, "checkout", "-q", "pr")  # the branch tip itself, not a merge
    # The job's working-directory is the component, and the patterns are
    # relative to the repository root regardless.
    return repo / "mcp-server"


VIEWER = "mcp-server/viewer/**"
print("which runs build the stage")
cases = [
    ("a pull request that changes the viewer builds it",
     dict(pr=["mcp-server/viewer/src/a.ts"]), VIEWER, "pull_request", "true"),
    ("a deep file under the viewer counts",
     dict(pr=["mcp-server/viewer/e2e/specs/frame.spec.ts"]), VIEWER, "pull_request", "true"),
    ("a pull request that changes only the server skips it",
     dict(pr=["mcp-server/src/app.py"]), VIEWER, "pull_request", "false"),
    ("a folder that merely starts with the same name does not count",
     dict(pr=["mcp-server/viewer-old/b.ts"]), VIEWER, "pull_request", "false"),
    ("the BASE moving on under the viewer does not count; only the pull request does",
     dict(pr=["README.md"], base=["mcp-server/viewer/src/a.ts"]), VIEWER, "pull_request", "false"),
    ("several patterns, one per line: the Dockerfile counts",
     dict(pr=["mcp-server/Dockerfile"]), f"{VIEWER}\nmcp-server/Dockerfile", "pull_request", "true"),
    ("several patterns, space-separated, none matching: skipped",
     dict(pr=["README.md"]), f"{VIEWER} mcp-server/Dockerfile", "pull_request", "false"),
    ("a bare ** matches any change (self-test relies on it)",
     dict(pr=["README.md"]), "**", "pull_request", "true"),
    ("empty test-paths builds on every pull request",
     dict(pr=["README.md"]), "", "pull_request", "true"),
    ("a push cannot tell what a pull request changed, so it builds",
     dict(pr=["README.md"]), VIEWER, "push", "true"),
    ("a merge-queue run builds",
     dict(pr=["README.md"]), VIEWER, "merge_group", "true"),
    ("HEAD that is not a merge commit: it cannot tell, so it builds",
     dict(pr=["README.md"], merge=False), VIEWER, "pull_request", "true"),
]
for name, shape, paths, event, want in cases:
    with tempfile.TemporaryDirectory() as tmp:
        cwd = pull_request(tmp, shape["pr"], shape.get("base", ()), shape.get("merge", True))
        p, out = bash(DECIDE, cwd, TEST_TARGET="test", TEST_PATHS=paths, EVENT_NAME=event)
        ok = p.returncode == 0 and out.get("run") == want
        if want == "false":
            ok = ok and out.get("result") == "skipped-paths"
        else:
            ok = ok and "result" not in out
        check(name, ok, f"exit {p.returncode}, outputs {out}, {p.stdout.strip()} {p.stderr.strip()}")

# --- the stage is never the shipped one ------------------------------------
SHIPPED = "FROM python:3.12-slim@sha256:" + "0" * 64 + "\nCMD [\"python\"]\n"
TEST = "FROM python:3.12-slim@sha256:" + "0" * 64 + " AS test\nRUN true\n"
print("the stage is never the shipped one")
guard = [
    ("the fixture passes", (FIXTURE / "Dockerfile").read_text(), "test", True),
    ("a test stage above the shipped one passes", TEST + SHIPPED, "test", True),
    ("stage names are case-insensitive, like Docker's",
     TEST.replace("AS test", "as Test") + SHIPPED, "TEST", True),
    ("a --platform flag is not taken for the base",
     TEST.replace("FROM ", "FROM --platform=$BUILDPLATFORM ") + SHIPPED, "test", True),
    ("a later stage that only shares a prefix is fine",
     TEST + "FROM python AS test-data\nRUN true\n" + "COPY --from=test-data / /x\n" + SHIPPED,
     "test", True),
    ("a comment naming --from=test is not a use",
     TEST + "# nothing may COPY --from=test\n" + SHIPPED, "test", True),
    ("the test stage LAST would be what ships: refused", SHIPPED + TEST, "test", "is the last stage"),
    ("no such stage: refused", TEST + SHIPPED, "e2e", "has no stage named"),
    ("a later stage FROM the test stage: refused", TEST + "FROM test\nCMD [\"x\"]\n", "test", "is FROM"),
    ("the shipped stage copying from it: refused",
     TEST + SHIPPED + "COPY --from=test /src /src\n", "test", "copies or mounts"),
    ("a mount from it: refused",
     TEST + SHIPPED.replace("CMD", "RUN --mount=type=bind,from=test,target=/t true\nCMD"), "test", "copies or mounts"),
    ("a name that is not a stage name: refused", TEST + SHIPPED, "te st", "is not a Dockerfile stage name"),
]
for name, dockerfile, target, want in guard:
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "Dockerfile").write_text(dockerfile)
        p, _ = bash(GUARD, tmp, TEST_TARGET=target, DOCKERFILE="Dockerfile")
        said = p.stdout + p.stderr
        # A refusal must be the RIGHT refusal: a script that dies on a bash
        # it does not support also exits non-zero.
        ok = p.returncode == 0 if want is True else (p.returncode != 0 and want in said)
        check(name, ok, said.strip()[-300:])

# --- the stage really runs, and a failing test fails the job ---------------
if "--build" in sys.argv:
    print("the stage really runs")
    p, out = bash(BUILD, FIXTURE, TEST_TARGET="test", DOCKERFILE="Dockerfile", BUILD_ARGS="")
    check("the fixture's test stage builds, and says so", p.returncode == 0 and out.get("result") == "built",
          (p.stdout + p.stderr)[-600:])
    p, out = bash(BUILD, FIXTURE, TEST_TARGET="test", DOCKERFILE="Dockerfile",
                  BUILD_ARGS="BREAK_THE_TEST=yes")
    check("a failing test fails the build, so the stage really ran",
          p.returncode != 0 and "result" not in out and "test_not_told_to_fail" in p.stdout + p.stderr,
          (p.stdout + p.stderr)[-600:])
else:
    print("    [skip] --build not given: the docker half did not run")

if FAILURES:
    print(f"\nFAIL  {len(FAILURES)}: " + "; ".join(FAILURES))
    sys.exit(1)
print("\nPASS  test-target runs only when it should, never ships, and fails when its tests do")
