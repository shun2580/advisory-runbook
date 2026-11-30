# advisory-runbook

English | [日本語](README.ja.md)

> This runbook is an aid to judgment, generated automatically from the official advisories. Its accuracy is not guaranteed. Make the final judgment only after reading the original text at the linked sources.

## Purpose

When a release that fixes a vulnerability is announced, you need to know "what to check, and how" to find out whether an attack could work against your existing systems. This tool reduces that work: when an official release feed is updated, it automatically puts the checks and how to run them in front of you as a runbook. It covers nginx, Apache httpd, PHP and Node.js.

Existing vulnerability scanners only tell you whether a version is affected. This tool differs in what it gives you: steps to check, against your own setup, whether the conditions for an attack are met.

- The only sources are official ones (no blogs or other secondary sources)
- The tool does not rate urgency. It shows the criteria and leaves the judgment to a person
- When the conditions for an attack cannot be read from the source, it says "needs review" instead of guessing

See [docs/spec.md](docs/spec.md) for the details (most of the documents under `docs/` are written in Japanese).

## Getting started

### What you need

- A GitHub account, to hold a new **private** repository where the tool runs (it uses that repository's Actions and Issues).
- A way for Claude to log in, **exactly one** of these: an OAuth token (made with `claude setup-token`; it needs a Claude subscription), an API key, or Bedrock, Vertex or Foundry (see "Using Bedrock, Vertex or Foundry" below).
- Optional: a Slack Incoming Webhook, a generic webhook receiver.

### Steps

1. On GitHub, create a new **private** repository and leave it empty (no README or licence added).
2. Clone this tool and push it to that repository. Do not use a fork: the fork of a public repository is public, and you cannot change the visibility of a fork by itself (GitHub, "About forks": <https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/working-with-forks/about-forks>). `<upstream-repository-URL>` is the address of this tool's public repository. The commands:

```
git clone <upstream-repository-URL> advisory-runbook
cd advisory-runbook
git remote set-url origin <your-private-repository-URL>
git push -u origin main
```

3. Set the secrets (see "Secrets and variables" below): the Claude log-in, and the Slack or generic webhook if you want them. From the push on, scheduled runs start by themselves, and one that starts before the secrets are in place ends red and opens a failures Issue (it closes by itself after a later run that has the secrets). To avoid that, do this step on the empty repository before the push in step 2.
4. First run: on the Actions page choose `scheduled` and "Run workflow". It only records what is already published; it creates no Issue and does not call Claude.
5. Try one release: choose `manual`, "Run workflow", and name a product and a release (nginx 1.30.3 is the example in [docs/first-run.md](docs/first-run.md)). This calls Claude once and creates one Issue. What to look for at each step is in [docs/first-run.md](docs/first-run.md).

### Taking in updates

To take the improvements of this tool into your own repository, add this tool's repository as `upstream`, fetch it and merge its `main`:

```
git remote add upstream <upstream-repository-URL>
git fetch upstream
git merge upstream/main
```

Then push as usual. If you changed a file that the update also changed (for example the `cron` line), Git asks you to resolve the conflict. The record branch `advisory-runbook-state` has nothing to do with this; leave it as it is.

### What it costs

- Claude: each runbook uses Claude usage, as many calls as there are new events in a run (a run with nothing new does not call it). With a token it is your subscription's usage; with an API key it is billed as API usage.
- GitHub Actions: in a private repository, a run uses the compute usage that your GitHub plan includes, which GitHub states as a monetary amount per plan, not as a number of minutes. The amounts and what happens when it is used up are on GitHub's page: <https://docs.github.com/en/billing/managing-billing-for-your-products/managing-billing-for-github-actions/about-billing-for-github-actions>.
- This tool does not measure either one, so this README gives no figure.

### If your code is not on GitHub

The tool does not read your code or your servers; it reads only the official public information of the four products. So even if your code is kept on GitLab or elsewhere, you can run just this tool in a private GitHub repository. Notices can go to Slack or a generic webhook (see "Notices" below). GitLab itself is not supported: there are no workflows for it.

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

- **Use one authentication only.** If two or more of `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` (which the workflow does not set), or one of them together with a cloud variable passed on (next section), are present, the one higher in the order of precedence would silently win and could turn into API billing, so the run fails (red) without calling Claude. The same happens when none is present (fetching and detection still run, and the failure shows in the failures Issue).
- Variables for authenticating with Bedrock, Vertex or Foundry are not passed to the child process by default. The next section describes how to pass them, and how they count as a way to log in.
- Values never appear in logs, Issues or notices.

### Using Bedrock, Vertex or Foundry

The tool does not hand the variables of these clouds to the child Claude by default. To use one, add `--pass-env <NAME>` to the `run-scheduled` or `run-manual` call in your own workflow (and to `runbook` when you check by hand), once for each variable:

```
python -m advisory_runbook run-scheduled \
  --state-dir "$RUNNER_TEMP/record" --out-dir "$out" \
  --pass-env CLAUDE_CODE_USE_BEDROCK \
  --pass-env AWS_REGION
```

- Only the name is passed on. Set the value in the `env:` of the step that makes the call (from `secrets.…` if it is secret). It is not written next to the name and does not appear in logs. The workflows of this tool carry none of these variables.
- **A cloud variable counts as one way to log in.** Of `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` and `CLAUDE_CODE_USE_FOUNDRY` that you pass with `--pass-env`, those with a non-empty value count together as one way to log in. Together with `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` there must be **exactly one**; otherwise Claude is not called and the run fails (red). The cloud comes first in Claude Code's order of precedence, so a subscription token set beside it would silently turn into another way of being billed. To run on Bedrock, therefore, leave the OAuth token and the API key unset, and pass `CLAUDE_CODE_USE_BEDROCK` and the AWS credential variables (with `--pass-env`). Only the cloud switch variables count as a way to log in; the AWS credential variables are passed so that Claude can reach Bedrock, and are not counted. One that you do not pass never reaches Claude and is not counted.
- Some names cannot be passed (for example `DISABLE_UPDATES`, which the tool fixes to keep Claude Code as it is). Passing one stops the run with a usage error (exit code 64) before Claude is called. A `NAME=<value>` form is not accepted.
- The names the official pages give. Amazon Bedrock: `CLAUDE_CODE_USE_BEDROCK` turns it on; `AWS_REGION` is needed only when your AWS profile has no region or you want to override it; credentials come from the AWS SDK default chain (for example `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN`, or `AWS_BEARER_TOKEN_BEDROCK`). Google Vertex AI: `CLAUDE_CODE_USE_VERTEX`, `CLOUD_ML_REGION` and `ANTHROPIC_VERTEX_PROJECT_ID`; credentials by `GOOGLE_APPLICATION_CREDENTIALS`, which is the path of a credentials file that has to exist on the runner. Microsoft Foundry: `CLAUDE_CODE_USE_FOUNDRY`, `ANTHROPIC_FOUNDRY_RESOURCE` (or `ANTHROPIC_FOUNDRY_BASE_URL`) and `ANTHROPIC_FOUNDRY_API_KEY`. These pages are the source, not this README; read them for the rest: <https://code.claude.com/docs/en/amazon-bedrock>, <https://code.claude.com/docs/en/google-vertex-ai>, <https://code.claude.com/docs/en/microsoft-foundry>.

### Claude Code version

The workflows install Claude Code pinned to `2.1.332` (the signature and SHA-256 are checked against the signed manifest from the distributor before installing; `curl … | bash` is not used). To update, change `CLAUDE_CODE_VERSION` in `scheduled.yml` and `manual.yml`, and redo the checks in [docs/claude-invocation.md](docs/claude-invocation.md).

- **The built-in plugins allowed are tied to this version.** There is no official way to switch off the built-in plugins (`cc-plugin-*`). The tool allows only the 5 names seen in the start record of a real run on Claude Code 2.1.332, as exact matches (`cc-plugin-agents-md`, `cc-plugin-easel`, `cc-plugin-plugin-authoring`, `cc-plugin-privacy`, `cc-plugin-telemetry`), and the plugin's own. If any other plugin shows up in the start record, the result is not taken, the runbook counts as failed and no Issue is made. How many of the allowed ones appear can change from call to call; that is fine. **When you raise the Claude Code version, review this list**: take `claude plugin list` and `claude plugin details` and a real start record again (`BUILTIN_PLUGINS` in `src/advisory_runbook/runbook/claude.py`; section 11 of [docs/claude-invocation.md](docs/claude-invocation.md)).
- When the start record passes the checks, one line with names only is written to the standard error output (`advisory_runbook: claude start record check passed: tools=… mcp_servers=<count> plugins=…`). It holds no values and no text of the conversation. How to read it is in [docs/first-run.md](docs/first-run.md).

### Notices

A notice is sent when an Issue is created, when an update comment is written, when a failures Issue is created and when a failure has lasted 24 hours. An update comment is written for an advisory update on an Issue that has the advisory, and also for a change of an advisory that is found after its Issue was made (step 3 above); each gives one notice per event, and a comment that could not be written gives none (the event fails and the next run writes it). Nothing is sent again for an Issue or a comment that was already there. A notice carries only a summary and the Issue URL (never the full runbook).

- Slack (`SLACK_WEBHOOK_URL`) and a generic webhook (`GENERIC_WEBHOOK_URL`). If the secret for a destination is missing, nothing is sent to it and that is not a failure.
- **If you set no destination, email arrives through GitHub's own Issue notifications** (to people watching the repository). Sending email is not implemented.
- [docs/notify.md](docs/notify.md) has the shape of a notice, how the signature is computed and how to add a destination. A notice that fails is not retried and does not hold back the processed record; the failure is listed in the failures Issue. If every notice about the failures Issue that a run sends to a destination arrives, that destination's failed-notice items are dropped from the record in the same run. The run in which a notice was lost is still red, and the next run, with nothing failing, is green and closes the failures Issue. While a destination stays broken, the notices to it keep failing and the runs stay red (section 8 of that document).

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
| [docs/carryover-03.md](docs/carryover-03.md) | How each item left over from the earlier stage was handled, with the reason and where |

### Tools for maintainers

- `python -m tools.history_scan --repo . --words-file <list of words kept outside the repository> [-o <output>]` scans every commit of the history for words, absolute paths, email addresses and shapes of secrets. Exit code 0 means nothing was found. Keep the word list outside the repository, because the list itself would match the scan.
- `tools/variance.py` and `tools/variance_run.py` count and run the repeated runs; see [docs/variance.md](docs/variance.md).

## Notes for users (visibility)

We recommend running this tool in a **private** repository. The Issues it creates show which products you use and which vulnerabilities you are dealing with: the title names the product and the release, and the runbook in the body describes the checks for the advisory. In a public repository anyone can read them. This repository is open source; this note is about the repository where you run the tool.

## Security

To report a vulnerability in this tool itself, follow [SECURITY.md](SECURITY.md) (GitHub's private vulnerability reporting).

## License

MIT ([LICENSE](LICENSE))

Some of the test data in this repository is derived from the official texts of third parties. Where it comes from, under which terms, and the notices that go with it are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The English wording of the disclaimer at the top is a translation made by this project; the fixed original is the Japanese text in [README.ja.md](README.ja.md).
