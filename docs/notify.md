# Notifications (`advisory_runbook.notify`)

A notice is a short summary and the Issue's URL. The runbook itself is never sent: the Issue is the
product, the notice only points to it. Two destinations exist: Slack (Incoming Webhook) and a
generic webhook. Everything else about *when* a notice is sent belongs to the wiring that calls
these parts (`notices.py` and the scheduled run); this page describes the parts. A notice is sent
when:

- an Issue is created (`issue_created`), including an Issue made for an advisory update that no
  Issue carried yet;
- an update comment is written on an Issue (`update_commented`): the update of an advisory that
  has an Issue, **and** the change of an advisory that was found on an Issue already made for its
  release or CVE (the Issue was made, the run stopped before the record moved, and the advisory
  changed in between; `docs/issue.md` section 4.1). One notice per event, even if the comment
  covers more than one advisory;
- a failures Issue is created (`failure_issue`), or the same failure has lasted 24 hours
  (`failure_renotify`).

Nothing is sent for an Issue or a comment that was already there, for a comment that could not be
written (the event fails and the next run writes it, and tells about it then), or for a change
that was already written in an earlier run.

## 1. Interface

```python
from advisory_runbook.notify import Notice, NotifyError, Notifier, notifiers_from_env

notifiers = notifiers_from_env(os.environ, lang="ja")  # [] when no destination is set up
for notifier in notifiers:
    try:
        notifier.send(notice)  # one request, no retry
    except NotifyError as exc:  # one line, never the URL or a key
        ...  # the caller records it; a failed notice never stops the rest
```

- `Notice` (`notify/base.py`, frozen): `kind` (`issue_created` | `update_commented` |
  `failure_issue` | `failure_renotify`), `event_key`, `product`, `version` (for `new_cve` and
  `advisory_update`, their subject), `title` (one line, made by the script), `cves`
  (`(CVE id, the source's own severity word or None)`), `needs_review`, `issue_url`,
  `generated_at` (timezone-aware; a naive value raises `ValueError`).
- `Notifier`: `name` (`"slack"` | `"generic"`) and `send(notice)`.
- `notifiers_from_env(environ, *, lang, timeout=10.0)`: Slack first, then generic, each only
  if its URL is set. A value that is empty or only spaces counts as not set.
- `lang` (`"ja"` | `"en"`) is required, with no default: a caller that forgets it gets a
  `TypeError` instead of silently getting one of the two languages. It changes only the wording of
  the Slack text. The generic JSON has no prose and does not depend on it. The title comes in
  already written (by whoever builds the `Notice`), so it is in the language they chose.

## 2. Rules that hold for every destination

| Rule | How |
| --- | --- |
| No secret, no request, no failure | the destination is simply absent from `notifiers_from_env` |
| The URL and the key never show | not in a log line, not in an exception message; the exception is raised `from None`; `repr()` of a notifier hides them |
| Time limit | 10 s per request (connect and read each); `timeout=` overrides |
| No retry | one request; any non-2xx answer is a `NotifyError` |
| No redirect | a 3xx is a failure (`HTTP 307`); the body and signature go only to the configured URL |
| Only https | `http` is accepted only for `127.0.0.1`, `localhost`, `::1` (the test receiver) |
| One line | `slack: HTTP 500`, `generic: timed out after 10s`, `slack: request failed (URLError)` … |

A failed notice does not stop the record from being updated; the caller reports it as a failure
item (kind `notify`). What happens to that item afterwards is in section 8.

## 3. Slack

### 3.1 What was checked (official pages only)

Checked on **2026-11-27** (JST), pages read in full from `docs.slack.dev`:

