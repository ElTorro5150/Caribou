#!/bin/sh
set -eu
root=$1
chroot "$root" useradd -m -G sudo -s /bin/bash steve
chroot "$root" passwd -l root
echo steveos > "$root/etc/hostname"
install -d "$root/etc/systemd/network" "$root/etc/ssh/sshd_config.d"
cat > "$root/etc/systemd/network/20-wired.network" <<'EOF'
[Match]
Name=en* eth*
[Network]
DHCP=yes
EOF
cat > "$root/etc/ssh/sshd_config.d/20-steveos.conf" <<'EOF'
PermitRootLogin no
PasswordAuthentication yes
AllowUsers steve
EOF
cat > "$root/usr/local/sbin/steveos-owner-setup" <<'EOF'
#!/bin/sh
set -eu
if test -f /var/lib/steveos/owner-ready; then exit 0; fi
echo 'SteveOS first boot. Set a password for the steve account.'
until passwd steve; do
    echo 'Password setup did not complete. Try again.'
    sleep 2
done
install -d -m 0755 /var/lib/steveos
touch /var/lib/steveos/owner-ready
echo 'Password saved. Press Ctrl+Alt+F2 and log in as steve.'
EOF
chmod 0755 "$root/usr/local/sbin/steveos-owner-setup"
cat > "$root/etc/systemd/system/steveos-owner-setup.service" <<'EOF'
[Unit]
Description=Set the SteveOS owner password
ConditionPathExists=!/var/lib/steveos/owner-ready
After=systemd-user-sessions.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/steveos-owner-setup
StandardInput=tty-force
StandardOutput=tty
StandardError=tty
TTYPath=/dev/tty3
[Install]
WantedBy=multi-user.target
EOF
install -d "$root/etc/systemd/system/ssh.service.d"
cat > "$root/etc/systemd/system/ssh.service.d/20-host-keys.conf" <<'EOF'
[Service]
ExecStartPre=
ExecStartPre=/usr/bin/ssh-keygen -A
ExecStartPre=/usr/sbin/sshd -t
EOF
systemctl --root="$root" mask getty@tty3.service
systemctl --root="$root" enable steveos-owner-setup.service systemd-networkd.service ssh.service
find "$root/etc/ssh" -maxdepth 1 -type f -name 'ssh_host_*' -delete
: > "$root/etc/machine-id"
if [ -f "$root/var/lib/dbus/machine-id" ] && [ ! -L "$root/var/lib/dbus/machine-id" ]; then
    rm -- "$root/var/lib/dbus/machine-id"
fi
rm -f -- "$root/var/lib/systemd/random-seed"
