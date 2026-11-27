# advisory-runbook

> この手順書は公式アドバイザリをもとに自動生成した判断の補助です。正確さは保証しません。最終的な判断は、根拠のリンク先の原文を確認したうえで行ってください。

## 目的

脆弱性を修正したバージョンアップが発表されたとき、既存システムで攻撃が成立しうるか(緊急対応が必要か)を調べるには、「何を、どう確認すればいいか」が要ります。この手間を減らすため、公式のリリース情報の更新をきっかけに、確認項目と確認方法を手順書として自動で提示するツールです。対象は nginx、Apache httpd、PHP、Node.js です。

既存の脆弱性スキャナーは「該当バージョンかどうか」までしか出しません。このツールは、成立条件を自分の構成で確かめる手順を出す点で役割が異なります。

- 根拠は公式情報のみ(ブログなどの二次情報は使いません)
- ツールは緊急度を判定しません。判定基準を示し、判断は人が行います
- 成立条件が読み取れない場合は、推測せず「要確認」と出します

詳しくは [docs/spec.md](docs/spec.md) を参照してください。

## 開発

```
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements-dev.txt
.venv/bin/pip install --no-deps -e .
.venv/bin/ruff check . && .venv/bin/mypy --strict && .venv/bin/pytest
```

依存の固定は pip-tools(`pip-compile`)で行い、`requirements.txt`(実行に必要なもの)と `requirements-dev.txt`(開発用を含む)に置いています。pip-tools は開発用の依存には含めず、固定を作り直すときだけ別に入れます。

```
pip install pip-tools
pip-compile --generate-hashes --strip-extras -o requirements.txt pyproject.toml
pip-compile --generate-hashes --strip-extras --extra dev -o requirements-dev.txt pyproject.toml
```

## 使い方

GitHub Actions で動かします。リポジトリにこのツールを置き、シークレットを設定すると、公式のリリース情報を定期的に調べ、セキュリティ修正を含む新しいリリースが出たときだけ、確認手順書を GitHub の Issue として出します。実際に動かす最初の手順は [docs/first-run.md](docs/first-run.md) にあります(先にそれを読んでください)。

### 仕組み

1 回の定期実行の流れ:

1. 4 製品(nginx・Apache httpd・PHP・Node.js)の公式情報を取り、処理済みの記録と比べて新着を出す(取得に失敗した製品は記録を変えず、次回もう一度取る)
2. 新着のイベントごとに、Claude Code(`claude -p`)で手順書を作り、検証する(検証に落ちた手順書は Issue にしない)
3. リリース 1 つにつき Issue を 1 つ作る。すでにあるアドバイザリの更新は、その Issue へのコメントで足す
4. 通知(Slack・汎用 Webhook)を送る
5. 失敗があれば、失敗用 Issue を 1 つだけ立てて(続く間は本文だけを書き換える)、実行を赤で終える
6. 成功したイベントだけ、処理済みの記録を進める

道具を置いて**最初の実行**は、公開済みの分を記録するだけで、Issue も Claude の呼び出しも出しません。

### 定期実行と手動実行

| 口 | workflow | 中身 |
| --- | --- | --- |
| 定期実行 | `.github/workflows/scheduled.yml`(既定は 6 時間おき・手動でも起動できる) | `python -m advisory_runbook run-scheduled --state-dir <記録のブランチの置き場> --out-dir <作業用> --lang ja` |
| 手動実行 | `.github/workflows/manual.yml`(Actions の「Run workflow」) | `python -m advisory_runbook run-manual --product php --version 8.4.28 --out-dir <作業用>` |

- 手動実行は、製品(nginx・apache・php・node のどれか)と版(`8.4.28` のような 3 つの数字)を指定して、そのリリースの手順書と Issue を作ります。導入時の動作確認と、取りこぼしの補完に使います。**処理済みの記録には触れません**。
- 2 つの workflow は同時には走りません(同じ組で、走り中の物は止めず、次が待ちます)。
- 配線と各段のファイルは [docs/scheduled.md](docs/scheduled.md)、終了コードの表もそこ(6 節)です。終了コード 8(失敗がある・続いている)で workflow を赤にし、GitHub の Actions の失敗の通知を最後の砦にします。

### 実行の頻度を変える

`.github/workflows/scheduled.yml` の `cron` の行を編集します(行の上に「ここを変えると頻度が変わる」と注記があります)。既定は `23 */6 * * *`(6 時間おき・UTC)です。公開リポジトリでは、60 日間リポジトリの動きが無いと定期実行が自動で無効になります。無効になったら Actions の画面で有効にし直してください。

### シークレットと変数

リポジトリの Settings →「Secrets and variables」→ Actions で設定します。

| 名 | 種別 | 要るか | 使い道 |
| --- | --- | --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | シークレット | 認証は**どちらか 1 つ** | `claude setup-token` で作るトークン(1 年で切れる。サブスクリプションが要り、作った人の契約に結び付く) |
| `ANTHROPIC_API_KEY` | シークレット | 同上 | API キー(API の課金になる) |
| `SLACK_WEBHOOK_URL` | シークレット | 任意 | Slack の Incoming Webhook の URL |
| `GENERIC_WEBHOOK_URL` | シークレット | 任意 | 汎用 Webhook の URL |
| `GENERIC_WEBHOOK_SECRET` | シークレット | 任意 | あれば、本文の HMAC-SHA256 をヘッダーに付ける |
| `ADVISORY_RUNBOOK_LANG` | 変数 | 任意(既定 `ja`) | 手順書・Issue・通知の言語(`ja` か `en`) |

