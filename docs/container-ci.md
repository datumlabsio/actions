# `container-ci` — lint, build, SBOM, scan, publish

```yaml
jobs:
  container:
    uses: datumlabsio/actions/.github/workflows/container-ci.yml@v0.12.0
    permissions:
      contents: read
      packages: write
```

## The order is the control

`lint → build → SBOM → scan → publish`, and **publish is a separate job that `needs` the scan**.

Not a step after the scan — a *job*. A step can be reached by a workflow edit that moves it above the scan; a job dependency cannot be satisfied by a scan that failed. Scanning after publishing tells you what you have already shipped.

**The pushed image is the scanned image** — the same bytes, not a rebuild. `build-scan` builds each platform once, to an OCI archive; the SBOM and the scan read that archive; `publish` pushes it with `skopeo` and builds nothing. On the way it checks every blob's sha256 and size, refuses if the platforms it holds are not exactly the ones asked for, and after each push asks the registry for what it now holds and compares digests. `publish` used to rebuild the image and push the rebuild: a second build nothing had scanned, and half of every release's minutes.

## Why GHCR

**Publishing needs no credentials.** `GITHUB_TOKEN` is already scoped to the registry. ECR would put long-lived AWS keys in CI.

§4 says CI publishes an artifact and the install pulls it. The fewer secrets in the publishing half, the more that holds.

## Reporting before gating

`gate-on` is **empty by default** — Trivy reports and does not fail.

A base image carries findings nobody has triaged. Gating on day one blocks the first author to touch a Dockerfile for something they did not cause and cannot fix, and that is how a gate gets routed around rather than respected.

Set `gate-on: CRITICAL` once the real number is known. Same phase-in as §11 coverage.

## Inputs

