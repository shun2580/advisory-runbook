# Synthetic Node.js release schedule

`schedule.json` is made up for the tests. It is not a copy of the official release schedule.

- **Where it comes from.** Written for this repository. The *shape* follows what the parser reads
  (an object keyed `v<series>` with `start` and `end`, and some extra keys that are ignored:
  `lts`, `maintenance`, `codename`); the contents are invented. An earlier copy of the official
  file was removed from this repository because its redistribution terms could not be found
  (`THIRD_PARTY_NOTICES.md`, `docs/sources.md`).
- **Dates.** Chosen so that the date arithmetic of the tests holds with the test clock
  (2026-11-27): for example series 22 ends on 2027-04-30 (154 days left), series 25 has ended and
  series 27 has not started. They are not a statement of any official schedule.
- **Content.** Seven series: `v0.8` (long ended), `v4`, `v22`, `v24`, `v25` (ended), `v26`,
  `v27` (not started). The supported ones on the test clock are 22, 24 and 26.

The vulnerability list `tests/fixtures/node/vuln_core_index.json` next to it is a different
matter: it is a saved copy of an MIT-licensed file (`THIRD_PARTY_NOTICES.md`).
