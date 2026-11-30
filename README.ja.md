# advisory-runbook

[English](README.md) | 日本語

> この手順書は公式アドバイザリをもとに自動生成した判断の補助です。正確さは保証しません。最終的な判断は、根拠のリンク先の原文を確認したうえで行ってください。

## 目的

脆弱性を修正したバージョンアップが発表されたとき、既存システムで攻撃が成立しうるか(緊急対応が必要か)を調べるには、「何を、どう確認すればいいか」が要ります。この手間を減らすため、公式のリリース情報の更新をきっかけに、確認項目と確認方法を手順書として自動で提示するツールです。対象は nginx、Apache httpd、PHP、Node.js です。

既存の脆弱性スキャナーは「該当バージョンかどうか」までしか出しません。このツールは、成立条件を自分の構成で確かめる手順を出す点で役割が異なります。

- 根拠は公式情報のみ(ブログなどの二次情報は使いません)
- ツールは緊急度を判定しません。判定基準を示し、判断は人が行います
- 成立条件が読み取れない場合は、推測せず「要確認」と出します

詳しくは [docs/spec.md](docs/spec.md) を参照してください(`docs/` の資料の多くは日本語で書かれています)。

## 導入

### 必要なもの

- GitHub のアカウント。ツールを動かす新しい**非公開**リポジトリを置くためです(そのリポジトリの Actions と Issue を使います)。
- Claude のログインの道。次の**ちょうど 1 つ**: OAuth トークン(`claude setup-token` で作る。Claude のサブスクリプションが要ります)・API キー・Bedrock・Vertex・Foundry(下の「Bedrock・Vertex・Foundry を使う」)。
- 任意: Slack の Incoming Webhook・汎用 Webhook の受け口。

### 手順

1. GitHub で、新しい**非公開**リポジトリを作り、空のままにします(README やライセンスを足しません)。
2. このツールを clone して、そのリポジトリへ push します。fork は使いません。公開リポジトリの fork は公開で、fork 単独では可視性を変えられないためです(GitHub「About forks」: <https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/working-with-forks/about-forks>)。`<upstream-repository-URL>` は、このツールの公開リポジトリのアドレスです。コマンドは次のとおりです。

```
git clone <upstream-repository-URL> advisory-runbook
cd advisory-runbook
git remote set-url origin <your-private-repository-URL>
git push -u origin main
```

3. シークレットを設定します(下の「シークレットと変数」): Claude のログインと、使うなら Slack か汎用 Webhook。定期実行は push のときから自動で動き始めます。シークレットが揃う前に動いた回は赤で終わり、失敗用 Issue が立ちます(シークレットが揃ったあとの回で、自動で閉じます)。避けるには、この手順を、2 の push の前に、空のリポジトリで済ませます。
4. 最初の実行: Actions の画面で `scheduled` →「Run workflow」。公開済みの分を記録するだけで、Issue も Claude の呼び出しも出しません。
5. 1 件試す: `manual` →「Run workflow」で、製品とリリースを指定します(nginx 1.30.3 が [docs/first-run.md](docs/first-run.md) の例です)。Claude を 1 回呼び、Issue を 1 つ作ります。各手順で何を見るかは [docs/first-run.md](docs/first-run.md) にあります。

### 更新の取り込み

このツールの改善を自分のリポジトリへ取り込むには、このツールのリポジトリを `upstream` として足し、取得して、その `main` をマージします。

```
git remote add upstream <upstream-repository-URL>
git fetch upstream
git merge upstream/main
```

そのあとは、いつもどおり push します。更新と同じファイルを自分でも変えていた場合(たとえば `cron` の行)は、Git が衝突の解消を求めます。記録のブランチ `advisory-runbook-state` はこの取り込みと関係なく、そのままにします。

### かかる費用

- Claude: 手順書を作るたびに Claude の使用量を使います。1 回の実行で、新着のイベントの数だけ呼びます(新着が無い回は呼びません)。トークンなら契約のサブスクリプションの使用量、API キーなら API の課金になります。
- GitHub Actions: 非公開リポジトリでは、実行のたびに、GitHub のプランに含まれる計算の枠を使います。枠は、分の数ではなく、プランごとの金額で GitHub が示しています。金額と、使い切ったときの扱いは GitHub の頁にあります: <https://docs.github.com/en/billing/managing-billing-for-your-products/managing-billing-for-github-actions/about-billing-for-github-actions>。
- このツールはどちらも測っていないので、この README は数を書きません。