| Input | Default | |
|---|---|---|
| `dockerfile` | `Dockerfile` | |
| `image-name` | the repo name | right for one image, wrong for a monorepo — pass it there |
| `hadolint` | `true` | a finding fails |
| `sbom` | `true` | syft, SPDX, kept 30 days |
| `scan-severity` | `HIGH,CRITICAL` | what Trivy **reports** |
| `gate-on` | *(empty)* | what **fails** the build |
| `build-args` | *(empty)* | `KEY=VALUE` per line, into **both** builds |
| `publish` | `false` | only ever true on the default branch |
| `registry` | `ghcr.io` | anything else: image goes to `<registry>/<image-name>` via Workload Identity; caller grants `id-token: write` |
| `workload-identity-provider` | *(empty)* | required unless `ghcr.io`; pass a variable, never a literal |
| `service-account` | *(empty)* | required unless `ghcr.io` |
| `platforms` | *(empty)* | e.g. `linux/amd64,linux/arm64`. Each architecture builds **natively**, arm64 on GitHub's `ubuntu-24.04-arm`; `build-scan` SBOMs and scans every platform, and `gate-on` applies to each, before `publish` pushes them; see [`platforms`](#platforms) |
| `latest` | `true` | also move `latest` to this build, pushed after the SHA and version tags. Set `false` for a registry with tag immutability (Artifact Registry), which refuses to move it |
| `also-registry` | *(empty)* | a second registry, reached by Workload Identity, that gets **the same scanned image** under the SHA and version, never `latest`. One build for both; see [`also-registry`](#also-registry) |
| `runner-label` | `ubuntu-latest` | where `lint` and the amd64 `build-scan` leg run. **Ignored when `publish` is true.** `publish` and the arm64 leg never move; see [`runner-label`](#runner-label) |
| `test-target` | *(empty)* | a Dockerfile stage that runs tests and is **never shipped**, built by its own job, `test-target`, with `--target`; nothing is pushed or loaded. **Never built when `publish` is true or `version` is set.** Refused, whether or not `test-paths` matched, if it is the last stage or a later stage uses it; see [`test-target`](#test-target) |
| `test-paths` | *(empty)* | only build `test-target` when a pull request changes one of these git glob pathspecs, relative to the **repository root**, separated by spaces or newlines (`mcp-server/viewer/**`). Empty: every run. Anything but a pull request: always builds. The never-shipped check runs either way |

`publish` defaults to false deliberately. A pull request from a fork must not be able to push an image.

One output, `test-target`: `built` (the stage built, so its tests passed), `skipped-paths` (no `test-paths` path changed), or empty (`test-target` unset, or a run that publishes).

### `build-args`

One `KEY=VALUE` per line. Blank lines are ignored, and a value may contain spaces.

```yaml
with:
  image-name: polaris-introspector-heavy
  build-args: |
    PROFILE=heavy
```

It exists for an image with **more than one shape from one Dockerfile** — a lean build and a heavy one carrying extra SDKs, say. Without it the only way to publish the second shape is a duplicated Dockerfile, which drifts from the first in a way nobody notices until the two disagree.

The args go to the scanned build **and** the published build, because those must be the same image. Passing a profile to one and not the other would publish a variant nothing had scanned while the run still went green.

**Never pass a secret.** A build argument is recorded in the image's own metadata, and `docker history` prints it back out of any pulled copy — a token passed here ships to everyone who can pull the image. Use it for build-time *shape*: a profile, a variant, a feature flag. Nothing that would matter if it were published, because it is.

### `platforms`

```yaml
with:
  platforms: linux/amd64,linux/arm64
```

`build-scan` runs **one leg per architecture, each on a runner of that architecture**: `build-scan` on `ubuntu-latest` for amd64 (and, under QEMU, anything GitHub has no runner for), `build-scan (arm64)` on `ubuntu-24.04-arm` for arm64. Each leg builds its platforms to OCI archives, writes an SBOM per platform (`sbom-linux-arm64.spdx.json`; the arm64 leg's go in `sbom-<sha>-arm64`), and runs Trivy on each. With `gate-on`, one platform over the line fails its leg, and publish never starts. `publish` joins the legs' archives into one multi-arch image and pushes it.

Before #113 was fixed, only the runner's native amd64 build was scanned, and an arm64 half reached the registry having passed no scan. The arm64 half used to be built under QEMU on an amd64 runner — about 15 minutes an image against 3 natively — and then built a second time in `publish`. On a polaris release of ten images that was most of the Actions bill. GitHub has offered arm64 runners to private repositories since January 2026; they count against the same included minutes.

Without `platforms`: one native linux/amd64 build, one `sbom.spdx.json`, one scan, pushed as a plain single-platform manifest, as before — now an OCI manifest rather than Docker's own format, which every registry and runtime we pull from reads.

### `also-registry`

```yaml
permissions:
  contents: read
  packages: write   # GHCR
  id-token: write   # Workload Identity, for also-registry
  actions: write    # drop the scanned archives once published
with:
  platforms: linux/amd64,linux/arm64
  also-registry: ${{ vars.CHART_REGISTRY }}
  workload-identity-provider: ${{ vars.GCP_WIF_PROVIDER }}
  service-account: ${{ vars.GCP_PUBLISHER_SA }}
```

For an image that has to be in two registries — GHCR for Proxmox and Artifact Registry for installs, in polaris's case. It used to take two calls, so two complete builds and scans of the same sources; now one build is scanned once and pushed to both. The second registry gets the SHA and version tags and never `latest`, because it is there for a registry with tag immutability. Empty pushes to `registry` only.

**The primary registry goes first, on its own.** It is signed in to and pushed before the second registry is touched, so a second-registry failure — its Workload Identity sign-in included — leaves the primary fully tagged and fails the job. When these were two jobs, a registry-0 failure left GHCR, which Proxmox pulls, published; one job keeps that. Re-run the failed job to complete the second.

**The scanned archives are kept three days and dropped as soon as publish succeeds.** They are gigabytes per release, and Actions storage is billed by the hour against the same budget as the minutes. Three days lets a failed publish be re-run across a weekend. Dropping them needs `actions: write` on the calling job; without it publish says so and the archives expire on their own. Dropping them never fails publish: the images are already pushed by then, and a failed publish would skip `publish-charts`.

### `runner-label`

```yaml
with:
  publish: false
  runner-label: datum
```

For a pull request's image checks. In polaris they were most of the paid minutes left after releases stopped rebuilding unchanged images, and they hold no credential, so they can run on the self-hosted runner like the rest of a pull request's CI.

**Only the jobs with no credential move.** `lint` and the amd64 `build-scan` leg go to `runner-label`. `publish`, which signs in to the registries, always runs on `ubuntu-latest`, and the arm64 leg always runs on `ubuntu-24.04-arm`, because there is no arm64 self-hosted runner.

**A run that publishes ignores it.** With `publish: true` every job stays on GitHub-hosted runners, whatever `runner-label` says. An image that ships is built and scanned on a fresh VM, never on a machine that every pull request's jobs have also run on, where one of them could have left something in the build cache for the next.

**The org kill switch applies as everywhere else.** While `DATUM_RUNNER_OFFLINE` is `"true"`, both jobs go back to `ubuntu-latest`.

**What the runner needs.** Docker in **rootless** mode, never the `docker` group: membership of that group is root on the machine, for every job. The daemon must run the containerd image store (the default for a new Docker 29 install), because the self-hosted leg builds with the daemon's own builder, and that builder can only write the OCI archive the scan reads with that store. The docker-container builder used on GitHub-hosted runners needs a privileged BuildKit container, which rootless Docker cannot fully grant. QEMU needs root to register, so a `platforms` value that would need it fails the leg at once, saying so. Setup is in [`self-hosted-runners.md`](self-hosted-runners.md#docker-for-image-checks).

### `test-target`

A stage of the image's own Dockerfile that runs tests while it builds, and is never shipped. The first user is polaris's mcp-server, whose viewer is tested with Playwright in a sandboxed iframe: a browser the shipped image must not carry, and a 2 GB image no other check needs.

```dockerfile
# Above the shipped stage, never last: the last stage is what ships.
# Pinned by digest, like every base (DL3006); Renovate raises it.
FROM mcr.microsoft.com/playwright:v<version>-noble@sha256:<digest> AS viewer-e2e
WORKDIR /viewer
COPY viewer/package.json viewer/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY viewer/ ./
RUN npm run test:e2e

FROM python:3.12-slim@sha256:<digest>
# ... the shipped image, unchanged
```

```yaml
container-mcp-server:
  needs: changes
  if: ${{ contains(format(' {0} ', needs.changes.outputs.changed), ' mcp-server ') }}
  uses: datumlabsio/actions/.github/workflows/container-ci.yml@<the first release with test-target>
  permissions:
    contents: read
    packages: write
  with:
    working-directory: mcp-server
    publish: false
    runner-label: datum
    test-target: viewer-e2e
    test-paths: |
      mcp-server/viewer/**
      mcp-server/Dockerfile
```

**Its own job, named `test-target`** whatever the stage is called, so the check is `<calling job> / test-target` (`container-mcp-server / test-target` above) and stays that when the stage is renamed. It runs beside `build-scan`; neither `build-scan` nor `publish` waits for it, and BuildKit builds only the stages the shipped target uses, so the shipped image never runs these tests.

**Never on a release.** With `publish: true` or a `version`, the job is skipped, whatever `test-target` says. A release ships what `build-scan` scanned; the tests ran on the pull request.

**Only when a listed path changed.** On a pull request the job compares GitHub's merge commit with its first parent — exactly what the pull request changes, not what the base gained since — against `test-paths`, git glob pathspecs from the repository root: `dir/**` is everything under `dir`, and `*` does not cross a `/`. Nothing matched: the job skips the build, **succeeds** and says so, rather than vanishing, and the output is `skipped-paths`. The never-shipped check below still runs, and fails the job if it fails. Whenever it cannot tell — a push, a merge queue, `workflow_dispatch`, no merge commit, a git error — it builds: a run that quietly checks nothing is worse than one that checks too much.

**List the Dockerfile in `test-paths`**, and anything else the stage `COPY`s. Otherwise a Renovate bump of the Playwright digest changes only the Dockerfile and merges without running the tests it could break.

**"Never shipped" is checked, not assumed, on every run of the job** — including a pull request that changes no `test-paths` path, since a Dockerfile can be broken by a change `test-paths` does not list. The job fails, before building, if the stage is the Dockerfile's last stage (it would be what `build-scan` scans and `publish` pushes), if there is no stage of that name, or if a later stage is `FROM` it or uses it with `COPY --from=` or a mount's `from=` in any position (`--mount=from=<stage>`, `--mount=type=cache,from=<stage>,…`) — by name in any case, or by its number (`--from=0` is the first `FROM`). Every build of the shipped image, a release's included, would then run the tests. `from=` written through a build argument (`--from=${STAGE}`) is not resolved, so it is not caught. The build is `--target <stage> --output type=cacheonly`: nothing is pushed, loaded or written out, and a failing `RUN` fails the job with its output in the log (`--progress=plain`). It gets the same `build-args` as the shipped build, and builds for the runner's own platform only.

**Where it runs.** Like `lint`: `runner-label`, unless the org kill switch is on. On a self-hosted runner it builds with the daemon's builder, so a passing stage stays in that daemon's build cache, and a rerun with identical inputs is a cache hit that does not run the tests again. Identical inputs, identical result; change anything the stage copies and it runs.

#### Making it a required check

Not required by default; make it one once it has been stable for a while. In the calling repository: **Settings → Rules → Rulesets**, the ruleset protecting the default branch, **Require status checks to pass**, and add `<calling job> / test-target`: a called workflow's checks are named `<calling job> / <called job>`.

**The calling job must report on every pull request for that to work.** Inside container-ci the check always reports when `test-target` is set: success when nothing listed changed and the stage is not the shipped one, skipped on a release, which GitHub counts as passing. But a calling job skipped by its *own* `if:` — `container-mcp-server` above, on a pull request that does not touch `mcp-server/` — reports no `container-mcp-server / test-target` at all, and a required check that never reports blocks the pull request forever ([`changed-paths.md`](changed-paths.md#what-it-does-not-do)). Either require it only where the calling job runs unconditionally, or require an aggregating job in the caller that `needs` it.

## The hadolint config

The lint stage reads `<config-dir>/hadolint.yaml` if the repo has vendored one, exactly as it reads `container-tool-versions.txt`. **Absent means unchanged** — hadolint's built-in defaults, which is what every caller got before the file existed.

Vendor it the usual way: copy `configs/hadolint.yaml` from this repo, keep the `# datum-config:` stamp, and bump rather than edit. A local `hadolint` run then reads the same rules CI does.

It currently waives one rule, **DL3008** (pin versions in `apt-get install`), and the file carries the written reason DES §5 requires. The short version: an exact apt pin stops resolving the moment Debian issues a point release, so the build fails on a commit nobody touched, and nothing bumps apt pins for us. Digest-pinned bases (DL3006), the SBOM and the Trivy scan cover the same ground without that failure mode.

## One thing that will bite on a bump

**hadolint renamed its release assets.** v2.12.0 shipped `hadolint-Linux-x86_64`; v2.15.1 ships `hadolint-linux-x86_64` — lowercase. A version bump alone changes the download URL, and the failure is a 404 during install rather than anything that looks like a version problem.

I wrote the capitalised form from memory and it would have 404'd on the first run.

## Verified

`self-test` runs the workflow against `tests/fixtures/container-ok` — which builds for real, from a base pinned by a **resolvable** digest, because a fixture that cannot build proves nothing about a workflow whose job is building. It runs it a second time with `platforms: linux/amd64,linux/arm64`, so the multi-platform path (a native arm64 leg, a build, SBOM and scan per platform) is exercised on every pull request too.

`publish` never pushes anywhere real from `self-test` — a pull request from a fork must never be able to — so `container-publish-end-to-end` runs its own `Build`, `Join` and `Push` steps, cut out of the workflow file, against a registry that lives only inside that job. It asserts the registry holds exactly the scanned manifests under the right tags, that the second registry never gets `latest`, that one platform is pushed as a plain manifest, and that one changed byte in a scanned layer, or a platform whose archive never arrived, stops publish before it pushes. `tests/merge_oci_unit.py` runs 26 further cases against the shipped copy of the merge.

`test-target` is run three times against `tests/fixtures/container-test-target`, whose `test` stage runs unittest above the shipped stage: with `test-paths: "**"` (must build), with a path no pull request touches (must be skipped on a pull request — which also proves the merge-commit diff works on GitHub — and built on a push), and with a `version` (must not run). A job then checks each call's `test-target` output, and that the plain `container-ci` call, with the input unset, reports nothing. `tests/container_test_target.py` runs the job's own steps, cut out of the workflow: the path decision in a real git repository with a merge commit, the stage-order guard against every wrong order and every place a mount can name the stage, a walk of the job's steps in order with each `if:` honoured that shows the guard runs and can fail the job when no listed path changed, and the fixture built twice, once as is and once with a build argument that makes its test fail — which must fail the build, or a dropped `--target` would pass by building the shipped stage instead.

And directly against `tests/fixtures/container-bad`, which must be refused: `:latest`, unpinned apt packages, no cache cleanup, `ADD` from a URL, and a shell-form `CMD`.
