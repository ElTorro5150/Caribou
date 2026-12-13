#!/usr/bin/env bash
set -u

ASSETS="${FRAMEOS_ASSETS_PATH:-/srv/assets}"
TOOLS="${FRAMEOS_TOOLS_PATH:-/srv/frameos/tools}"
STATE="${FRAMEOS_HEIC_STATE_PATH:-/srv/frameos/state/heic-import}"
TMPROOT="${FRAMEOS_HEIC_TMP_PATH:-/srv/frameos/tmp/heic-import}"
LOG_PREFIX="[frameos-heic]"
CONVERTER="$TOOLS/heif-convert"
LOCKFILE="/srv/frameos/runtime/heic-normalize.lock"

log() {
  printf '%s %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$LOG_PREFIX" "$*"
}

if [ ! -x "$CONVERTER" ]; then
  log "ERROR converter missing or not executable: $CONVERTER"
  exit 2
fi

mkdir -p "$STATE" "$TMPROOT" "$(dirname "$LOCKFILE")"

exec 9>"$LOCKFILE"
if ! flock -n 9; then
  exit 0
fi

converted=0
skipped=0
failed=0

while IFS= read -r -d '' src; do
  rel="${src#"$ASSETS"/}"
  fingerprint="$(stat -c '%Y:%s' "$src" 2>/dev/null || true)"
  if [ -z "$fingerprint" ]; then
    log "WARN unable to stat: $rel"
    failed=$((failed + 1))
    continue
  fi

  key="$(printf '%s' "$src" | sha256sum | awk '{print $1}')"
  stamp="$STATE/$key.stamp"
  outputs_state="$STATE/$key.outputs"

  outputs_ok=1
  if [ ! -s "$outputs_state" ]; then
    outputs_ok=0
  else
    while IFS= read -r old_output; do
      [ -n "$old_output" ] || continue
      if [ ! -f "$old_output" ]; then
        outputs_ok=0
        break
      fi
    done < "$outputs_state"
  fi

  if [ "$outputs_ok" -eq 1 ] && [ -f "$stamp" ] && [ "$(cat "$stamp" 2>/dev/null)" = "$fingerprint" ]; then
    skipped=$((skipped + 1))
    continue
  fi

  dir="$(dirname "$src")"
  filename="$(basename "$src")"
  stem="${filename%.*}"
  [ -n "$stem" ] || stem="image"

  work="$(mktemp -d "$TMPROOT/$key.XXXXXX")"
  if ! "$CONVERTER" "$src" "$work/output.png" >"$work/convert.log" 2>&1; then
    log "ERROR conversion failed: $rel"
    sed 's/^/  /' "$work/convert.log" >&2 || true
    rm -rf "$work"
    failed=$((failed + 1))
    continue
  fi

  mapfile -d '' generated < <(find "$work" -maxdepth 1 -type f \( -name 'output.png' -o -name 'output-*.png' \) -print0 | sort -z)
  count="${#generated[@]}"
  if [ "$count" -lt 1 ]; then
    log "ERROR converter produced no PNG: $rel"
    rm -rf "$work"
    failed=$((failed + 1))
    continue
  fi

  new_outputs="$work/new.outputs"
  : > "$new_outputs"

  idx=0
  for gen in "${generated[@]}"; do
    idx=$((idx + 1))
    if [ "$count" -eq 1 ]; then
      dest="$dir/$stem.frameos.png"
    else
      dest="$dir/$stem.frameos-$idx.png"
    fi
    staged="$dir/.${stem}.frameos-import-${key:0:12}-$idx.tmp"
    cp -f "$gen" "$staged"
    mv -f "$staged" "$dest"
    printf '%s\n' "$dest" >> "$new_outputs"
  done

  if [ -f "$outputs_state" ]; then
    while IFS= read -r old_output; do
      [ -n "$old_output" ] || continue
      case "$old_output" in
        "$ASSETS"/*)
          if ! grep -Fxq "$old_output" "$new_outputs"; then
            rm -f -- "$old_output"
          fi
          ;;
      esac
    done < "$outputs_state"
  fi

  mv -f "$new_outputs" "$outputs_state"
  printf '%s\n' "$fingerprint" > "$stamp"
  rm -rf "$work"
  converted=$((converted + 1))
  log "converted: $rel -> $count PNG file(s)"
done < <(find "$ASSETS" -type f \( -iname '*.heic' -o -iname '*.heif' \) -print0)

if [ "$converted" -gt 0 ] || [ "$failed" -gt 0 ]; then
  log "scan complete: converted=$converted skipped=$skipped failed=$failed"
fi

[ "$failed" -eq 0 ]
