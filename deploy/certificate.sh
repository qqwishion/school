#!/usr/bin/env bash
# Retry initial issuance while DNS is propagating. Future renewals use certbot.timer.
set -euo pipefail
exec 9>/run/orbita-certificate.lock
flock -n 9 || exit 0
certificate=/etc/letsencrypt/live/verubed.ru/fullchain.pem
if [[ ! -s "$certificate" ]]; then
    python3 - <<'PY'
import socket
expected = {'31.44.4.81'}
for host in ('verubed.ru', 'www.verubed.ru'):
    addresses = {item[4][0] for item in socket.getaddrinfo(host, 80, type=socket.SOCK_STREAM)}
    if not addresses or addresses - expected:
        print(f'DNS for {host} does not point exclusively at the application server yet.')
        raise SystemExit(1)
PY
    certbot certonly --webroot -w /var/www/letsencrypt \
        --cert-name verubed.ru -d verubed.ru -d www.verubed.ru \
        --non-interactive --agree-tos --register-unsafely-without-email
fi
install -m 644 /srv/orbita/current/deploy/nginx-https.conf /etc/nginx/sites-available/orbita
nginx -t
systemctl reload nginx
systemctl enable --now certbot.timer
systemctl disable --now orbita-certificate.timer
printf '%s\n' 'HTTPS enabled for verubed.ru and www.verubed.ru.'
