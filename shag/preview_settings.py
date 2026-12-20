"""An isolated, temporary HTTPS demo. Normal production settings remain strict."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from .settings import *  # noqa: F403

PREVIEW_DIR = Path(os.environ['ORBITA_PREVIEW_DIR']).resolve()
if not PREVIEW_DIR.is_relative_to((BASE_DIR / 'artifacts').resolve()):
    raise ImproperlyConfigured('Preview data must stay inside the project artifacts directory.')

DEBUG = False
SECRET_KEY = (PREVIEW_DIR / 'secret.key').read_text(encoding='ascii').strip()
if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured('The temporary preview requires a unique secret.')

origin_file = PREVIEW_DIR / 'public-url.txt'
PUBLIC_ORIGIN = origin_file.read_text(encoding='ascii').strip() if origin_file.exists() else ''
origin = urlsplit(PUBLIC_ORIGIN)
if PUBLIC_ORIGIN and (origin.scheme != 'https' or not origin.hostname or origin.netloc != origin.hostname
        or not re.fullmatch(r'[a-z0-9.-]+', origin.hostname) or origin.path not in ('', '/') or origin.query or origin.fragment):
    raise ImproperlyConfigured('Preview origin must be a plain HTTPS hostname.')
ALLOWED_HOSTS = ['127.0.0.1', 'localhost'] + ([origin.hostname] if origin.hostname else [])
CSRF_TRUSTED_ORIGINS = [PUBLIC_ORIGIN.rstrip('/')] if PUBLIC_ORIGIN else []

DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': PREVIEW_DIR / 'database.sqlite3',
    'OPTIONS': {'timeout': 30}}}
MEDIA_ROOT = PREVIEW_DIR / 'media'
STATIC_ROOT = PREVIEW_DIR / 'static'
ROOT_URLCONF = 'shag.preview_urls'
DEMO_MODE = True

# The only origin listener is loopback, served as HTTPS through the tunnel.
# Waitress sets the scheme explicitly; forwarded headers cannot override it.
SECURE_PROXY_SSL_HEADER = None
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_REFERRER_POLICY = 'same-origin'
