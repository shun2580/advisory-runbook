# advisory-runbook

English | [日本語](README.ja.md)

> This runbook is an aid to judgment, generated automatically from the official advisories. Its accuracy is not guaranteed. Make the final judgment only after reading the original text at the linked sources.

## Purpose

When a release that fixes a vulnerability is announced, you need to know "what to check, and how" to find out whether an attack could work against your existing systems. This tool reduces that work: when an official release feed is updated, it automatically puts the checks and how to run them in front of you as a runbook. It covers nginx, Apache httpd, PHP and Node.js.

Existing vulnerability scanners only tell you whether a version is affected. This tool differs in what it gives you: steps to check, against your own setup, whether the conditions for an attack are met.

- The only sources are official ones (no blogs or other secondary sources)
- The tool does not rate urgency. It shows the criteria and leaves the judgment to a person
- When the conditions for an attack cannot be read from the source, it says "needs review" instead of guessing

See [docs/spec.md](docs/spec.md) for the details (the documents under `docs/` are written in Japanese).

## Development

```
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements-dev.txt
.venv/bin/pip install --no-deps -e .
.venv/bin/ruff check . && .venv/bin/mypy --strict && .venv/bin/pytest
```

Dependencies are pinned with pip-tools (`pip-compile`) into `requirements.txt` (what running needs) and `requirements-dev.txt` (including development tools). pip-tools is not one of the development dependencies; install it separately only when you regenerate the pins.

```
pip install pip-tools
pip-compile --generate-hashes --strip-extras -o requirements.txt pyproject.toml
pip-compile --generate-hashes --strip-extras --extra dev -o requirements-dev.txt pyproject.toml
```

CI (`.github/workflows/ci.yml`) also checks the workflow files with actionlint, downloaded at a pinned version and checked against a pinned SHA-256 before it runs. To change the version, see section 10-3 of [docs/ci.md](docs/ci.md).

## Usage

It runs on GitHub Actions. Put this tool in a repository and set the secrets. It then checks the official release feeds on a schedule and, only when a new release that contains a security fix appears, publishes a checking runbook as a GitHub Issue. The first steps to run it for real are in [docs/first-run.md](docs/first-run.md) (read it first).

### How it works

One scheduled run goes like this:

1. Fetch the official information for the 4 products (nginx, Apache httpd, PHP, Node.js) and compare it with the processed record to find what is new (a product whose fetch failed leaves the record unchanged and is fetched again next time)
2. For each new event, build a runbook with Claude Code (`claude -p`) and validate it (a runbook that fails validation does not become an Issue)
3. Create one Issue per release. An update to an advisory that already has an Issue is added as a comment on that Issue. If the content of an advisory changes after its Issue was made, that change is also added as a comment. When an old Issue is replaced by a new one and closed, the closed Issue gets a comment with the URL of the new one
4. Send notices (Slack, generic webhook)
5. If anything failed, open a single failures Issue (while the failure lasts, only its body is rewritten) and end the run red
6. Advance the processed record only for the events that succeeded

The **first run** after you put the tool in place only records what is already published; it creates no Issue and does not call Claude.

### Scheduled and manual runs

| Entry | Workflow | What it runs |
| --- | --- | --- |
| Scheduled | `.github/workflows/scheduled.yml` (every 6 hours by default; can also be started by hand) | `python -m advisory_runbook run-scheduled --state-dir <record branch checkout> --out-dir <work dir> --lang ja` |
| Manual | `.github/workflows/manual.yml` (Actions, "Run workflow") | `python -m advisory_runbook run-manual --product php --version 8.4.28 --out-dir <work dir>` |

- A manual run takes a product (one of nginx, apache, php, node) and a version (three numbers such as `8.4.28`) and makes the runbook and Issue for that release. Use it to check a new setup and to fill in a release that was missed. **It does not touch the processed record**.
- The two workflows never run at the same time (they share one group; a running one is not stopped, the next one waits).
- [docs/scheduled.md](docs/scheduled.md) describes the wiring and the files of each stage; the table of exit codes is there too (section 6). Exit code 8 (there are failures, or they continue) turns the workflow red, and GitHub's own Actions failure notice is the last line of defence.

### Changing how often it runs

