# Security policy

This policy is about vulnerabilities in **advisory-runbook itself**: its code, its workflows, the way it handles advisory text, tokens and secrets, and the plugin it ships.

It is not the place to report a vulnerability in nginx, Apache httpd, PHP or Node.js. Report those to the projects concerned, through the channels they publish.

## How to report

Please report a vulnerability **privately**, using GitHub's private vulnerability reporting. Do not open a public issue or pull request that describes the problem, and do not post details anywhere public.

1. Open the repository's page on GitHub.
2. Click the **Security and quality** tab. If you cannot see it, open the dropdown menu next to the tabs and click **Security and quality**.
3. Click **Report a vulnerability** to open the form.
4. Fill in the form and click **Submit report**.

By default the form asks for a summary, details, a proof of concept and an impact statement. Give enough detail for the maintainers to reproduce the problem. Do not put real secrets or tokens in a report; use placeholder values.

GitHub lists these steps on its own pages:

- Reporting: <https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately>
- Where the maintainers turn the feature on (Settings, then Advanced Security, then Private vulnerability reporting): <https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository>
- Adding a security policy (a `SECURITY.md` file like this one) to a repository: <https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/add-security-policy>

(Checked against these pages on 2026-11-30.)

## If the "Report a vulnerability" button is missing

GitHub documents that private vulnerability reporting is a feature the maintainers of a public repository enable, and that it is separate from this file. If the button is not shown, open an issue that **only asks for a private security contact**. Do not describe the vulnerability in that issue. It exists only so that a private channel can be arranged.

## What to include

- What you found and where (file, workflow, command, or setting).
- The steps to reproduce it, and what you expected to happen instead.
- The version or commit you tested.
- Whether it needs a particular setup, for example a self-hosted runner, a fork, or a specific secret configuration.

## Supported versions

There are no versioned releases yet. Please report against the current state of the default branch.

## Disclosure

Please give the maintainers time to look at a report and prepare a fix before you share it publicly.
