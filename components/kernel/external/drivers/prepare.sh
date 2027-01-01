#!/bin/bash
set -euo pipefail
cat >Makefile <<'MK'
obj-m := hid-multitouch.o tun.o
CFLAGS_tun.o := -DCONFIG_TUN_MODULE=1
MK
test -f tun.upstream || cp tun.c tun.upstream
cp tun.upstream tun.c
test -f hid-multitouch.upstream || cp hid-multitouch.c hid-multitouch.upstream
cp hid-multitouch.upstream hid-multitouch.c
echo "351f3951da669375fb41edf7b859cfcef4ab5b6dc4863b74f02d21fc7012b236  hid-multitouch.c" | sha256sum -c -
echo "b5f26a4cad9f1e773694d10702295a060bf01961ce3c58c9dbbcd5d0789479f4  hid-ids.h" | sha256sum -c -
echo "7d9cc346e622ba475f59a8c9e6caaf4dd264940aeceac2edc52b362067e16b94  tun.c" | sha256sum -c -

echo "ac71358454778c8777e60c1e4e277880b48fcf0bdf531982540949dc315dd461  ptr_ring.h" | sha256sum -c -
echo "fc41866b762831ee161f3d5f28126438bd4c00daaef9cfe5eefa4d94a1b4670c  $k/include/linux/ptr_ring.h" | sha256sum -c -
echo "73ea33876ce16e8def341bc83eabaa25e6bcd0761f09175059cfe801ab80b002  $k/include/linux/hid.h" | sha256sum -c -
python3 -I -B - <<'PY'
import pathlib
p=pathlib.Path('hid-multitouch.c')
data=p.read_bytes().replace(b'if (report->id != buf[0]) {', b'if (!size || ret != size || report->id >= HID_MAX_IDS ||\n\t\t    !!report->id != !!hdev->report_enum[HID_FEATURE_REPORT].numbered ||\n\t\t    hdev->report_enum[HID_FEATURE_REPORT].report_id_hash[report->id] != report ||\n\t\t    report->id != buf[0]) {')
data=data.replace(b'size, size, 0);',b'size, 0);')
data=data.replace(b'/* The report ID in the request and the response should match */',b'/* The board core lacks the buffer length argument. Accept only a complete\n\t\t * response for exactly this report, with the same numbered layout.\n\t\t */')
p.write_bytes(data)
from pathlib import Path
source = Path('tun.c')
upstream = Path('ptr_ring.h').read_bytes()
start = upstream.index(b'static inline int ptr_ring_resize_multiple_bh(')
end = upstream.index(b'\n}', start) + 2
helper = upstream[start:end]
anchor = b'#include <linux/proc_fs.h>\n'
credit = b'\n/* Linux v6.6.166 include/linux/ptr_ring.h (GPL-2.0-or-later),\n * Copyright (C) 2016 Red Hat, Inc. Retain the board header for other users. */\n'
source.write_bytes(source.read_bytes().replace(anchor, anchor + credit + helper + b'\n'))
PY
echo "1cc116c04dd904192be60bf353dce11d544677cd800275d8ce3b273b63cb0c55  tun.c" | sha256sum -c -
echo "5fd5aa2dc30d3f84bca43f3c36298388a16cd500ecb94228245616f10325ff81  hid-multitouch.c" | sha256sum -c -
