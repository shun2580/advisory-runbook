# Synthetic Apache httpd records

Everything in this folder is made up for the tests. No text of an official record is copied
into it, and nothing here describes a real vulnerability.

- **Where it comes from.** Written for this repository. The *shape* of each file follows the
  public record formats the parser reads (CVE JSON 4.0, and CVE JSON 5.0 / 5.1) and the shape of
  the answer of the GitHub git-trees API; the *contents* (titles, descriptions, workarounds,
  contacts, URLs) are invented sentences. Earlier copies of official records were removed from
  this repository because their redistribution terms could not be confirmed
  (`THIRD_PARTY_NOTICES.md`, `docs/sources.md`).
- **Names and numbers.** CVE ids are `CVE-0000-NNNN` (the year 0000 is never assigned). Every URL
  and contact uses `example.invalid`. The git blob `sha` of each file in
  `git_tree_json_dir.json` is computed from the file saved next to it, so the listing and the
  files are one consistent snapshot. The listing's tree sha and URLs are invented.
- **Dates and versions.** The 2.4.x release numbers and dates are invented, except that the
  newest release (`2.4.71`) is dated before the test clock (2026-11-27).

## The records

| File | Format | What it is for |
| --- | --- | --- |
| `CVE-0000-0001`, `0002` | 4.0 | two records of release 2.4.10 (severities `important`, `low`) |
| `CVE-0000-0003` | 4.0 | release 2.4.25, `critical`, no review needed |
| `CVE-0000-0004` | 4.0 | release 2.4.25, severity word `n/a` (unreadable, needs review) |
| `CVE-0000-0005` | 4.0 | release 2.4.25 with a different release date than the others (date conflict) |
| `CVE-0000-0006` | 4.0 | also affects 2.2 (`= 2.2.34`) and has a `2.2.35-never released` row whose time is `--`; only the 2.4 fix is kept |
| `CVE-0000-0007`, `0008` | 4.0 | the two records that have a workaround (release 2.4.48) |
| `CVE-0000-0009` | 4.0 | gives release 2.4.49 a readable release row |
| `CVE-0000-0010` | 4.0 | timeline says `2.4.49 release` (not the strict `released` row) |
| `CVE-0000-0011` | 5.1 | gives release 2.4.54 a readable release row, `lessThan` range |
| `CVE-0000-0012` | 4.0 | timeline says `released in 2.4.54` (not the strict row) |
| `CVE-0000-0013` | 5.1 | `defaultStatus` is `unknown` (needs review) |
| `CVE-0000-0014` | 5.1 | range `>= 2.4.30, < 2.4.66` |
| `CVE-0000-0015` | 5.1 | `lessThanOrEqual` form, record state `RESERVED` (not `PUBLISHED`) |
| `CVE-0000-0016` | 5.0 | `moderate`, range `>= 0, <= 2.4.68` (the file most tests edit) |
| `CVE-0000-0017` | 5.1 | a single affected version `= 2.4.68`; one more timeline row that is not a release row |
| `CVE-0000-0018`, `0019`, `0020` | 5.1 / 5.0 / 5.1 | the three records of the newest release 2.4.71 (`important`, `low`, `critical`) |
| `CVE-0000-0021`, `0022` | 4.0 | not about 2.4 at all (left out) |

The expected counts and tables in `tests/test_apache.py` were written by hand from this table,
not by running the parser.
