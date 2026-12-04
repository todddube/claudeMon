# Releasing

claudeMon has tagged releases (`v0.2.0` and later). Homebrew users get the latest release; uv, clone
and plugin users get `main`. So every merge to `main` with the checks green reaches some users, and a
release reaches the rest. This page says what to run first, what CI does, how to cut a release, and
how users pick up a change.

## The version

There is one version string, `__version__` in `src/claudemon/__init__.py`. `pyproject.toml` reads it
(`dynamic = ["version"]`), and `claudemon --version` prints it. Change it there and nowhere else.

## Before merging

Run these from the repo root.

```sh
uv run --python /usr/bin/python3 pytest -q     # the floor, Python 3.9
uv run --python 3.13 pytest -q                 # the newest
python3 -m unittest                            # the clone route: stock Python, nothing installed
uv run ruff check
python3 tests/parity/harness.py --python /usr/bin/python3 --python "$(command -v python3.13)"
tools/brew-check.sh                            # on a Mac with Homebrew
```

- The parity harness compares the tree with the commit pinned in `tests/parity/BASELINE`. It exists
  for the reorganisation and can be retired with it.
- `tools/brew-check.sh` clones the checkout, installs the formula from that clone through a local tap,
  runs `claudemon --version` and `brew test`, then styles and audits the pristine formula. It
  uninstalls and untaps everything on exit, whether it passed or not, but it leaves `python@3.14`
  installed if it had to pull it in. `CLAUDEMON_BREW_CHECK=1 pytest tests/test_packaging.py` runs it
  from the test suite.

## CI jobs

Defined in `.github/workflows/tests.yml`.

| Job | Runs on | PR check |
|---|---|---|
| `test` (3.9, 3.13) | macOS | Yes, and the required check names |
| `test-linux` (3.9, 3.13) | Linux | Can be |
| `lint` | Linux | Can be |
| `clone-route` | macOS | Can be |
| `wheel` | macOS, Linux | Can be |
| `parity` (3.9, 3.13) | macOS, Linux | Can be |
| `tap-system-python` | macOS, Linux | Can be |
| `brew` | macOS | Can be |
| `brew-main` | macOS | No: runs only on a push to `main` |

Keep the `test` job's name and matrix, so the repository's required-check settings keep matching.
The owner opts the other jobs in as required when wanted.

## After the merge: brew-main

`brew-main` installs from the Homebrew tap (`todddube/homebrew-claudemon`) as a user would: the
latest release first, then `--HEAD` (the new `main`), running `claudemon --version` with a temporary
`CLAUDE_CONFIG_DIR` after each. If it fails it opens an issue titled "brew install fails on main",
with a link to the run. That means a user following the README would hit the same failure: fix it on
`main`. Typical causes are a Python or setuptools change that the formula's `setuptools` resource no
longer matches, and a Homebrew policy change. The tap copies its formula from `main` every six hours,
so a formula fix reaches it (and this job) after the next sync.

## How users upgrade

| Installed with | Upgrade with |
|---|---|
| Homebrew | `brew upgrade claudemon` (installed with `--HEAD`: `brew upgrade --fetch-HEAD claudemon`) |
| uv | `uv tool upgrade claudeMon` |
| A clone | `git pull` |
| The Claude Code plugin | `claude plugin marketplace update claudemon`, then `claude plugin update claudemon@claudemon` (or `git pull`, for a marketplace added from a clone) |

The plugin has no version of its own: Claude Code versions it by the commit, so every merge to `main`
is a new plugin release. A plugin user restarts Claude Code after updating.

After an upgrade nothing else is needed: the tap in `~/.claude/claudemon/` is repaired by the app on
its next start. To remove claudeMon, run `claudemon uninstall` first, then `brew uninstall claudemon`.

## Homebrew trust

Homebrew 7 refuses to load a formula from an untrusted tap. Tapping does not trust it, but a fully
qualified `brew install --HEAD todddube/claudemon/claudemon` is accepted without `brew trust`
(verified with Homebrew 7.0.13). `brew test` by the same
qualified name does need it: it stops with "Refusing to load formula ... from untrusted tap".
`tools/brew-check.sh` runs `brew trust` for its two taps before `brew test`, `brew style` and
`brew audit`. Users who only
install need nothing extra.

## The Homebrew tap

Homebrew installs come from the tap repository
[todddube/homebrew-claudemon](https://github.com/todddube/homebrew-claudemon), which is what makes
`brew install todddube/claudemon/claudemon` work with no URL. Its `Formula/claudemon.rb` is a copy:
the source is `Formula/claudemon.rb` here. The tap's `sync` workflow copies it from `main` every six
hours, and can be run by hand (`gh workflow run sync.yml --repo todddube/homebrew-claudemon`). Always
change the formula here; a change made in the tap is overwritten by the next sync.

GitHub turns off scheduled workflows in a repository with no activity for 60 days. If the tap stops
syncing, enable the workflow again in its Actions tab; the release steps below run it by hand anyway.

Machines that tapped the old long form (`brew tap todddube/claudemon https://github.com/todddube/claudeMon`)
read the formula straight from this repository and keep working. They can switch with
`brew tap --custom-remote todddube/claudemon https://github.com/todddube/homebrew-claudemon`.

## Cutting a release

Releases use [semantic versioning](https://semver.org) and tags named `v<version>`, such as `v0.2.0`.
Each release takes two PRs, because the formula's checksum exists only once the tag does.

1. **Bump the version.** In a PR, change `__version__` in `src/claudemon/__init__.py`. Merge it when
   the checks are green.
2. **Tag and publish.** On an up-to-date, clean `main`, run `tools/release.sh`. It tags
   `v<version>`, pushes the tag, publishes a GitHub release with generated notes, and writes the
   tag's tarball `url` and `sha256` into `Formula/claudemon.rb`, leaving that change uncommitted.
3. **Point the formula at it.** Commit the formula change in a second PR. The `brew` check installs
   it from the PR. Merge it when green.
4. **Sync the tap.** Run `gh workflow run sync.yml --repo todddube/homebrew-claudemon` (or wait up
   to six hours). Then check what users get:
   `brew update && brew upgrade claudemon && claudemon --version`.

Between steps 2 and 4, Homebrew users still get the previous release. If step 3 fails, fix it and
re-run step 3: never move a published tag. To fix a broken release, release the next patch version.
