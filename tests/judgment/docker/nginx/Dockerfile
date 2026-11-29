# Judgment-test image: an official nginx (BASE is pinned by digest) with one of two configurations.
#   VARIANT=a  ignore_invalid_headers off; large buffers; grpc_pass            (CVE-2026-42055)
#   VARIANT=b  charset_map koi8-r utf-8; source_charset utf-8; charset koi8-r  (CVE-2026-48142)
ARG BASE
FROM ${BASE}
ARG VARIANT
COPY ${VARIANT}.conf /etc/nginx/nginx.conf
