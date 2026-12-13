#!/bin/sh
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
test "$(id -u)" -eq 0 || { echo "Run with sudo."; exit 1; }
HELPER=/usr/local/libexec/steve-system-control.py
RULE=/etc/sudoers.d/steve-system-control
MARKER=/etc/steve-system-control.json
STATE=/var/lib/steve-system-control
for directory in /usr/local /usr/local/libexec /etc /etc/sudoers.d /var/lib; do
 test ! -L "$directory"
 test "$(stat -c %U "$directory")" = root
 test -z "$(find "$directory" -maxdepth 0 -perm /022 -print)"
done
for executable in /usr/bin/python3 /usr/bin/systemctl /usr/sbin/visudo; do
 target=$(readlink -f "$executable")
 test "$(stat -c %U "$target")" = root
 test -z "$(find "$target" -maxdepth 0 -perm /022 -print)"
done
for target in "$HELPER" "$RULE" "$MARKER" "$STATE"; do
 if test -e "$target" || test -L "$target"; then
  echo "STOP: existing target needs review: $target"; exit 1
 fi
done
BACKUP=$(mktemp -d /root/steve-system-control-install.XXXXXX)
cleanup() {
 code=$?
 trap - EXIT HUP INT TERM
 if test "$code" -ne 0; then
  rm -f "$MARKER" "$RULE" "$HELPER"
  rmdir "$STATE" 2>/dev/null || true
  echo "ROLLBACK: system controls disabled; existing services were not restarted."
 fi
 exit "$code"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
install -o root -g root -m 0644 /srv/frameos/tools/steve-system-control-root.py "$HELPER"
echo "cb9d85cb027d4a133fb31860b2c0d8757e6ac166f7fd07521b070daaadbb3521  $HELPER" | sha256sum -c -
install -d -o root -g root -m 0700 "$STATE"
cat > "$BACKUP/sudoers" <<'POLICY'
sonic ALL=(root) NOPASSWD: /usr/bin/python3 -I -B /usr/local/libexec/steve-system-control.py restart-frameos, /usr/bin/python3 -I -B /usr/local/libexec/steve-system-control.py reboot, /usr/bin/python3 -I -B /usr/local/libexec/steve-system-control.py shutdown
POLICY
chmod 0440 "$BACKUP/sudoers"
/usr/sbin/visudo -cf "$BACKUP/sudoers"
for action in restart-frameos reboot shutdown; do
 /usr/bin/python3 -I -B "$HELPER" "$action" --dry-run
done
cat > "$BACKUP/disable.sh" <<'DISABLE'
#!/bin/sh
set -eu
test "$(id -u)" -eq 0
if test -e /etc/sudoers.d/steve-system-control; then
 echo "9541e14964d3ec01bc44bc21d39b1903f42bdaa9ad4993085a322c3b2df74c60  /etc/sudoers.d/steve-system-control" | sha256sum -c -
fi
rm -f /etc/steve-system-control.json /etc/sudoers.d/steve-system-control
/usr/sbin/visudo -c
echo "System controls disabled. Helper and root audit state retained."
DISABLE
chmod 0700 "$BACKUP/disable.sh"
install -o root -g root -m 0440 "$BACKUP/sudoers" "$RULE"
/usr/sbin/visudo -c
printf '%s\n' '{"version":1,"helperSha256":"cb9d85cb027d4a133fb31860b2c0d8757e6ac166f7fd07521b070daaadbb3521"}' > "$BACKUP/marker.json"
install -o root -g root -m 0644 "$BACKUP/marker.json" "$MARKER"
trap - EXIT HUP INT TERM
echo "PASS: three fixed system actions installed; no action was executed."
echo "Disable with: sudo sh $BACKUP/disable.sh"