### コードが GitHub の外にある場合

このツールは、あなたのコードやサーバーを読みません。4 製品の公式の公開情報だけを読みます。したがって、コードが GitLab などにあっても、このツールだけを非公開の GitHub リポジトリで動かせます。通知は Slack や汎用 Webhook で受け取れます(下の「通知」)。GitLab そのものには対応しません(そのための workflow はありません)。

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

CI(`.github/workflows/ci.yml`)は、workflow のファイルを actionlint でも検査します。actionlint は版を固定して取り、固定した SHA-256 と照らしてから走らせます。版を変えるときは [docs/ci.md](docs/ci.md) の 10-3 節を見てください。

## 使い方

GitHub Actions で動かします。リポジトリにこのツールを置き、シークレットを設定すると、公式のリリース情報を定期的に調べ、セキュリティ修正を含む新しいリリースが出たときだけ、確認手順書を GitHub の Issue として出します。実際に動かす最初の手順は [docs/first-run.md](docs/first-run.md) にあります(先にそれを読んでください)。

### 仕組み

1 回の定期実行の流れ:

1. 4 製品(nginx・Apache httpd・PHP・Node.js)の公式情報を取り、処理済みの記録と比べて新着を出す(取得に失敗した製品は記録を変えず、次回もう一度取る)
2. 新着のイベントごとに、Claude Code(`claude -p`)で手順書を作り、検証する(検証に落ちた手順書は Issue にしない)
3. リリース 1 つにつき Issue を 1 つ作る。すでにあるアドバイザリの更新は、その Issue へのコメントで足す。Issue を作った後でアドバイザリの中身が変わったときも、その変化をコメントで足す。古い Issue を新しい Issue で置き換えて閉じるときは、閉じる古い Issue に新しい Issue の URL をコメントで残す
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

- **認証は 1 つだけ。** `CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN`(workflow は設定しません)のうち 2 つ以上、またはその 1 つと、渡したクラウドの変数(次の節)があると、黙って優先順位の上の物が勝って API の課金になりうるため、Claude を呼ばずに失敗(赤)にします。1 つも無いときも同じです(取得と検知は走り、失敗用 Issue に載ります)。
- Bedrock・Vertex・Foundry で認証する場合の変数は、既定では Claude の子のプロセスに渡しません。渡し方と、ログインの道としての数え方は次の節に書きます。
- 値はログにも Issue にも通知にも出しません。

### Bedrock・Vertex・Foundry を使う

これらのクラウドの変数は、既定では子の Claude に渡しません。使うときは、自分の workflow の `run-scheduled` か `run-manual` の呼び出し(手元で確かめるなら `runbook`)に、変数ごとに 1 回ずつ `--pass-env <名>` を足します。

```
python -m advisory_runbook run-scheduled \
  --state-dir "$RUNNER_TEMP/record" --out-dir "$out" \
  --pass-env CLAUDE_CODE_USE_BEDROCK \
  --pass-env AWS_REGION
```

