# Synthetic PHP documents

Everything in this folder is made up for the tests. No text of an official document is copied
into it, and nothing here describes a real vulnerability.

- **Where it comes from.** Written for this repository. The *shape* of each file follows what the
  parser reads (the php.net release list, the php.net branches list and a page of the GitHub
  repository security-advisories answer); the *contents* (summaries, descriptions, ids, URLs) are
  invented. Earlier copies of the official documents were removed from this repository because
  their redistribution terms could not be confirmed (`THIRD_PARTY_NOTICES.md`,
  `docs/sources.md`). No file hash or download name of a real release is included.
- **Names and numbers.** Advisory ids are `GHSA-0000-0000-00NN`, CVE ids are `CVE-0000-01NN`
  (the year 0000 is never assigned), every URL uses `example.invalid`.
- **Dates and versions.** Release versions and dates are invented. The support periods of
  `php_branches.json` were chosen so that the date arithmetic of the tests holds with the test
  clock (2026-11-27): for example the 8.2 series ends on 2026-12-31 (34 days left). They are not a
  statement of any official schedule.

## What each file is for

| File | Content |
| --- | --- |
| `php_branches.json` | nine branches (`8.6` … `7.4`, and `3.0` with no start date) |
| `php_releases_v8_all.json` | 26 releases of major 8; 19 tagged `security`, 4 of them without any advisory, 2 (`8.4.25`, `8.5.10`) named by an advisory but not tagged, bug-fix releases with tags `[]` or `[""]` |
| `ghsa_php_src_p1.json` | 21 advisories: seven fixed in all four security releases of 2026-11-19, then fewer; one with a `None` row; fixes written as a comma list, with a trailing dot and with a leading space; four without a CVE yet; one with an empty `patched_versions`; one with a workaround in the text; summaries with a trailing space and with a bracket prefix; descriptions use `\r\n` line ends |

The expected counts and tables in `tests/test_php.py` were written by hand from this
description, not by running the parser.
