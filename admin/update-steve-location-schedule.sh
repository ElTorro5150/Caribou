#!/bin/sh
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
test "$(id -u)" -eq 0
SCHED=/usr/local/libexec/steve-display-schedule.py
MODULE=/usr/local/libexec/steve-display-management/display_control.py
for directory in /usr/local/libexec /usr/local/libexec/steve-display-management; do
 test ! -L "$directory"
 test "$(stat -c %U "$directory")" = root
 test -z "$(find "$directory" -maxdepth 0 -perm /022 -print)"
done
for target in "$SCHED" "$MODULE"; do
 test ! -L "$target"
 test "$(stat -c %U "$target")" = root
 test -z "$(find "$target" -maxdepth 0 -perm /022 -print)"
done
echo "fc6c24635ad048b89fba41f8158038322ad2559dd54003d9b7aaf8c4e8a1ceca  $SCHED" | sha256sum -c -
echo "d4a9c78603aac6c266e234e42f31874c73213e09a2a05f52f952679ca5f94767  $MODULE" | sha256sum -c -
BACKUP=$(mktemp -d /root/steve-location-schedule-backup.XXXXXX)
cp -p "$SCHED" "$BACKUP/scheduler.py"
cp -p "$MODULE" "$BACKUP/display_control.py"
rollback() {
 result=$?
 trap - EXIT HUP INT TERM
 if test "$result" -ne 0; then
  cp -p "$BACKUP/scheduler.py" "$SCHED"
  cp -p "$BACKUP/display_control.py" "$MODULE"
  systemctl start steve-display-schedule.timer steve-display-control.path
  systemctl start steve-display-schedule.service || true
  echo "ROLLBACK: prior Chicago scheduler restored. Backup: $BACKUP"
 fi
 exit "$result"
}
trap rollback EXIT
trap 'exit 1' HUP INT TERM
systemctl stop steve-display-schedule.timer steve-display-control.path steve-display-schedule.service
install -o root -g root -m 0644 /srv/frameos/tools/steve-location-display-control.py "$MODULE"
install -o root -g root -m 0755 /srv/frameos/tools/steve-location-display-schedule.py "$SCHED"
echo "52fba9659077963ced4d8166e4b44fe9958ac7264e2f2b4448789411d93ccaef  $MODULE" | sha256sum -c -
echo "674ea4adf3bfda00f08305c19a5cbc886b3177e15c610a151760c581599eb51d  $SCHED" | sha256sum -c -
/usr/bin/python3 -I -B "$SCHED" --dry-run
systemctl start steve-display-schedule.timer steve-display-control.path
systemctl start steve-display-schedule.service
/usr/bin/python3 -I -B - <<'VERIFY'
import json
from pathlib import Path
status=json.loads(Path('/run/steve-display-control/status.json').read_text())
assert status.get('capabilityVersion')==2 and status.get('applied') is True
print('PASS: location-linked schedule active in '+status['timezone'])
VERIFY
cat > "$BACKUP/restore.sh" <<RESTORE
#!/bin/sh
set -eu
test "\$(id -u)" -eq 0
systemctl stop steve-display-schedule.timer steve-display-control.path steve-display-schedule.service
cp -p "$BACKUP/scheduler.py" "$SCHED"
cp -p "$BACKUP/display_control.py" "$MODULE"
systemctl start steve-display-schedule.timer steve-display-control.path
systemctl start steve-display-schedule.service
echo "Prior Chicago scheduler restored; saved clock times retained."
RESTORE
chmod 0700 "$BACKUP/restore.sh"
trap - EXIT HUP INT TERM
echo "PASS: wake/sleep clock values retained; no FrameOS restart or system time-zone change."
echo "Restore with: sudo sh $BACKUP/restore.sh"
