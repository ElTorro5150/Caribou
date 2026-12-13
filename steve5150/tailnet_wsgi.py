"""Owner-configured remote origin; local SSMP and local passkeys are unchanged."""
from pathlib import Path
from .app import create_app
from .remote_support import load_configuration

app = create_app({**load_configuration(Path('/var/lib/steve-tailnet-public/remote.json')), 'REMOTE_PANEL': True})
