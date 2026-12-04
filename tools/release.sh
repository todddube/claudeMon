#!/usr/bin/env bash
# Tag the version in src/claudemon/__init__.py, publish its GitHub release, and point
# Formula/claudemon.rb at that release's source tarball. Run from an up-to-date, clean main after the
# version bump has merged. It leaves the formula change uncommitted, for a PR; docs/RELEASING.md has
# the steps around it. Needs git, gh (signed in) and curl.
set -euo pipefail

REPO=todddube/claudeMon
TAP_REPO=todddube/homebrew-claudemon
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

VERSION=$(sed -nE 's/^__version__ = "([^"]+)"$/\1/p' src/claudemon/__init__.py)
TAG="v$VERSION"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "release: odd version '$VERSION'" >&2; exit 1; }

git fetch --quiet origin main --tags
[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || { echo "release: check out main first" >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "release: the working tree is not clean" >&2; exit 1; }
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "release: main is not origin/main; pull or push first" >&2; exit 1; }
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  echo "release: $TAG already exists" >&2; exit 1
fi

echo "release: tagging $TAG at $(git rev-parse --short HEAD)"
git tag -a "$TAG" -m "claudeMon $VERSION"
git push --quiet origin "$TAG"
gh release create "$TAG" --repo "$REPO" --title "claudeMon $VERSION" --generate-notes --verify-tag

# The formula's stable source: GitHub's tarball of the tag. Its checksum is what Homebrew verifies.
URL="https://github.com/$REPO/archive/refs/tags/$TAG.tar.gz"
SHA=$(curl -fsSL "$URL" | shasum -a 256 | cut -d' ' -f1)
[[ "$SHA" =~ ^[0-9a-f]{64}$ ]] || { echo "release: no checksum for $URL" >&2; exit 1; }

# Replace the stable url and sha256 (the two lines after homepage), or add them there the first time.
F=Formula/claudemon.rb
if grep -q '^  url "https://github.com/' "$F"; then
  sed -i.bak -E "s|^  url \"https://github.com/[^\"]+\"$|  url \"$URL\"|; /^  url \"https:\/\/github.com/{n;s|^  sha256 \"[0-9a-f]+\"$|  sha256 \"$SHA\"|;}" "$F"
else
  sed -i.bak -E "/^  homepage /a\\
\\  url \"$URL\"\\
\\  sha256 \"$SHA\"
" "$F"
fi
rm -f "$F.bak"
grep -q "$SHA" "$F" || { echo "release: could not write the checksum into $F" >&2; exit 1; }

cat <<EOF
release: $TAG is published, and $F now points at it:
  url    $URL
  sha256 $SHA
Next: open a PR with $F and merge it when the brew check passes. The Homebrew tap
($TAP_REPO) copies the formula from main within six hours, or at once with:
  gh workflow run sync.yml --repo $TAP_REPO
EOF
