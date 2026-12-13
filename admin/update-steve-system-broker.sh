#!/bin/sh
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
test "$(id -u)" -eq 0
BROKER=/usr/local/libexec/steve-system-broker.py
HELPER=/usr/local/libexec/steve-system-control.py
RULE=/etc/sudoers.d/steve-system-control
MARKER=/etc/steve-system-control.json
SOCKET_UNIT=/etc/systemd/system/steve-system-control.socket
SERVICE_UNIT=/etc/systemd/system/steve-system-control@.service
for directory in /usr/local/libexec /etc /etc/systemd/system /etc/sudoers.d; do
 test ! -L "$directory"
 test "$(stat -c %U "$directory")" = root
 test -z "$(find "$directory" -maxdepth 0 -perm /022 -print)"
done
for target in "$HELPER" "$MARKER" "$RULE"; do
 test ! -L "$target"
 test "$(stat -c %U "$target")" = root
 test -z "$(find "$target" -maxdepth 0 -perm /022 -print)"
done
test "$(stat -c %U /var/lib/steve-system-control)" = root
test "$(stat -c %a /var/lib/steve-system-control)" = 700
test ! -L /var/lib/steve-system-control
test -x /usr/sbin/runuser
test -x /usr/bin/setpriv
echo "cb9d85cb027d4a133fb31860b2c0d8757e6ac166f7fd07521b070daaadbb3521  $HELPER" | sha256sum -c -
echo "9541e14964d3ec01bc44bc21d39b1903f42bdaa9ad4993085a322c3b2df74c60  $RULE" | sha256sum -c -
for target in "$BROKER" "$SOCKET_UNIT" "$SERVICE_UNIT" /run/steve-system-control.sock; do
 if test -e "$target" || test -L "$target"; then
  echo "STOP: existing target needs review: $target"; exit 1
 fi
done
BACKUP=$(mktemp -d /root/steve-system-broker-update.XXXXXX)
cp -p "$MARKER" "$BACKUP/marker.json"
cp -p "$RULE" "$BACKUP/sudoers"
rollback() {
 code=$?
 trap - EXIT HUP INT TERM
 if test "$code" -ne 0; then
  systemctl disable --now steve-system-control.socket || true
  rm -f "$BROKER" "$SOCKET_UNIT" "$SERVICE_UNIT"
  cp -p "$BACKUP/marker.json" "$MARKER"
  cp -p "$BACKUP/sudoers" "$RULE"
  systemctl daemon-reload
  echo "ROLLBACK: restored prior helper configuration."
 fi
 exit "$code"
}
trap rollback EXIT
trap 'exit 1' HUP INT TERM
install -o root -g root -m 0644 /srv/frameos/tools/steve-system-broker.py "$BROKER"
echo "509d8e657d758ae04b6796e961fd456be5a04f6f069ee3f24c69c8786bf49197  $BROKER" | sha256sum -c -
cat > "$SOCKET_UNIT" <<'SOCKET_DEFINITION'
[Unit]
Description=Steve fixed system-action socket
[Socket]
ListenStream=/run/steve-system-control.sock
SocketUser=root
SocketGroup=sonic
SocketMode=0660
Accept=yes
MaxConnections=8
Backlog=8
RemoveOnStop=yes
[Install]
WantedBy=sockets.target
SOCKET_DEFINITION
cat > "$SERVICE_UNIT" <<'SERVICE_DEFINITION'
[Unit]
Description=Steve confirmed system action
[Service]
Type=exec
User=root
Group=root
ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/steve-system-broker.py
StandardInput=socket
StandardOutput=socket
StandardError=journal
TimeoutStartSec=30
RuntimeMaxSec=30
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_UNIX
RestrictSUIDSGID=yes
CapabilityBoundingSet=
ReadWritePaths=/var/lib/steve-system-control
SERVICE_DEFINITION
chown root:root "$SOCKET_UNIT" "$SERVICE_UNIT"
chmod 0644 "$SOCKET_UNIT" "$SERVICE_UNIT"
systemd-analyze verify "$SOCKET_UNIT" "$SERVICE_UNIT"
systemctl daemon-reload
systemctl enable --now steve-system-control.socket
/usr/sbin/runuser -u sonic -- /usr/bin/setpriv --no-new-privs /usr/bin/python3 -I -B - <<'PROBE'
import ctypes,json,socket
from pathlib import Path
assert ctypes.CDLL(None).prctl(39,0,0,0,0)==1
with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
 s.settimeout(10)
 s.connect('/run/steve-system-control.sock')
 s.sendall(b'{"probe":true}\n')
 response=json.loads(s.recv(4096))
 assert response=={'ok':True,'probe':True}
print('PASS: hardened client reached root service; no power action ran.')
PROBE
rm -f "$RULE"
/usr/sbin/visudo -c
printf '%s\n' '{"version":2,"transport":"unix-socket","helperSha256":"cb9d85cb027d4a133fb31860b2c0d8757e6ac166f7fd07521b070daaadbb3521","brokerSha256":"509d8e657d758ae04b6796e961fd456be5a04f6f069ee3f24c69c8786bf49197"}' > "$BACKUP/new-marker.json"
install -o root -g root -m 0644 "$BACKUP/new-marker.json" "$MARKER"
cat > "$BACKUP/disable.sh" <<'DISABLE'
#!/bin/sh
set -eu
test "$(id -u)" -eq 0
rm -f /etc/steve-system-control.json
systemctl disable --now steve-system-control.socket
echo "Power controls disabled; root helper and audit state retained."
DISABLE
chmod 0700 "$BACKUP/disable.sh"
trap - EXIT HUP INT TERM
echo "PASS: socket power bridge active; uploader security unchanged; old power sudo rule removed."
echo "Disable with: sudo sh $BACKUP/disable.sh"
