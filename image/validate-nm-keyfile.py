#!/usr/bin/env python3
"""Read-only synthetic integration test using libnm; never contacts a daemon."""
import json
import uuid
import gi
gi.require_version('NM', '1.0')
from gi.repository import GLib, NM
from bootstrap_config import parse, keyfile
from test_bootstrap_config import PrivateSetupValidation

cases = (
    ('Synthetic Wi-Fi', 'synthetic-passphrase', False),
    ('12; caf\u00e9', ' a\\secret ', True),
    ('49;50;', 'hash#equals=value', False),
    ('\u5bb6\u5ead', 'a'*64, True),
)
for ssid, phrase, hidden in cases:
    value = PrivateSetupValidation().fixture()
    value['wifi'] = {'ssid':ssid, 'passphrase':phrase, 'hidden':hidden}
    setup = parse(json.dumps(value).encode())
    data = keyfile(setup, str(uuid.uuid4()))
    document = GLib.KeyFile.new()
    document.load_from_data(data, len(data.encode()), GLib.KeyFileFlags.NONE)
    connection = NM.keyfile_read(document, '/', NM.KeyfileHandlerFlags.NONE)
    assert connection.verify()
    wireless = connection.get_setting_wireless()
    assert wireless.get_ssid().get_data() == ssid.encode('utf-8')
    assert wireless.get_hidden() == hidden
    assert connection.get_setting_wireless_security().get_psk() == phrase
print('PASS: 4 synthetic Wi-Fi profiles verified and round-tripped by libnm; no settings applied')
