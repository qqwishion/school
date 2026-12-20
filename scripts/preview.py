"""Prepare or serve a standalone demo without exposing the working database.

Usage: .venv/Scripts/python.exe scripts/preview.py prepare
       .venv/Scripts/python.exe scripts/preview.py serve
Set artifacts/public-preview/public-url.txt to the actual HTTPS tunnel origin.
"""
import argparse
import os
import secrets
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def configure():
    preview_dir = PROJECT_ROOT / 'artifacts' / 'public-preview'
    preview_dir.mkdir(parents=True, exist_ok=True)
    key = preview_dir / 'secret.key'
    if not key.exists():
        key.write_text(secrets.token_urlsafe(64), encoding='ascii')
    os.environ['ORBITA_PREVIEW_DIR'] = str(preview_dir)
    # Import the shared configuration in local mode, then apply preview_settings.
    # This does not weaken the production PostgreSQL requirement in settings.py.
    os.environ['DEBUG'] = '1'
    os.environ.pop('DATABASE_URL', None)
    os.environ['DJANGO_SETTINGS_MODULE'] = 'shag.preview_settings'
    return preview_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'serve'])
    parser.add_argument('--port', type=int, default=8085)
    args = parser.parse_args()
    configure()
    import django
    django.setup()
    from django.conf import settings
    if args.action == 'prepare':
        from django.core.management import call_command
        from django.db import connection
        call_command('migrate', interactive=False)
        with connection.cursor() as cursor:
            cursor.execute('PRAGMA journal_mode=WAL')
        call_command('seed_demo')
        call_command('seed_preview')
        call_command('collectstatic', interactive=False, verbosity=0)
        call_command('check')
        print('Isolated preview prepared; working data was not used.')
    else:
        if not settings.PUBLIC_ORIGIN:
            parser.error('Write the actual HTTPS origin to artifacts/public-preview/public-url.txt first.')
        from django.core.wsgi import get_wsgi_application
        from waitress import serve
        print(f'Preview ready on loopback port {args.port}. DEBUG is off.', flush=True)
        serve(get_wsgi_application(), host='127.0.0.1', port=args.port, url_scheme='https',
            threads=4, max_request_body_size=65 * 1024 * 1024,
            expose_tracebacks=False, clear_untrusted_proxy_headers=True, channel_timeout=90)


if __name__ == '__main__':
    main()
