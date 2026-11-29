# Judgment-test image: an official php-fpm (BASE is pinned by digest). The image ships
# catch_workers_output = yes in docker.conf; VARIANT (yes or no) sets that line (CVE-2024-9026).
ARG BASE
FROM ${BASE}
ARG VARIANT
RUN set -eux; \
    conf=/usr/local/etc/php-fpm.d/docker.conf; \
    case "$VARIANT" in yes|no) ;; *) echo "unknown VARIANT: $VARIANT" >&2; exit 1 ;; esac; \
    sed -i "s/^catch_workers_output = .*/catch_workers_output = ${VARIANT}/" "$conf"; \
    grep -qx "catch_workers_output = ${VARIANT}" "$conf"
