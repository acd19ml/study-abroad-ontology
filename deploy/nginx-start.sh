#!/bin/sh
# 还没有证书时先用自签的，让 80 端口能完成签发；之后定时换上新证书。
set -eu
envsubst '${DOMAIN}' < /etc/nginx/semantic.conf.template > /etc/nginx/conf.d/default.conf
mkdir -p /etc/nginx/cert
use() {
  if [ -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
    cp -L "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" "/etc/letsencrypt/live/$DOMAIN/privkey.pem" /etc/nginx/cert/
  elif [ ! -f /etc/nginx/cert/fullchain.pem ]; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=$DOMAIN" -keyout /etc/nginx/cert/privkey.pem -out /etc/nginx/cert/fullchain.pem 2>/dev/null
  fi
}
use
(while :; do sleep 6h; use; nginx -s reload; done) &
exec nginx -g 'daemon off;'