- 渡すのは名前だけです。値は、その呼び出しの手順の `env:` に置きます(秘密なら `secrets.…` から)。名前の横には書かず、ログにも出ません。このツールの workflow には、これらの変数は 1 つも書いてありません。
- **クラウドの変数は、ログインの道の 1 つとして数えます。** `--pass-env` で渡した `CLAUDE_CODE_USE_BEDROCK`・`CLAUDE_CODE_USE_VERTEX`・`CLAUDE_CODE_USE_FOUNDRY` のうち、値が空でない物は、合わせて 1 つのログインの道です。`CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN` と合わせて**ちょうど 1 つ**でなければ、Claude を呼ばずに失敗(赤)にします。クラウドは Claude Code の優先順位で最上位なので、サブスクリプションのトークンを並べて置くと、黙って別の課金の道になるためです。したがって Bedrock で動かすときは、OAuth トークンと API キーを置かず、`CLAUDE_CODE_USE_BEDROCK` と AWS の資格情報の変数を `--pass-env` で渡します。ログインの道として数えるのはクラウドを選ぶ変数だけで、AWS の資格情報の変数は Claude が Bedrock に届くために渡すもので、数えません。渡さない物は Claude に届かず、数えません。
- 渡せない名があります(たとえば `DISABLE_UPDATES`。Claude Code をそのままに保つため、ツールが固定しています)。渡そうとすると、Claude を呼ぶ前に、引数の誤り(終了コード 64)で止まります。`NAME=<値>` の形は受け付けません。
- 公式の頁が挙げている名。Amazon Bedrock: `CLAUDE_CODE_USE_BEDROCK` で有効にします。`AWS_REGION` は、AWS のプロファイルに地域が無いとき、または上書きしたいときだけ要ります。資格情報は AWS SDK の既定の探し方で取ります(たとえば `AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY`・`AWS_SESSION_TOKEN`、または `AWS_BEARER_TOKEN_BEDROCK`)。Google Vertex AI: `CLAUDE_CODE_USE_VERTEX`・`CLOUD_ML_REGION`・`ANTHROPIC_VERTEX_PROJECT_ID`。資格情報は `GOOGLE_APPLICATION_CREDENTIALS` で、これは runner の上に在る必要がある資格情報のファイルの路です。Microsoft Foundry: `CLAUDE_CODE_USE_FOUNDRY`・`ANTHROPIC_FOUNDRY_RESOURCE`(または `ANTHROPIC_FOUNDRY_BASE_URL`)・`ANTHROPIC_FOUNDRY_API_KEY`。出典はこの README ではなく次の公式の頁です。残りはそちらを読んでください: <https://code.claude.com/docs/en/amazon-bedrock>・<https://code.claude.com/docs/en/google-vertex-ai>・<https://code.claude.com/docs/en/microsoft-foundry>。

### Claude Code の版

workflow は Claude Code を `2.1.332` に固定して入れます(配布元の署名つきの manifest で署名と SHA256 を確かめてから入れ、`curl … | bash` は使いません)。更新するときは、`scheduled.yml` と `manual.yml` の `CLAUDE_CODE_VERSION` を変え、[docs/claude-invocation.md](docs/claude-invocation.md) の確認をやり直してください。

- **許す組み込みのプラグインは、この版に結び付いています。** 組み込みのプラグイン(`cc-plugin-*`)を外す公式の方法は無いため、Claude Code 2.1.332 の本物の起動の記録に載った 5 つの名(`cc-plugin-agents-md`・`cc-plugin-easel`・`cc-plugin-plugin-authoring`・`cc-plugin-privacy`・`cc-plugin-telemetry`)と、このツール自身のプラグインだけを、字どおりの完全一致で許します。それ以外のプラグインが起動の記録に出たら、結果を採らず、手順書は失敗として扱い、Issue を作りません。許す物のうち何個が出るかは呼び出しごとに変わりえますが、それは通ります。**Claude Code の版を上げるときは、この一覧を見直してください**。`claude plugin list`・`claude plugin details` と本物の起動の記録を取り直します(`src/advisory_runbook/runbook/claude.py` の `BUILTIN_PLUGINS`・[docs/claude-invocation.md](docs/claude-invocation.md) の 11 節)。
- 起動の記録の検査が通ると、標準エラー出力に名前だけの 1 行が出ます(`advisory_runbook: claude start record check passed: tools=… mcp_servers=<数> plugins=…`)。値も会話の本文も含みません。見方は [docs/first-run.md](docs/first-run.md) にあります。

### 通知

通知は、Issue を作ったとき・更新のコメントを書いたとき・失敗用 Issue を作ったとき・失敗が 24 時間続いたときに送ります。更新のコメントは、アドバイザリを載せた Issue への更新のほか、Issue を作った後に見つかったアドバイザリの変化(上の 3)でも書きます。どちらもイベントごとに通知は 1 通で、コメントが書けなかった回は通知が出ません(そのイベントは失敗になり、次の回に書かれます)。すでにあった Issue やコメントについては、もう一度は送りません。通知は要約と Issue の URL だけです(手順書の全文は送りません)。

- Slack(`SLACK_WEBHOOK_URL`)と汎用 Webhook(`GENERIC_WEBHOOK_URL`)。送り先のシークレットが無ければ、何も送らず、失敗にもなりません。
- **どの送り先も設定しないときは、メールは GitHub の Issue 通知で届きます**(リポジトリを Watch している人へ)。メールの送信は実装していません。
- 通知の形と署名の計算、送り先の足し方は [docs/notify.md](docs/notify.md)。通知が失敗しても、処理済みの記録は進み、失敗は失敗用 Issue に載ります(再試行はしません)。1 回の実行が、ある送り先へ送った失敗用 Issue についての通知がすべて届いたときは、その回のうちに、その送り先の通知の失敗の項目を記録から外します。通知を落とした回は、それでも赤で終わり、次の回に何も失敗していなければ緑に戻って、失敗用 Issue を閉じます。送り先が直らぬ間は、その送り先への通知が落ち続け、赤が続きます(同じ資料の 8 節)。

