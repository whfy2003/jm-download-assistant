"""Explicit route registry. Feature modules import app from config, never from here."""
from .config import app
from . import access, about, details, downloads, files, jobs, online, pages, reader, records, settings_api
from .startup import main

__all__ = ['app', 'main']