Edit the `cron` line in `.github/workflows/scheduled.yml` (a comment above the line says that changing it changes the frequency). The default is `23 */6 * * *` (every 6 hours, UTC). In a public repository, scheduled runs are disabled automatically after 60 days without repository activity. If that happens, enable the workflow again on the Actions page.

### Secrets and variables

Set them under Settings → "Secrets and variables" → Actions in the repository.

| Name | Kind | Needed | Use |
| --- | --- | --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | Secret | Authenticate with **exactly one** of the two | A token made with `claude setup-token` (expires after 1 year; needs a subscription and is tied to the contract of the person who made it) |
| `ANTHROPIC_API_KEY` | Secret | Same | An API key (billed as API usage) |
| `SLACK_WEBHOOK_URL` | Secret | Optional | URL of a Slack Incoming Webhook |
| `GENERIC_WEBHOOK_URL` | Secret | Optional | URL of a generic webhook |
| `GENERIC_WEBHOOK_SECRET` | Secret | Optional | If set, an HMAC-SHA256 of the body is added as a header |
| `ADVISORY_RUNBOOK_LANG` | Variable | Optional (default `ja`) | Language of runbooks, Issues and notices (`ja` or `en`) |

`GITHUB_TOKEN` is passed by Actions automatically (nothing to set). The workflows state only the permissions they need: `issues: write`, and `contents: write` for pushing to the record branch (`contents: read` for the manual run). See section 10 of [docs/ci.md](docs/ci.md).

- **Use one authentication only.** If two or more of `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` (which the workflow does not set) are present, the one higher in the order of precedence would silently win and could turn into API billing, so the run fails (red) without calling Claude. The same happens when none is present (fetching and detection still run, and the failure shows in the failures Issue).
- Variables for authenticating with Bedrock, Vertex or Foundry are not passed to the child process by default. The next section is where passing them will be described.
- Values never appear in logs, Issues or notices.

### Passing Bedrock and Vertex variables (to be added)

### Claude Code version

The workflows install Claude Code pinned to `2.1.332` (the signature and SHA-256 are checked against the signed manifest from the distributor before installing; `curl … | bash` is not used). To update, change `CLAUDE_CODE_VERSION` in `scheduled.yml` and `manual.yml`, and redo the checks in [docs/claude-invocation.md](docs/claude-invocation.md).

- **The built-in plugins allowed are tied to this version.** There is no official way to switch off the built-in plugins (`cc-plugin-*`). The tool allows only the 5 names seen in the start record of a real run on Claude Code 2.1.332, as exact matches (`cc-plugin-agents-md`, `cc-plugin-easel`, `cc-plugin-plugin-authoring`, `cc-plugin-privacy`, `cc-plugin-telemetry`), and the plugin's own. If any other plugin shows up in the start record, the result is not taken, the runbook counts as failed and no Issue is made. How many of the allowed ones appear can change from call to call; that is fine. **When you raise the Claude Code version, review this list**: take `claude plugin list` and `claude plugin details` and a real start record again (`BUILTIN_PLUGINS` in `src/advisory_runbook/runbook/claude.py`; section 11 of [docs/claude-invocation.md](docs/claude-invocation.md)).
- When the start record passes the checks, one line with names only is written to the standard error output (`advisory_runbook: claude start record check passed: tools=… mcp_servers=<count> plugins=…`). It holds no values and no text of the conversation. How to read it is in [docs/first-run.md](docs/first-run.md).

### Notices

A notice is sent when an Issue is created, when an update comment is written, when a failures Issue is created and when a failure has lasted 24 hours. It carries only a summary and the Issue URL (never the full runbook).

- Slack (`SLACK_WEBHOOK_URL`) and a generic webhook (`GENERIC_WEBHOOK_URL`). If the secret for a destination is missing, nothing is sent to it and that is not a failure.
- **If you set no destination, email arrives through GitHub's own Issue notifications** (to people watching the repository). Sending email is not implemented.
- [docs/notify.md](docs/notify.md) has the shape of a notice, how the signature is computed and how to add a destination. A notice that fails is not retried and does not hold back the processed record; the failure is listed in the failures Issue. If every notice about the failures Issue that a run sends to a destination arrives, that destination's failed-notice items are dropped from the record; the run in which a notice was lost is still red (section 8 of that document).

