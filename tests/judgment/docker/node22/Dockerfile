# Judgment-test image: an official node 22 (BASE is pinned by digest) with a script that only stays alive.
# The permission-model flags (CVE-2026-21715, CVE-2026-21716) are given by the container's start
# command, which tests/judgment/cases.py defines; VARIANT only names the image.
ARG BASE
FROM ${BASE}
ARG VARIANT
COPY server.js /app/server.js
RUN mkdir -p /tmp/jt-write
