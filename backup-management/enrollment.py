"""Render a fixed external backup mount from validated local metadata only.

This module never writes, mounts, formats, probes owner data or enables units.
The reviewed installer must publish these bytes only after device admission.
"""
import hashlib
import re
from zoneinfo import ZoneInfo
import json

UUID=re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")

def render(uuid,partition_bytes,disk_bytes,timezone):
    if not isinstance(uuid,str) or not UUID.fullmatch(uuid):raise ValueError("fixed ext4 UUID required")
    if any(type(v) is not int or v<=0 for v in (partition_bytes,disk_bytes)) or partition_bytes>=disk_bytes:
        raise ValueError("positive external disk metadata required")
    if not isinstance(timezone,str) or not re.fullmatch(r"[A-Za-z0-9_+/-]+",timezone):raise ValueError("IANA timezone required")
    ZoneInfo(timezone)
    unit=("[Unit]\nDescription=Explicitly enrolled Steve backup partition\n"
          "After=local-fs-pre.target\nBefore=umount.target\nConflicts=umount.target\n"
          "JobRunningTimeoutSec=45s\nJobTimeoutSec=60s\n\n[Mount]\n"
          "What=/dev/disk/by-uuid/"+uuid+"\nWhere=/mnt/stevebackup\nType=ext4\n"
          "Options=rw,nodev,nosuid,noexec\nTimeoutSec=30s\n").encode()
    record={"schema":1,"uuid":uuid,"partitionBytes":partition_bytes,"diskBytes":disk_bytes,
            "mountUnitSha256":hashlib.sha256(unit).hexdigest()}
    # A timer drop-in carries the local time zone, never the public image default.
    timer=("[Timer]\nOnCalendar=\nOnCalendar=*-*-* 03:15:00 "+timezone+"\n").encode()
    return {"mount":unit,"enrollment":(json.dumps(record,sort_keys=True)+"\n").encode(),"timer":timer}