| Page | Conclusion used here |
| --- | --- |
| <https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/> | POST JSON (`Content-type: application/json`). `{"text": "…"}` alone is enough; `blocks` is also accepted. Success: "HTTP 200" with the plain text `ok`. Errors come back as short lower-case words (`invalid_payload`, `no_text`, `no_service`, `invalid_token`, `channel_not_found`, `action_prohibited`, …) with HTTP 4xx codes (the page names 400, 403, 404 and does not give a status per word). `invalid_payload` and the others "should not be retried without correction". The page states no size limit. |
| <https://docs.slack.dev/messaging/formatting-message-text/> | "Slack uses `&`, `<`, and `>` as control characters for special parsing in text objects": replace `&` → `&amp;`, `<` → `&lt;`, `>` → `&gt;`; only these three are decoded and nothing else needs escaping. Mentions are `<@U…>`, `<!subteam^…>`, `<!here>`; plain `@here` text is parsed only when `link_names` is on, and it is off by default for the top-level `text`. The page warns that user text containing `@everyone` could notify a whole workspace. |
| <https://docs.slack.dev/reference/methods/chat.postMessage> | `text`: "limit the `text` field to 4,000 characters"; more than 40,000 is truncated. |
| <https://docs.slack.dev/reference/block-kit/blocks/section-block> | a section block's text is at most 3,000 characters. |
| <https://docs.slack.dev/apis/web-api/rate-limits> | incoming webhooks: about 1 message per second per channel (short bursts allowed); over the limit the answer is HTTP 429 with a `Retry-After` header (seconds). |

Not confirmable from these pages: the HTTP status that goes with each error word, and whether
the plain text `@here` is parsed on a webhook (it is off by default per the page above; no live
check was made, because nothing is sent to a real Slack in this stage). To check on a real
workspace: send a title containing `@here` and `<!channel>` and see that nobody is notified
(a manual check for the first real run).

### 3.2 What is sent

`{"text": "<message>"}` only, `Content-Type: application/json; charset=utf-8`. Plain `text` is
used, not Block Kit: the message is five short lines, there is nothing to lay out, and the text
field is the one field every Slack client and notification shows.

Example (`lang="en"`, kind `issue_created`):

```text
[advisory-runbook] A runbook issue was created
nginx 1.30.3 security release
Product: nginx 1.30.3
CVEs: 4 (critical 1, high 2, no severity published 1)
Needs review: yes
Issue: https://github.com/OWNER/REPO/issues/12
```

and in Japanese:

```text
[advisory-runbook] 手順書の Issue を作成しました
nginx 1.30.3 security release
製品: nginx 1.30.3
CVE: 4 件(critical 1・high 2・深刻度の記載なし 1)
要確認: あり
Issue: https://github.com/OWNER/REPO/issues/12
```

- Header line per kind: *issue created*, *advisory update added as an issue comment*, *failure
  issue created*, *failure has continued for over 24 hours (reminder)* (ja and en in `slack.py`).
- The CVE line and the *needs review* line appear only for `issue_created` and
  `update_commented`. The *needs review* line says "yes" when this run made no runbook for the
  event (an update comment): the runbook in the Issue was built from an earlier text of the
  advisory, so it is not claimed to be current. A failure notice shows the header, the title, the product if it has one,
  and the Issue URL.
- The severity counts use **the source's own words**, in the order critical, high, important,
  medium, moderate, low, unknown, then any other word, then "no severity published" (nginx
  publishes none). No word is mapped or ranked, and the text carries no judgment of urgency.
- **Escaping**: every piece of text that does not come from a fixed template (title, product,
  version, severity word, URL) goes through `escape_text` (`&` first). A title such as
  `<!channel> <@U123>` therefore arrives as literal text.
- **Length**: the title is flattened to one line and cut at 300 characters with a visible `…`.
  If the whole text would pass 3,000 characters the notice is refused with a `NotifyError`
  (never cut silently).
- **Failure**: any non-2xx answer is `slack: HTTP <status>`; if the body is a Slack error word
  (`^[a-z][a-z_]{0,59}$`, e.g. `no_service`) it is added: `slack: HTTP 403 (no_service)`. Any
  other body is not repeated. HTTP 429 is a failure like the rest (no retry, so `Retry-After` is
  not used; the scheduled run sends a handful of notices at most).

Secret: `SLACK_WEBHOOK_URL`. Create it with Slack's "Incoming Webhooks" (see the page above).

## 4. Generic webhook

Secrets: `GENERIC_WEBHOOK_URL` (required to send) and `GENERIC_WEBHOOK_SECRET` (optional: signs).

### 4.1 Body

`POST`, `Content-Type: application/json; charset=utf-8`. Exactly these keys, in this order, for
every kind (a value that does not apply is `null`, or `[]` for `cves`):

