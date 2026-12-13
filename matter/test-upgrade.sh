#!/bin/sh
# Execute under an unprivileged test account inside an isolated network namespace.
set -eu
cd "$(dirname "$0")"
test "$(id -u)" -ne 0
test -d node_modules
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
ln -s "$PWD/node_modules" "$work/node_modules"
cp screen.js actions.js panel.js package.json upgrade-check.mjs "$work/"
grep -q 'const resetButtons=await addActions(' screen.js
sed '/const resetButtons=await addActions(/c\  const resetButtons=async()=>{};' screen.js > "$work/legacy.js"
timeout 75s node "$work/upgrade-check.mjs"
