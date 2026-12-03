# Server test deployment (2026-12-03)

Live test URL: **https://snookerapis.arkady14.fun/almanac/**

This is a *static path* on the existing `snookerapis.arkady14.fun` vhost. It does
not touch the API process, database, or `/api` proxy. The production API was
verified 200 + byte-identical before/after the nginx reload.

## Server paths

| Item | Path |
| --- | --- |
| Static root | `/var/www/snooker-almanac` |
| Nginx alias | `/var/www/almanac -> /var/www/snooker-almanac` |
| Nginx include | `/etc/nginx/conf.d/snooker-almanac.inc` |
| Nginx backup | `/etc/nginx/nginx.conf.bak-20261203234059` |
| Include backup | `/etc/nginx/conf.d/snooker-almanac.inc.bak-20261203234305` |

## Build + upload

```bash
python -m almanac.cli build --db data/prod.db --out dist-deploy \
  --base-url https://snookerapis.arkady14.fun/almanac
(cd dist-deploy && zip -qr /tmp/snooker-almanac-deploy.zip .)
# upload via the controlled server tool, extract, then:
chmod -R a+rX /var/www/snooker-almanac
```

A `600` mode on uploaded HTML makes `/assets/*` 403; always apply `chmod -R a+rX`.

## Nginx (already applied)

```nginx
# inside the existing 443 server_name snookerapis.arkady14.fun block
include /etc/nginx/conf.d/snooker-almanac.inc;
```

The include defines `/almanac` redirect, `/almanac/` static root, `/almanac/ics/`
as `text/calendar`, cache headers, security headers, and the custom 404.

Validate + reload:

```bash
nginx -t && systemctl reload nginx
```

## Rollback

```bash
cp -a /etc/nginx/nginx.conf.bak-20261203234059 /etc/nginx/nginx.conf
rm -f /etc/nginx/conf.d/snooker-almanac.inc
nginx -t && systemctl reload nginx
# static files can stay; remove the symlink/dir only after review:
rm -f /var/www/almanac
```

## Verification

```bash
curl -sS -o /dev/null -w '%{http_code}\n' https://snookerapis.arkady14.fun/almanac/
curl -sS -o /dev/null -w '%{http_code} %{content_type}\n' https://snookerapis.arkady14.fun/almanac/assets/style.css
curl -sS -o /dev/null -w '%{http_code} %{content_type}\n' https://snookerapis.arkady14.fun/almanac/ics/event-uk-championship-2026.ics
curl -sS -o /dev/null -w '%{http_code}\n' 'https://snookerapis.arkady14.fun/api/players?limit=1'
```

Crawl result: 80 pages, 0 broken internal links, 48 HTML, 30 ICS, 1 CSS, 1 SVG;
gzip index ~18.9 KB.
