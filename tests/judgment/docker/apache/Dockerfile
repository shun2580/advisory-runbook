# Judgment-test image: an official httpd 2.4.49 (BASE is pinned by digest), edited in place.
#   VARIANT=a  <Directory /> Require all granted; mod_cgid loaded      (CVE-2021-41773)
#   VARIANT=b  Require all denied kept; mod_http2 loaded, h2 h2c       (CVE-2021-41524)
ARG BASE
FROM ${BASE}
ARG VARIANT
RUN set -eux; \
    conf=/usr/local/apache2/conf/httpd.conf; \
    sed -i 's|^\([[:space:]]*\)#LoadModule cgid_module|\1LoadModule cgid_module|' "$conf"; \
    grep -q '^[[:space:]]*LoadModule cgid_module' "$conf"; \
    echo 'ServerName localhost' >> "$conf"; \
    case "$VARIANT" in \
      a) \
        sed -i '/^<Directory \/>$/,/^<\/Directory>$/ s/Require all denied/Require all granted/' "$conf"; \
        grep -A3 '^<Directory />$' "$conf" | grep -q 'Require all granted' ;; \
      b) \
        sed -i 's|^#LoadModule http2_module|LoadModule http2_module|' "$conf"; \
        grep -q '^LoadModule http2_module' "$conf"; \
        echo 'Protocols h2 h2c http/1.1' >> "$conf"; \
        grep -A3 '^<Directory />$' "$conf" | grep -q 'Require all denied' ;; \
      *) echo "unknown VARIANT: $VARIANT" >&2; exit 1 ;; \
    esac
