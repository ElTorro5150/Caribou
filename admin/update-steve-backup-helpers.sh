#!/bin/sh
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
[ "$(id -u)" = 0 ] || exit 1
systemctl is-active --quiet steve-backup.timer
! systemctl is-active --quiet steve-backup.service
[ ! -e /usr/local/libexec/steve-backup-helpers.py ] && [ ! -L /usr/local/libexec/steve-backup-helpers.py ]
[ ! -e /etc/systemd/system/steve-backup-helpers.service ] && [ ! -L /etc/systemd/system/steve-backup-helpers.service ]
[ ! -e /var/lib/steve-backup-helpers ] && [ ! -L /var/lib/steve-backup-helpers ]
[ "$(stat -c %U /srv/frameos/steve5150/backups)" = sonic ]
[ "$(stat -c %a /srv/frameos/steve5150/backups)" = 700 ]
cat <<'BASELINE' | sha256sum -c -
56054abf54ca23510f7f7cbc75590ab43f4a2d5b2547117f9f7906bcbfbe1cbc  /usr/local/libexec/steve-backup.py
dff749d817df3a6c1192d21836dff7760fde16202339701a4a764bbbe4106676  /etc/systemd/system/steve-backup.service
BASELINE
BACKUP_REPAIR=$(mktemp -d /root/steve-backup-repair.XXXXXX)
for file in steve-backup.py steve-backup-helpers.py steve-backup.service steve-backup-helpers.service; do
 install -o root -g root -m 0600 "/srv/frameos/tools/steve-backup-repair/$file" "$BACKUP_REPAIR/$file"
done
cd "$BACKUP_REPAIR"
cat <<'HASHES' | sha256sum -c -
a1838136a1d60139919c5600fad556d9e090de4845813f10a11a9c1f6ebd5444  steve-backup.py
95bfe7c5185cea96c59e403319c9135a08c33a64945802eafc0cd8f641427392  steve-backup-helpers.py
6eb21729630cdb339e8b4434f8e7348f50999a7e6ea4e93bcebd2df113bdfa06  steve-backup.service
9cc75f3c7a91d53dca455b34e0a28eb06083820e12861d607ca511d8dbe71e86  steve-backup-helpers.service
HASHES
python3 -m py_compile steve-backup.py steve-backup-helpers.py
systemd-analyze verify steve-backup.service steve-backup-helpers.service
cp -p /usr/local/libexec/steve-backup.py previous.py
cp -p /etc/systemd/system/steve-backup.service previous.service
cat > restore.sh <<'RESTORE'
#!/bin/sh
set -eu
cd "$(dirname "$0")"
systemctl stop steve-backup.timer steve-backup.service steve-backup-helpers.service || true
install -o root -g root -m 0644 previous.py /usr/local/libexec/steve-backup.py
install -o root -g root -m 0644 previous.service /etc/systemd/system/steve-backup.service
rm -f /usr/local/libexec/steve-backup-helpers.py /etc/systemd/system/steve-backup-helpers.service
systemctl daemon-reload
systemctl start steve-backup.timer
RESTORE
chmod 0700 restore.sh
rollback() {
 result=$?
 trap - EXIT HUP INT TERM
 if [ "$result" -ne 0 ]; then sh "$BACKUP_REPAIR/restore.sh" || true; fi
 exit "$result"
}
trap rollback EXIT
trap 'exit 1' HUP INT TERM
systemctl stop steve-backup.timer
install -d -o root -g sonic -m 0750 /var/lib/steve-backup-helpers
for file in steve-backup.py steve-backup-helpers.py; do install -o root -g root -m 0644 "$file" "/usr/local/libexec/$file"; done
for file in steve-backup.service steve-backup-helpers.service; do install -o root -g root -m 0644 "$file" "/etc/systemd/system/$file"; done
systemctl daemon-reload
systemctl start steve-backup.service
[ "$(systemctl show steve-backup.service -p Result --value)" = success ]
NEWEST=$(runuser -u sonic -- python3 -c 'from pathlib import Path; print(max(Path("/srv/frameos/steve5150/backups").glob("steve-*.tar"),key=lambda p:p.stat().st_mtime))')
runuser -u sonic -- /usr/bin/python3 -I -B /usr/local/libexec/steve-backup.py verify --archive "$NEWEST"
[ "$(stat -c %U "$NEWEST")" = sonic ]
[ "$(stat -c %a "$NEWEST")" = 600 ]
systemctl start steve-backup.timer
systemctl is-active --quiet steve-backup.timer
trap - EXIT HUP INT TERM
echo 'PASS: fresh private backup verified as sonic; nightly timer retained; root helper permissions unchanged.'
echo "Restore with: sudo sh $BACKUP_REPAIR/restore.sh"