### The record branch

The processed record (`state.json`) and the failure record (`failures.json`) are committed to a dedicated branch, `advisory-runbook-state`, not to the default branch. If a workflow wrote to the default branch, it would diverge from your local branch every time and the push would stop working. If the branch does not exist, the first run creates it from an empty history. A commit is made only in runs where the record changed. The format is in [docs/state.md](docs/state.md).

### Issues and runbooks

- The title, the labels (`advisory-runbook`, `product:<product>`, `needs-review`, `unverified-command`, `advisory-update`), the invisible markers, how a duplicate is prevented and how a long runbook is split are in [docs/issue.md](docs/issue.md).
- The structure of a runbook, and the "unverified command" mark for commands that are not in the rule files, are in [docs/runbook-markdown.md](docs/runbook-markdown.md) and [docs/rules-format.md](docs/rules-format.md).
- Anything in the body that looks like `@name` or `#number` is wrapped in inline code so that it does not become a mention or a link. Whether the wrapping really keeps them inert is one of the items to check on real GitHub ([docs/first-run.md](docs/first-run.md)).
- On GitHub Enterprise Server, the environment variable `GITHUB_API_URL` takes the form `https://<host>/api/v3` (only https is accepted).

### When something fails

- The failures Issue (label `advisory-runbook-failure`) is open at most once at a time. When the cause is fixed, the tool comments "recovered" and closes it.
- If generating the runbook for the same event fails 3 times in a row, Claude is not called any more and the event is listed in the failures Issue as needing manual work. How to clear it is in "How to clear a stuck event" (要人手の解き方) in [docs/first-run.md](docs/first-run.md).
- Where to look, and what to collect before reporting, is in "When it fails" (失敗したとき) in [docs/first-run.md](docs/first-run.md).

### Documents

| Document | Content |
| --- | --- |
| [docs/spec.md](docs/spec.md) | Specification |
| [docs/first-run.md](docs/first-run.md) | Steps for the first real check (done by hand by the administrator) |
| [docs/ci.md](docs/ci.md) | Official checks of GitHub Actions, authentication, REST and Slack, and the decisions for the workflows |
| [docs/scheduled.md](docs/scheduled.md) | Wiring of the scheduled and manual runs, and the exit codes |
| [docs/state.md](docs/state.md) | The processed record, the failure record and detection of new events |
| [docs/issue.md](docs/issue.md) | How Issues are made |
| [docs/notify.md](docs/notify.md) | Notices (Slack, generic webhook) |
| [docs/sources.md](docs/sources.md) | Checks of where the official information comes from |
| [docs/claude-invocation.md](docs/claude-invocation.md) | How `claude -p` is called and checked, including the built-in plugins |
| [docs/variance.md](docs/variance.md) | Measuring how much the runbook varies between runs of the same input |
| [docs/judgment-tests.md](docs/judgment-tests.md) | Judgment tests in Docker containers (run by hand; not run in CI) |
| [docs/release-checklist.md](docs/release-checklist.md) | Items the administrator checks before switching the repository to public |

### Tools for maintainers

- `python -m tools.history_scan --repo . --words-file <list of words kept outside the repository> [-o <output>]` scans every commit of the history for words, absolute paths, email addresses and shapes of secrets. Exit code 0 means nothing was found. Keep the word list outside the repository, because the list itself would match the scan.
- `tools/variance.py` and `tools/variance_run.py` count and run the repeated runs; see [docs/variance.md](docs/variance.md).

## Notes for users (visibility)

We recommend running this tool in a **private** repository. The Issues it creates show which products you use and which vulnerabilities you are dealing with: the title names the product and the release, and the runbook in the body describes the checks for the advisory. In a public repository anyone can read them. This repository is open source; this note is about the repository where you run the tool.

## Security

To report a vulnerability in this tool itself, follow [SECURITY.md](SECURITY.md) (GitHub's private vulnerability reporting).

## License

MIT ([LICENSE](LICENSE))

The English wording of the disclaimer at the top is a translation made by this project; the fixed original is the Japanese text in [README.ja.md](README.ja.md).
