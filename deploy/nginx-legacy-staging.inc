# Staging-only legacy UID feeds. Do not point production /static or
# /api/calendar here until the three-client shadow passes.
location = /almanac-legacy {
    return 301 /almanac-legacy/;
}
location ^~ /almanac-legacy/ {
    root /var/www;
    index index.html;
    default_type text/calendar;
    charset utf-8;
    charset_types text/html text/calendar text/plain text/xml application/xml application/json;
    try_files $uri $uri/ =404;
    add_header Cache-Control "no-store";
    add_header X-Robots-Tag "noindex, nofollow";
    add_header Strict-Transport-Security "max-age=31536000" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
}