```json
{"schema_version":1,"kind":"issue_created","event_key":"nginx:release:1.30.3","product":"nginx","version":"1.30.3","cves":[{"id":"CVE-2026-0001","severity":"high"},{"id":"CVE-2026-0002","severity":null}],"needs_review":true,"issue_url":"https://github.com/OWNER/REPO/issues/12","generated_at":"2026-11-27T06:30:00Z"}
```

| Key | Type | Meaning |
| --- | --- | --- |
| `schema_version` | integer | `1`. Raised only by an incompatible change of this table |
| `kind` | string | `issue_created` · `update_commented` · `failure_issue` · `failure_renotify` |
| `event_key` | string \| null | the event this is about (`nginx:release:1.30.3`); `null` for a failure notice that covers several items |
| `product` | string \| null | `nginx` · `apache` · `php` · `node` |
| `version` | string \| null | the release; for a new CVE or an advisory update, its subject |
| `cves` | array | `{"id": "CVE-…", "severity": "<the source's own word>" \| null}` |
| `needs_review` | boolean | whether the runbook has a "needs review" item; `true` also when this run made no runbook for the event (an update comment, including a caught-up change), because the Issue's runbook was built from an earlier text of the advisory |
| `issue_url` | string | the Issue (or the failure Issue) |
| `generated_at` | string | UTC, whole seconds, `…Z` |

The body is UTF-8, compact (`,` and `:` with no spaces), non-ASCII kept as is (not `\u`-escaped).
Receivers should parse it as JSON and ignore keys they do not know (a later `schema_version` may
add some).

### 4.2 Signature (only when `GENERIC_WEBHOOK_SECRET` is set)

Header **`X-Advisory-Runbook-Signature: sha256=<hex>`**, where `<hex>` is the lower-case
hexadecimal of **HMAC-SHA256**, key = the secret as UTF-8 bytes, message = **the raw request body
bytes exactly as received** (do not re-serialise the JSON). No secret, no header.

Leading and trailing spaces and line breaks of `GENERIC_WEBHOOK_SECRET` are removed, and the
rest is the key. A secret pasted with a trailing newline therefore signs with the key without it;
give the receiver the same value without the surrounding whitespace. A secret that is only
whitespace counts as not set (nothing is signed).

A receiver checks it like this (Python):

```python
import hashlib, hmac


def valid(secret: str, raw_body: bytes, header: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)
```

The signature proves the body was made by a holder of the secret and was not altered. It carries
no timestamp, so it does not by itself stop a recorded request from being sent again; a receiver
that cares can drop a `generated_at` it has already seen for the same `event_key` and `kind`.

Success is any 2xx answer. Anything else is `generic: HTTP <status>` (the body is not repeated).

## 5. Adding a destination

1. Add `notify/<name>.py` with a class that has `name: str` and `send(notice: Notice) -> None`,
   builds its request, calls `base.post(target=..., url=..., body=..., headers=..., timeout=...)`
   (it already gives the time limit, the no-redirect and https rules and URL-free errors), checks
   the status and raises `NotifyError("<name>: HTTP <status>")` on a non-2xx answer.
2. In the same file add `from_env(environ, *, timeout) -> <Class> | None`: return the part only if
   its secret is set (empty or blank = not set); put the secret(s) in no message, no `__repr__`.
3. Register it in `notifiers_from_env` (`notify/__init__.py`), in a fixed place of the order.
4. Escape every piece of script- or source-made text for the destination's own control syntax.
5. Tests: copy `tests/test_notify_errors.py` for your class (its checks on the URL and the key
   are the contract), and use `tests/fake_webhook` as the receiver.
6. Document the secret names and the body here and in the README's list of secrets.

Discord, Teams and ntfy are not built; this is how they would be added.

## 6. When no destination is set up

Nothing is sent and nothing fails. The e-mail that GitHub sends for a new Issue (to the people
watching the repository) is then the only notice.

## 7. The fake receiver (`tests/fake_webhook`)

A small HTTP server on `127.0.0.1` and a free port, run in a thread. It remembers each request
and answers `200 ok` unless told otherwise. The end-to-end tests use it for both destinations.