### 記録のブランチ

処理済みの記録(`state.json`)と失敗の記録(`failures.json`)は、既定のブランチではなく、専用のブランチ `advisory-runbook-state` にコミットします。workflow が既定のブランチへ書くと、手元のブランチと毎回分かれて push が通らなくなるためです。ブランチが無ければ、最初の実行が空の履歴から作ります。コミットは、記録が変わった回だけです。形は [docs/state.md](docs/state.md)。

### Issue と手順書

- Issue の題・ラベル(`advisory-runbook`・`product:<製品>`・`needs-review`・`unverified-command`・`advisory-update`)・見えない印・二重作成の防ぎ方・長い手順書の分け方は [docs/issue.md](docs/issue.md)。
- 手順書の構成と、ルール集にないコマンドの「未検証のコマンド」の目印は [docs/runbook-markdown.md](docs/runbook-markdown.md)・[docs/rules-format.md](docs/rules-format.md)。
- 本文に出る `@名前`・`#番号` などは、インラインコードで囲んで、メンションやリンクにならないようにします。囲みの中で本当に働かないかは、本物の GitHub で確かめる項目です([docs/first-run.md](docs/first-run.md))。
- GitHub Enterprise Server では、環境変数 `GITHUB_API_URL` が `https://<host>/api/v3` の形になります(https だけ使えます)。

### 失敗が出たとき

- 失敗用 Issue(ラベル `advisory-runbook-failure`)は開いている物が 1 つだけです。直ると「回復した」とコメントして閉じます。
- 同じイベントの手順書の生成が 3 回続けて失敗すると、Claude を呼ばず、失敗用 Issue に「要人手」として載せます。解き方は [docs/first-run.md](docs/first-run.md) の「要人手の解き方」(How to clear a stuck event)。
- 見る所と、報告の前に集める物は [docs/first-run.md](docs/first-run.md) の「失敗したとき」(When it fails)。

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
| [docs/claude-invocation.md](docs/claude-invocation.md) | `claude -p` の呼び方と検査(組み込みのプラグインを含む) |
| [docs/variance.md](docs/variance.md) | 同じ入力で手順書を何度か作らせたときのぶれの計測 |
| [docs/judgment-tests.md](docs/judgment-tests.md) | Docker のコンテナでの判定テスト(手で走らせる・CI では走らせない) |
| [docs/release-checklist.md](docs/release-checklist.md) | リポジトリを公開に切り替える前に、管理者が確かめる項目 |
| [docs/carryover-03.md](docs/carryover-03.md) | 前の段から持ち越した 13 件の処置(理由と、どこで直したか) |

### 保守する人向けの道具

- `python -m tools.history_scan --repo . --words-file <リポジトリの外に置いた語の一覧> [-o <出力>]` は、履歴のすべての commit を、語・絶対路・メールアドレス・秘匿値の形について走査します。終了コード 0 が「見つからず」です。語の一覧そのものが走査に当たるため、一覧はリポジトリの外に置きます。
- `tools/variance.py` と `tools/variance_run.py` は、繰り返しの実行を数え、走らせます。[docs/variance.md](docs/variance.md) を見てください。

## 利用者への注意(公開範囲)

このツールは**非公開**リポジトリで運用することを推奨します。作られる Issue から、使っている製品や対応中の脆弱性が読み取れるためです。題に製品とリリースが出て、本文の手順書がそのアドバイザリの確認項目を書いています。公開リポジトリでは、誰でもそれを読めます。このリポジトリ自体はオープンソースです。この注意は、ツールを動かす側のリポジトリについてです。

## セキュリティ

このツール自体の脆弱性を報告するときは、[SECURITY.md](SECURITY.md) に従ってください(GitHub の非公開の脆弱性の報告)。

## ライセンス

MIT([LICENSE](LICENSE))

このリポジトリの試験データの一部は、第三者の公式の本文をもとにしています。出どころ・利用条件・添えるべき表示は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) にあります。

英語の README([README.md](README.md))の冒頭の免責の英文は、このプロジェクトによる訳です。固定の原文は、この README の冒頭の日本語の文です。
