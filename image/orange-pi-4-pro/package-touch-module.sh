#!/bin/sh
set -eu
[ "$#" -eq 2 ] || { echo "Usage: $0 VERIFIED_MODULE OUTPUT_DEB" >&2; exit 2; }
module=$(realpath -e "$1")
output=$2
release=6.6.98-sun60iw2
test ! -e "$output"
printf '%s  %s\n' d057597b03d504f04bee8cd40f4b40bf1e4bf20cac016ed7fe8075c328085249 "$module" | sha256sum -c -
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
chmod 0755 "$stage"
install -d "$stage/DEBIAN" "$stage/lib/modules/$release/updates/steveos"
install -m 0644 "$module" "$stage/lib/modules/$release/updates/steveos/hid-multitouch.ko"
cat > "$stage/DEBIAN/control" <<'EOF'
Package: steveos-orange-pi-touch
Version: 1.0-1
Architecture: arm64
Maintainer: SteveOS Project
Depends: kmod
Description: Mimo touchscreen driver for Orange Pi 4 Pro Bookworm 1.0.8
 Installs the verified HID multitouch module for Linux 6.6.98-sun60iw2.
EOF
cat > "$stage/DEBIAN/preinst" <<'EOF'
#!/bin/sh
set -eu
if [ "$(uname -rm)" != '6.6.98-sun60iw2 aarch64' ] ||
    ! sha256sum -c --status <<'HASHES'
32cc4db5491a37154a582629c45bbc75a2beff2418ad8ede109bfc7aabd33950  /boot/uImage
496b843f53923a4d623ced063ac1ec32f925cb9f9a474526094b1496cf6f37e7  /boot/config-6.6.98-sun60iw2
HASHES
then
    echo 'SteveOS touch package requires the verified Orange Pi Bookworm 1.0.8 kernel.' >&2
    exit 1
fi
EOF
cat > "$stage/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -eu
if [ "$1" = configure ]; then depmod -a 6.6.98-sun60iw2; fi
EOF
cat > "$stage/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -eu
if [ "$1" = remove ] && [ -d /lib/modules/6.6.98-sun60iw2 ] && command -v depmod >/dev/null; then
    depmod -a 6.6.98-sun60iw2
fi
EOF
chmod 0755 "$stage/DEBIAN/preinst" "$stage/DEBIAN/postinst" "$stage/DEBIAN/postrm"
dpkg-deb --root-owner-group --build "$stage" "$output"