`GITHUB_TOKEN` は Actions が自動で渡します(設定は要りません)。権限は workflow が `issues: write` と、記録のブランチへの push に要る `contents: write`(手動実行は `contents: read`)だけを明記しています。詳しくは [docs/ci.md](docs/ci.md) の 10 節。

- **認証は 1 つだけ。** `CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN`(workflow は設定しません)のうち 2 つ以上があると、黙って優先順位の上の物が勝って API の課金になりうるため、Claude を呼ばずに失敗(赤)にします。1 つも無いときも同じです(取得と検知は走り、失敗用 Issue に載ります)。
- Bedrock・Vertex・Foundry で認証する場合の変数は、既定では Claude の子のプロセスに渡しません。渡す名の指定(`runbook/claude.py` の `ClaudeConfig.pass_env_names`)はコードにありますが、コマンドラインと workflow にはまだ口がありません。使うなら workflow とコードの変更が要ります。
- 値はログにも Issue にも通知にも出しません。

### Claude Code の版

workflow は Claude Code を `2.1.332` に固定して入れます(配布元の署名つきの manifest で署名と SHA256 を確かめてから入れ、`curl … | bash` は使いません)。更新するときは、`scheduled.yml` と `manual.yml` の `CLAUDE_CODE_VERSION` を変え、[docs/claude-invocation.md](docs/claude-invocation.md) の確認をやり直してください。

### 通知

通知は、Issue を作ったとき・更新のコメントを書いたとき・失敗用 Issue を作ったとき・失敗が 24 時間続いたときに、要約と Issue の URL だけを送ります(手順書の全文は送りません)。

- Slack(`SLACK_WEBHOOK_URL`)と汎用 Webhook(`GENERIC_WEBHOOK_URL`)。送り先のシークレットが無ければ、何も送らず、失敗にもなりません。
- **どの送り先も設定しないときは、メールは GitHub の Issue 通知で届きます**(リポジトリを Watch している人へ)。メールの送信は実装していません。
- 通知の形と署名の計算、送り先の足し方は [docs/notify.md](docs/notify.md)。通知が失敗しても、処理済みの記録は進み、失敗は失敗用 Issue に載ります(再試行はしません)。

### 記録のブランチ

処理済みの記録(`state.json`)と失敗の記録(`failures.json`)は、既定のブランチではなく、専用のブランチ `advisory-runbook-state` にコミットします。workflow が既定のブランチへ書くと、手元のブランチと毎回分かれて push が通らなくなるためです。ブランチが無ければ、最初の実行が空の履歴から作ります。コミットは、記録が変わった回だけです。形は [docs/state.md](docs/state.md)。

### Issue と手順書

- Issue の題・ラベル(`advisory-runbook`・`product:<製品>`・`needs-review`・`unverified-command`・`advisory-update`)・見えない印・二重作成の防ぎ方・長い手順書の分け方は [docs/issue.md](docs/issue.md)。
- 手順書の構成と、ルール集にないコマンドの「未検証のコマンド」の目印は [docs/runbook-markdown.md](docs/runbook-markdown.md)・[docs/rules-format.md](docs/rules-format.md)。
- 本文に出る `@名前`・`#番号` などは、インラインコードで囲んで、メンションやリンクにならないようにします。囲みの中で本当に働かないかは、本物の GitHub で確かめる項目です([docs/first-run.md](docs/first-run.md))。
- GitHub Enterprise Server では、環境変数 `GITHUB_API_URL` が `https://<host>/api/v3` の形になります(https だけ使えます)。

### 失敗が出たとき

- 失敗用 Issue(ラベル `advisory-runbook-failure`)は開いている物が 1 つだけです。直ると「回復した」とコメントして閉じます。
- 同じイベントの手順書の生成が 3 回続けて失敗すると、Claude を呼ばず、失敗用 Issue に「要人手」として載せます。解き方は [docs/first-run.md](docs/first-run.md) の「要人手の解き方」。
- 見る所と、報告の前に集める物は [docs/first-run.md](docs/first-run.md) の「失敗したとき」。

### 資料の一覧

| 資料 | 内容 |
| --- | --- |
| [docs/spec.md](docs/spec.md) | 仕様 |
| [docs/first-run.md](docs/first-run.md) | 初回の確かめの手順(管理者が手で行う) |
| [docs/ci.md](docs/ci.md) | GitHub Actions・認証・REST・Slack の公式の確かめと、workflow の決め |
| [docs/scheduled.md](docs/scheduled.md) | 定期実行・手動実行の配線と終了コード |
| [docs/state.md](docs/state.md) | 処理済みの記録・失敗の記録・新着の検知 |
| [docs/issue.md](docs/issue.md) | Issue の作り方 |
| [docs/notify.md](docs/notify.md) | 通知(Slack・汎用 Webhook) |
| [docs/sources.md](docs/sources.md) | 公式情報の取得元の確かめ |
| [docs/claude-invocation.md](docs/claude-invocation.md) | `claude -p` の呼び方と検査 |

## 利用者への注意(公開範囲)

利用者には非公開リポジトリでの運用を推奨します。その理由は #04 で足します。

## ライセンス

MIT([LICENSE](LICENSE))
