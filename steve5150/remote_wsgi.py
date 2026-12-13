"""Separate remote listener. Local SSMP uses wsgi.py and its existing origin."""
from .app import create_app
from .remote_support import load_configuration

app = create_app(load_configuration())
