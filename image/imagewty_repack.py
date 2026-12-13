"""Bounded v3 IMAGEWTY repacker; no device access or executable invocation.
Replacements use directory indices, preserving duplicate-named entries.
"""
import struct
from imagewty_inventory import inventory
LIMIT=0xffffffff

def align(value,boundary):return (value+boundary-1)//boundary*boundary

def copy_exact(source,destination,size):
    while size:
        data=source.read(min(1024**2,size))
        if not data:raise ValueError('Truncated input payload')
        destination.write(data);size-=len(data)

def padding(source,destination,old_start,old_end,new_count):
    old_count=old_end-old_start
    if old_count<0 or old_count>1024**2 or new_count<0 or new_count>1024**2:raise ValueError('Unexpected padding range')
    source.seek(old_start);data=source.read(old_count)
    if len(data)!=old_count:raise ValueError('Truncated padding')
    if old_count==new_count:destination.write(data)
    elif not data:destination.write(b'\0'*new_count)
    elif len(set(data))==1:destination.write(data[:1]*new_count)
    else:raise ValueError('Opaque padding cannot safely change length')

def repack(source,image_size,destination,replacements=None):
    replacements=replacements or {}
    entries=inventory(source,image_size)
    if any(not isinstance(index,int) or not 0<=index<len(entries) for index in replacements):raise ValueError('Unknown replacement index')
    header_size=1024*(len(entries)+1)
    source.seek(0);headers=bytearray(source.read(header_size))
    cursor=header_size;layout=[]
    for entry in entries:
        offset=align(cursor,1024)
        if entry.index in replacements:
            stream,size=replacements[entry.index]
            if not isinstance(size,int) or size<0:raise ValueError('Invalid replacement length')
            stored=align(size,16)
        else:stream=None;size=entry.size;stored=entry.stored_size
        cursor=offset+stored
        if cursor>LIMIT:raise ValueError('Container exceeds reviewed 32-bit format')
        struct.pack_into('<QQQ',headers,1024*(entry.index+1)+292,stored,size,offset)
        layout.append((entry,stream,size,stored,offset))
    total=align(cursor,1024)
    if total>LIMIT:raise ValueError('Container exceeds reviewed 32-bit format')
    struct.pack_into('<I',headers,24,total)
    destination.seek(0);destination.truncate(0);destination.write(headers)
    old_cursor=header_size
    for entry,stream,size,stored,offset in layout:
        padding(source,destination,old_cursor,entry.offset,offset-destination.tell())
        if stream is None:
            source.seek(entry.offset);copy_exact(source,destination,stored)
        else:
            stream.seek(0);copy_exact(stream,destination,size)
            padding(source,destination,entry.offset+entry.size,
                    entry.offset+entry.stored_size,stored-size)
        old_cursor=entry.offset+entry.stored_size
    padding(source,destination,old_cursor,image_size,total-destination.tell());destination.flush()
    destination.seek(0);inventory(destination,total)
    return total
