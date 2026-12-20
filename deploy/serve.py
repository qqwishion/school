"""Production WSGI listener, reachable only by the local nginx proxy."""
import os

from waitress import serve


def main():
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shag.settings')
    from shag.wsgi import application

    serve(
        application,
        host='127.0.0.1',
        port=8080,
        threads=4,
        connection_limit=100,
        channel_timeout=90,
        max_request_body_size=65 * 1024 * 1024,
        trusted_proxy='127.0.0.1',
        trusted_proxy_headers={'x-forwarded-proto'},
        clear_untrusted_proxy_headers=True,
        expose_tracebacks=False,
        ident='Orbita',
    )


if __name__ == '__main__':
    main()