```python
from tests.fake_webhook import FakeWebhook

with FakeWebhook() as hook:
    env = {
        "SLACK_WEBHOOK_URL": hook.url("/slack"),  # http://127.0.0.1:<port>/slack
        "GENERIC_WEBHOOK_URL": hook.url("/generic"),
        "GENERIC_WEBHOOK_SECRET": "test-secret",  # a fake value
    }
    ...  # run the code under test with env
    [req] = hook.requests_to("/generic")  # in the order they arrived
    req.body  # raw bytes;  req.json() parses them
    req.headers  # names in lower case, e.g. "x-advisory-runbook-signature"
    req.method, req.path

    hook.respond(500)  # the next request gets 500
    hook.respond(500, times=3)  # the next three
    hook.respond(403, body="no_service")  # a Slack-like error word
    hook.respond(200, delay=2.0)  # answer late (to try a time limit)
    hook.respond(307, headers={"Location": "http://127.0.0.1:1/x"})
    hook.set_default(500)  # everything from now on
    hook.reset()  # forget requests and queued answers
```

Answers queued with `respond` are used in order, one per request, whatever the path; when the
queue is empty the default (`200 ok`) is used. `hook.requests` is every request so far (a copy).
`tests/fake_webhook/notices.py` has `make_notice(...)` to build a `Notice` with plain defaults.
No request ever leaves the machine.

## 8. After a notice was lost

A notice is not retried (section 2), so a lost one becomes a failure item (kind `notify`, one per
destination: `slack` or `generic`). This section says when that item goes, what stays red, and why.
The code is `clear_delivered_notify_items` and the exit code in `src/advisory_runbook/scheduled.py`;
`docs/scheduled.md` section 5 and `docs/state.md` section 8.3 have the surrounding rules.

### 8.1 The decision

1. **An item goes when a later send to its destination worked.** That is the rule from before: the
   only way to know a destination works again is a send that arrives.
2. **A send later in the same run counts.** After the failures Issue is written, two kinds of notice
   go out: "a failures Issue was made" (`failure_issue`) and the 24-hour reminder
   (`failure_renotify`). If every one of them sent to a destination arrived, the `notify` items of
   that destination are dropped from the record at the end of the run, the ones of this run and the
   ones carried over from an earlier run. Three conditions, all of them:
   * the failures Issue was written in this run (the items are already in its body, so nothing is
     hidden by dropping them from the record);
   * every notice sent to that destination after it arrived (one `failed` among them keeps the
     items; so does no notice at all);
   * only that destination: Slack arriving does not clear the generic webhook's items, and the
     other way round. Items of other kinds are never touched.
3. **The run is still red.** The exit code is 8 when the saved record has an item, or when a notice
   was lost in this very run. A run that dropped its items is red all the same; the next run, with
   nothing failing, is green, and the failures Issue is closed with a "recovered" comment then.

### 8.2 Why

* Before, the notices about the failures Issue were sent and could arrive, but the arrival was
  thrown away: the items stayed until a notice about a *new event* reached that destination, and
  there is no limit to how long a quiet period can last. A red run that repeats every six hours
  stops being looked at, and a real new failure then hides in it.
* The ground for dropping an item is the same as before (a send that arrived); nothing is guessed.
* Nothing is silenced. Before an item is dropped it is in the failures Issue, and a notice pointing
  at that Issue reached the same destination. The run is red, and the Issue stays open until the
  next run.
* No new kind of notice, no change to the body the generic webhook receives, no extra send.

### 8.3 What stays as it was

* A failures Issue that is already open sends no "a failures Issue was made" notice. Items then go
  only in a run where the reminder arrives, and a reminder is sent once per item.
* A destination that stays broken stays red. Fixing it, or removing its secret (it is then no
  longer configured), is what ends the red.

### 8.4 Forms not taken

* **Keep it as it was** (drop an item only after a notice about a new event arrived): the quiet-period
  red above, with the evidence in hand and thrown away.
* **Send a "the destination works again" notice every run** while an item stays: that is a new kind
  of notice, visible to whoever receives the generic webhook, and it needs a decision about
  `schema_version` (section 4.1). A receiver that answers non-2xx but posts anyway would collect one
  every run. Left for a decision of its own, if the red is still long after this change.
* **Drop an item after a time or a number of runs**: it would record "no failure" without having
  observed that the destination works.
* **Make a run green when only a notice failed**: with Slack broken, GitHub's own failure message
  is the only one left; hiding the run hides the failure.
