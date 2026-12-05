#!/bin/sh
# Claude Wrapped, Christmas edition: download one pinned version and run it on this computer.
#   curl -fsSL https://raw.githubusercontent.com/spirosbax/claude-wrapped-christmas/v0.2.0/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --name Ada      (pass flags after "sh -s --")
set -eu

REPO=spirosbax/claude-wrapped-christmas
TAG=v0.2.0
URL="https://codeload.github.com/$REPO/tar.gz/refs/tags/$TAG"

for tool in curl tar python3; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Claude Wrapped needs $tool." >&2; exit 1; }
done

TMPBASE=${TMPDIR:-/tmp}
TMP=$(mktemp -d "${TMPBASE%/}/claude-wrapped.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
trap 'exit 1' INT TERM

echo "Claude Wrapped $TAG. What happens now:"
echo "  1. Download $URL"
echo "     into $TMP (deleted when done)."
echo "  2. Run: python3 wrapped.py $*"
echo "     It reads ~/.claude on this computer and sends nothing anywhere."
echo "     It writes ~/claude-wrapped-<year>.html and opens it in your browser."
echo "  Read the script first: https://github.com/$REPO/blob/$TAG/wrapped.py"
echo

curl -fsSL "$URL" | tar -xzf - -C "$TMP" --strip-components=1
python3 "$TMP/wrapped.py" "$@"
