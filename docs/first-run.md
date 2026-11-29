# 初回の確かめ(本物の GitHub で、管理者が手で行う)

この手順は、このツールを本物の GitHub に置いて動かす最初の確認です。**開発側では実行しません**(本物の GitHub・Slack・`claude -p` へは一度も送っていません)。開発側の試験は、偽の `claude`・偽の GitHub API・偽の Webhook の受け口だけで行っています。ここで確かめるのは、その偽物では確かめられなかった事です。

- 手順は 1 → 5 の順です。1〜3 は Claude を呼びません。**本物の `claude -p` が走るのは、4 の手動実行の 1 回だけ**です(理由は次の節)。
- 結果は、各手順の「合格の目安」と照らして見ます。外れたら 5 の「失敗したとき」へ。
- 公式の頁の字を根拠にした事と、公式に書かれておらず実機で初めて分かる事は、`docs/ci.md` に分けてあります。この手順の最後(8 節)に、実機で確かめる項目と手順の対応表があります。

## 本物の `claude -p` が 1 回だけになる理由

| 手順 | Claude の呼び出し | 理由 |
| --- | --- | --- |
| 3 初回の定期実行 | **0 回** | 道具の初回は、公開済みのセキュリティリリースを「処理済み」として記録するだけで、イベントを出しません(`docs/state.md` 2 節)。イベントが 0 件なので、手順書を作る段が動きません。Issue も作りません |
| 4 手動実行(nginx 1.30.3) | **1 回** | 手動実行は名指した 1 つのリリースだけを、1 イベントとして処理します。1 イベントにつき、手順書を作る呼び出しは 1 回で、再試行はしません |
| 5 失敗の道の確かめ(任意) | 0 回 | 認証のシークレットが無い回は Claude を呼びません(`docs/scheduled.md` 5 節) |

守られる条件が 2 つあります。

- **手順の間に、公式が新しいセキュリティ修正を出していないこと。** 定期実行(cron)は 6 時間おきに自動で動きます。3 の後・4 の前に本物の新着があれば、その回は本物の運用として Claude が呼ばれます。手順の外の呼び出しで、異常ではありません。気になるなら、4 が済むまで Actions の画面で `scheduled` を無効にしておけます(再び有効にするのは 7 節)。
- **4 を 2 回走らせないこと。** 同じ版を 2 回走らせれば、2 回目は印の付いた Issue を見つけて Claude を呼びません(`already_there=1`)が、1 回目が失敗して Issue ができていなければ、もう 1 回呼ばれます。

## 用意する物

- GitHub のリポジトリの管理者の権限(シークレット・変数・Actions の設定を変えられる)
- Claude のサブスクリプション(Pro・Max・Ultra・Team・Enterprise のどれか)**または** Anthropic の API キー。**どちらか 1 つだけ**を使います
- (任意)Slack のワークスペースの、Incoming Webhook を作れる権限
- (任意)汎用 Webhook の受け口

リポジトリは**非公開を推奨**します(Issue から、使っている製品や対応中の脆弱性が読み取れるため)。

## 1. push

あなたの端末から、このリポジトリを GitHub へ push します(開発側は GitHub の資格情報を持たず、push しません)。

- `.github/workflows/scheduled.yml`・`manual.yml`・`ci.yml` が**既定のブランチ**に載ること。定期実行も、手動実行の「Run workflow」ボタンも、既定のブランチにある workflow だけが対象です([公式: 手動実行](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)・[公式: schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows))。
- **順序の注意**: push した時点から、定期実行は 6 時間おきに動き始めます。シークレット(2)が無いうちに動いた回は、認証が無いため赤で終わり、失敗用 Issue が立ちます(害は無く、シークレットを置いた後の回で自動で閉じます)。避けたいなら、先に空のリポジトリを作って 2 を済ませてから push するか、push 後すぐに Actions の画面で `scheduled` を無効にしてください。
- push のあと、Actions の画面に `ci` が動きます。**合格の目安**: `ci` が緑(Python 3.12 と 3.13。外部の action の版を上げた確認も兼ねます。`docs/ci.md` の R19)。3.12 の側には、workflow のファイルを検査する `actionlint` の 2 手順(`Install actionlint (pinned and verified)` と `actionlint`)も入っています。前者は、固定した SHA-256 と照らしてから取り出す手順です(`docs/ci.md` 10-3 節)。

## 2. シークレットと変数

リポジトリの Settings →「Secrets and variables」→ Actions で設定します([公式: シークレット](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)・[公式: 変数](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-variables))。シークレットは「New repository secret」、変数は「Variables」タブの「New repository variable」です。

| 名 | 種別 | 要るか | 中身 |
| --- | --- | --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | シークレット | 認証は**どちらか 1 つ** | 手元で `claude setup-token` を実行して作る 1 年のトークン(下) |
| `ANTHROPIC_API_KEY` | シークレット | 同上 | Anthropic の API キー(API の課金になります) |
| `SLACK_WEBHOOK_URL` | シークレット | 任意 | Slack の Incoming Webhook の URL(下) |
| `GENERIC_WEBHOOK_URL` | シークレット | 任意 | 汎用 Webhook の URL(`docs/notify.md` 4 節) |
| `GENERIC_WEBHOOK_SECRET` | シークレット | 任意 | あれば本文の HMAC-SHA256 をヘッダーに付けます |
| `ADVISORY_RUNBOOK_LANG` | 変数 | 任意 | `ja`(既定)か `en`。手順書・Issue・通知の言語 |

**認証は 1 つだけ。** `CLAUDE_CODE_OAUTH_TOKEN` と `ANTHROPIC_API_KEY`(と、設定しない前提の `ANTHROPIC_AUTH_TOKEN`)のうち 2 つ以上が設定されていると、黙って API キーが勝って API の課金になるため、Claude を呼ばずに失敗(赤)にします。`--pass-env` で渡した Bedrock・Vertex・Foundry の変数(`CLAUDE_CODE_USE_*`)も、合わせて 1 つの認証として数えます(シークレットと併せて 2 つ以上なら同じく失敗)。1 つも無いときも同じく赤です。どちらの場合も取得と検知は走り、失敗用 Issue に載ります。

### Claude のトークン

- サブスクリプションなら、手元の端末で `claude setup-token` を実行します。端末に 1 年のトークンが表示されます(保存はされません)。それを `CLAUDE_CODE_OAUTH_TOKEN` に貼ります。サブスクリプションが要り、トークンは実行した人の契約に結び付きます(公式: <https://code.claude.com/docs/en/authentication>)。
- 複数のリポジトリで共有するなら、公式の頁は API キーを勧めています。
- トークンは 1 年で切れます。切れると認証の失敗として失敗用 Issue に出るので、作り直して置き換えます。

### Slack の Incoming Webhook(任意)

公式の手順(<https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks>)に従います。Slack アプリを作り(Create New App)、Incoming Webhooks を有効にし、「Add New Webhook to Workspace」で投稿先のチャンネルを選ぶと、`https://hooks.slack.com/services/…` の URL ができます。この URL が秘密です(公開のリポジトリや Issue に貼らない)。

### 設定の確認

- どのシークレットも、Actions のログには値が出ません(出さない作りです)。**設定したのに効かない**ときは、名前の綴りだけを見ます(大文字・小文字・前後の空白)。
- Bedrock・Vertex・Foundry で認証する場合は、この手順の対象外です(README の「認証」の節)。

## 3. 初回の定期実行を手動で起動する

Actions →「scheduled」→「Run workflow」(既定のブランチ)→ 実行。**この回は Claude も Issue も 0 のはず**です。

### 合格の目安(Actions のログ)

実行の中の手順ごとに、次の行を探します。

| 手順(ログの見出し) | 見る行 | 何を確かめるか |
| --- | --- | --- |
| `Install Claude Code (pinned and verified)` | 最後の行 `claude --version: 2.1.332 (Claude Code)` | 署名と SHA256 の検査を通り、直に取ったバイナリが `claude install` 無しで動く(R1・R2・R15)。外れると `::error::` で止まります |
| `Check out the record branch` | `the record branch does not exist yet: starting it from an empty history` | 記録のブランチが無いので、空の履歴から作る |
| `Run` | `advisory_runbook: scheduled run: events=0 claude_called=0 issues_created=0 comments=0 already_there=0 not_run=0 notices_sent=0 notices_failed=0 failing_items=0 state_written=true events_recorded=0` と、その次の `run-scheduled exit code: 0` | **`events=0`・`claude_called=0`・`issues_created=0`・`failing_items=0`**、道具の初回なので `state_written=true` |
| `Push the record` | `pushed the record to advisory-runbook-state` | 記録のブランチへの push が通る(R7・R16) |
| `Check that Claude Code did not change version` | `claude --version: 2.1.332 (Claude Code)` | 実行中に版が動かない(R3) |

実行全体が**緑**であること。

### 合格の目安(ブランチの中身)

リポジトリのブランチ一覧に `advisory-runbook-state` ができています。

- コミットは 1 つ。作者は `github-actions[bot]`、題は `chore: update the processed record`。
- ファイルは `state.json` と `failures.json` の 2 つだけ。
- `state.json` の `products` に **`nginx`・`apache`・`php`・`node` の 4 つがすべて**あり、それぞれ `initialized_at`・`updated_at`・`releases`・`advisories` が入っている(`docs/state.md` 1 節)。**`php` と `apache` があること**が、php-src の GHSA と Apache の一覧を、この repo の `GITHUB_TOKEN` を付けて GitHub から取れた印です(R8。どちらも他のリポジトリの公開分です)。
- `failures.json` は `{"generation_failures": {}, "items": [], "schema_version": 1}`(整形されて 5 行)。
- 既定のブランチ(main)には、新しいコミットが**無い**こと。
- Issues に、ラベル `advisory-runbook` の Issue が **0 件**、Slack に投稿が **0 件**。

### 続けて 1 回、もう一度走らせる(任意)

同じ操作でもう 1 回走らせると、道具の初回にならないことを確かめられます。ログは `Push the record` が `the record did not change: nothing to push` になり、`state_written=false` です(間に公式が新しい情報を出していれば、`events=1` 以上になり、Claude が呼ばれます。上の「守られる条件」)。

### 外れたとき(3)

| 見えた物 | 意味 |
| --- | --- |
| `Install Claude Code` が `::error::` で止まる | 署名・SHA256・版のどれかが外れた。ログの `::error::` の字をそのまま集める(5) |
| `failing_items` が 1 以上・赤・失敗用 Issue ができた | 取得の失敗(`fetch`)か認証の項目。失敗用 Issue の本文に、種類・製品・段・理由が 1 行ずつ出る。**`php` または `apache` の取得が `401`・`403` なら**、token 付きの取得が通っていない(R8。認証なしにやり直す作りではないので、失敗として出る)ので、その行を集める |
| `Push the record` が失敗 | 記録のブランチへの push が通っていない。`contents: write` の権限、リポジトリの Settings → Actions → General の「Workflow permissions」、ブランチの保護規則を見る。ログの行を集める(R7・R16) |
| `Run` が赤で `run-scheduled exit code: 9` | GitHub の設定(`GITHUB_TOKEN`)か記録の読み込みの失敗。終了コードの意味は `docs/scheduled.md` 6 節 |

## 4. 手動実行で nginx 1.30.3 を指定する(本物の Claude が 1 回走る)

Actions →「manual」→「Run workflow」→ `product` = `nginx`、`version` = `1.30.3` → 実行。

3 が合格するまでは、この手順に進まないでください(認証と記録の確認が先です)。

**定期実行の直前・最中を避けて起動してください。** 手動実行と定期実行は同じ `concurrency` の組(`advisory-runbook`)で、走り中の物は止められませんが、**待てるのは 1 つだけ**で、後から来た物が先に待っていた物を取り消します。公式の文言: "Any existing `pending` job or workflow in the same concurrency group, if it exists, will be canceled and the new queued job or workflow will take its place."([公式: concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency))。つまり、定期実行が走っている間に手動実行を起こして待たせ、そこへ次の定期実行(cron)が来ると、待っていた手動実行が `cancelled` になります。cron は 6 時間おき(既定は UTC の 00:23・06:23・12:23・18:23)なので、その時刻の前後を避け、**Actions の画面で `manual` が `cancelled` になっていたら、起動し直してください**(取り消された回は Claude を呼んでいません)。

### 合格の目安(Actions のログ)

| 手順(ログの見出し) | 見る行 | 何を確かめるか |
| --- | --- | --- |
| `Check the inputs` | エラーが無い | 入力の検査(製品 4 つのどれか・版は 3 つの数字) |
| `Install Claude Code (pinned and verified)` | `claude --version: 2.1.332 (Claude Code)` | 3 と同じ(R1・R15) |
| `Run` | `advisory_runbook: manual run: events=1 claude_called=1 issues_created=1 comments=0 already_there=0 not_run=0 notices_sent=<N> notices_failed=0` と、その次の `run-manual exit code: 0` | **`claude_called=1`・`issues_created=1`・`notices_failed=0`**。`<N>` は設定した通知先の数(Slack だけなら 1、汎用 Webhook も置けば 2、どちらも無ければ 0) |
| `Check that Claude Code did not change version` | `claude --version: 2.1.332 (Claude Code)` | 実行中に版が動かない |

実行全体が**緑**であること。

**起動の記録の検査が通ったことの見方。** `claude -p` を起動したあと、道具は使えた道具・読み込んだプラグイン・MCP・hooks・拒否された呼び出しを検査し(`docs/claude-invocation.md` 10 節)、1 つでも外れれば手順書を失敗として扱い、**Issue を作りません**。したがって、`claude_called=1` で `issues_created=1`、赤い失敗の項目が無い、が揃っていれば検査は通っています。検査に落ちたときは、`Run` の終了コードが 8 で、`issues_created=0`・`failing_items` が 1 以上、失敗用 Issue の理由に検査の名前が出ます。検査が通ったときだけ、`Run` のログの、`advisory_runbook: manual run: …` の行より前に、標準エラー出力から次の 1 行が出ます(Claude を 1 回呼ぶごとに 1 行)。

```text
advisory_runbook: claude start record check passed: tools=<道具の名> mcp_servers=<数> plugins=<プラグインの名>
```

行の頭が `advisory_runbook: claude start record check passed:` で、続きが次のとおりなら、検査が通ったと分かります。

| 欄 | 何が書かれていれば通ったか |
| --- | --- |
| `mcp_servers=` | `0`(MCP が 1 つでも見えれば検査は落ち、この行は出ません) |
| `plugins=` | `advisory-runbook`(`@` を付けた名もあります)と、`cc-plugin-` で始まる組み込みのプラグイン(許す名の一覧は `docs/claude-invocation.md` 11 節)だけ。コンマ区切り。それ以外の名があれば検査は落ち、この行は出ません |
| `tools=` | `Read` と `StructuredOutput` のうち見えた名だけ(許す道具はこの 2 つ。`docs/claude-invocation.md` 10 節の「起動の記録の検査」)。これ以外の名があれば検査は落ち、この行は出ません |

名の無い欄は `-` になります。行に出るのは名と数だけで、値や会話の文は出ません。**この行が無い**のに `claude_called=1` で `issues_created=1` になることはありません(検査に落ちれば Issue を作らないため)。行が無く、`claude_called=0` なら、Claude は呼ばれていません。検査に落ちた回は、この行は出ず、上の「検査に落ちたとき」の見え方になります。これで認証(R4)と、空の `CLAUDE_CONFIG_DIR` での起動(R5)も通ったことになります。

### 4-1. 作られた Issue

Issues に、ラベル `advisory-runbook` の Issue が **ちょうど 1 つ**できています。

- 題が `[advisory-runbook] nginx 1.30.3 セキュリティリリース(CVE N 件)`(`ADVISORY_RUNBOOK_LANG` を `en` にしていれば `security release (N CVEs)`)。
- 本文の冒頭が免責の固定文、そのあとに対象のリリースと CVE の一覧、CVE ごとの節。
- **ラベルが付いている**こと: `advisory-runbook` と `product:nginx`。手順書に「要確認」があれば `needs-review`、未検証のコマンドがあれば `unverified-command` も付く。**ラベルが付かなければ**、`GITHUB_TOKEN` に push の権限が無いと GitHub がラベルを黙って捨てた可能性があります(`docs/ci.md` 6 節・R6)。その場合、道具は Issue を失敗として扱い(`issues_created=0`・赤)、ラベルの落ちた Issue は一覧に出ないため、**次の定期実行で二重に作られうる**ので、その Issue を手で閉じるかラベルを付けてください(Settings → Actions → General の「Workflow permissions」と、ワークフローの `permissions` を確認。ログの行を集める)。
- 本文の**ソース**を見る(Issue 本文の `…` メニュー → Edit)と、先頭に見えない印が並んでいる: `<!-- advisory-runbook:event_key=nginx:release:1.30.3 -->` と、アドバイザリごとの `<!-- advisory-runbook:advisory=nginx:… -->`。
- **緊急度や優先度を判定する文が無い**こと(このツールは判定せず、基準を示すだけです)。

REST の呼び出しに使う API の版(`X-GitHub-Api-Version: 2026-03-10`)は、ここで通るかが分かります(Issue の作成・ラベルの作成と付与・一覧・手順書の取得が成功すれば通っています)。**通らなかったとき**(版を理由とする HTTP 4xx が `Run` の失敗の行に出る): `src/advisory_runbook/github/client.py` の定数 `API_VERSION` を `"2022-11-28"` に戻す変更を入れます(試験は定数を参照しているので、他は変えずに通ります)。

### 4-2. 通知

- **Slack**(設定したとき): 投稿が **1 通**。形は `docs/notify.md` 3.2 節の例のとおり(ja なら `[advisory-runbook] 手順書の Issue を作成しました`・製品と版・CVE の数と深刻度の内訳・要確認の有無・Issue の URL)。題に `&` `<` `>` があっても字どおりに表示される(R13)。`@here` などの特別な記法が通知として働いていない。
- **汎用 Webhook**(設定したとき): 受け口に、決まった形の JSON が 1 回届く(`docs/notify.md` 4 節)。`GENERIC_WEBHOOK_SECRET` を置いたなら、ヘッダー `X-Advisory-Runbook-Signature: sha256=<hex>` の値が、受け取った本文そのものの HMAC-SHA256 と一致する。
- どの送り先も無ければ、何も送らず失敗にもならない。メールは GitHub が新しい Issue を知らせる通知(リポジトリを Watch している人へ)で届く。

### 4-3. 記録のブランチは変わらない

`advisory-runbook-state` の先頭のコミットが、3 の後から**変わっていない**こと(コミットの hash を、3 の後と 4 の後で見比べる)。手動実行は、記録のブランチを読みも書きもしません。ログに `Check out the record branch` も `Push the record` も出ません。

### 4-4. 本文でメンション・自動リンクが働いていないか(実機でしか分からない)

GitHub は、Issue の本文にある `@名前`・`#番号`・`GH-番号`・`owner/repo#番号`・コミットの hash を、自動でリンクやメンションにします。このツールは、Claude が書いた字と取得元の字のうち、コードの外にある物を、インラインコードで囲んで働かぬようにします。**囲みの中で本当に働かぬか**は、公式の頁に書かれておらず、本物で見るしかありません(`docs/ci.md` 5 節・R10・R11、`docs/issue.md` 11 節)。

1. 4-1 の Issue の本文を、見た目と通知で調べる: 本文の中に、リンクや青いメンションになっている `@名前`・`#番号` が**無い**こと。あなた宛ての通知(ベル・メール)が**来ていない**こと。本文のソースで、`@`・`#` の直前に逃がしの `\` が残っていないこと、`&#64;`・`&commat;`・`&#35;`・`&num;` などの文字参照が(コードの外に)残っていないこと(道具は、これらを含む名・番号を、見えている字のままインラインコードで囲み直す。`docs/issue.md` 6 節・11 節の 3・6)。
2. 実験: 本物の記録とは無関係の、使い捨てのリポジトリ(または同じリポジトリの使い捨ての Issue)に、次の本文を書いて保存し、見た目と通知を調べる。**`@` の後は自分のアカウント名、`#`・`GH-`・`owner/repo#` の番号は自分のリポジトリの Issue の番号を使う**(他人に通知を飛ばさないため。この表の字は自分の名前・番号に置き換える)。

| 本文に書く物 | 見る事 |
| --- | --- |
| `` `@あなたのアカウント名` ``(インラインコード) | リンクにならず、通知が来ない |
| `` `#1` ``・`` `GH-1` ``・`` `あなた/リポジトリ#1` `` | リンクにならない |
| ```` ``` ````で囲んだブロックの中の `@あなたのアカウント名` と `#1` | リンクにならず、通知が来ない |
| 7 字の 16 進(例 `a5c3785`)を、コードの外とコードの中に | コードの外ではリンクになるか(R11)。中ではならない |
| コードの外の `&#64;あなたのアカウント名`・`&commat;あなたのアカウント名`・`&#35;1`・`&num;1`(文字参照) | 通知やリンクになるか(`docs/issue.md` 11 節の 6。どちらの結果でも、道具は文字参照も囲むので害は無い) |
| コードの外の `\@あなたのアカウント名` | メンションが止まるか(道具は頼らない。参考) |
| コードの外の `\#1` | リンクが止まるか(道具は頼らない。参考) |
| `` Ask \`@あなたのアカウント名\` about it ``(バッククォートをバックスラッシュで逃がして名を挟んだ形) | コードにならず、メンション・通知として働くか(仕様の読みでは働く。道具は、こう書かれた名の前後を新しく囲み直す) |

**判断**: コードの中で `@名前`・`#番号` がリンクや通知になったら、囲みでは足りません。その表の行と見た目を集めて報告してください(引用の置き方を直す対象です)。

### 4-5. 分けた Issue(出たときだけ)

手順書が 60,000 バイトを超えると、見出しの切れ目で本文とコメントに分かれます(本文の末尾に「続きはコメントにあります。」)。nginx 1.30.3 で分かれなくても正常です。分かれた Issue が出たら、全部の字が本文とコメントに順に載っていて、各片の先頭に `<!-- advisory-runbook:part=…:i/n -->` の印があることを見ます。本物の上限の字数は、大きな本文を本物に送らないので確かめません(上限に当たれば 422 が失敗として出ます。`docs/ci.md` R9)。

## 5. 失敗したとき

### 見る所

1. **Actions の実行の画面**で、赤い手順のログ。最後の行の `run-scheduled exit code: N`(または `run-manual exit code: N`)が終了コードです。
   - `0`: 最後まで済み、失敗は無い。 `8`: 最後まで済んだが、取得できぬ製品・手順書や Issue を作れぬイベント・通知の失敗・認証の設定の誤り・要人手などがある(workflow を赤にする)。 `9`: 何も処理しなかった(記録・ルール集が読めぬ・GitHub が設定されていない・作業用の置き場が書けぬ)。 `10`: 最後まで済んだが、記録を保存できなかった。 `64`: 引数の誤り。
   - 表の全体は `docs/scheduled.md` 6 節。**終了コード 9・10・64 の回は、記録のブランチへ何も push されません。**
2. **失敗用 Issue**(ラベル `advisory-runbook-failure`)。開いている物は 1 つだけで、失敗中の項目ごとに種類・製品・`event_key`・段・理由 1 行・最初と最後の失敗の時刻・続けて失敗した回数が出ます。失敗が続く間は本文だけが書き換わり、新しい通知は出ません。項目が 0 になった回に「回復した」とコメントして閉じます。
3. **記録のブランチ**(`advisory-runbook-state`)の `state.json` と `failures.json`。`failures.json` に、失敗の項目と、イベントごとの生成の失敗の数が入っています(`docs/state.md` 8 節)。

### 報告する前に集める物

- Actions の実行の URL と、赤い手順のログ(該当の数十行。シークレットの値は出ていないが、貼る前に目で確かめる)
- `run-scheduled exit code: N` の N と、その手順のすぐ上の行の `advisory_runbook: …` の要約の 1 行
- 失敗用 Issue の本文(開いている物)
- `state.json` と `failures.json`(記録のブランチから。`state.json` は大きいので、該当の製品の部分だけでよい)
- 4 の失敗なら、作られた Issue の URL とラベル、受け取った Slack の文
- Claude の呼び出しごとの記録(`--record-dir`)と作業用のファイルは、成果物として残しません。ログに無い事は、手順書を作り直して再現します(`manual` を、`ADVISORY_RUNBOOK_LANG` を変えずにもう 1 回)

### 失敗の道を確かめる(任意・Claude を呼びません)

3 と 4 が合格した後、失敗用 Issue の作成・本文の書き換え・回復を確かめられます。**実機で確かめる事**(REST の `PATCH` の応答・コメントの作成)が、この手順で初めて動きます。

1. 認証のシークレット(`CLAUDE_CODE_OAUTH_TOKEN` または `ANTHROPIC_API_KEY`)を、一時的に**削除**する。
2. 「scheduled」を手動で起動する。**赤**で終わり(`run-scheduled exit code: 8`・`failing_items=1`)、失敗用 Issue が **1 つ**でき(`advisory-runbook-failure` のラベル付き。ラベルの確認は 4-1 と同じ)、Slack を置いていれば「失敗用 Issue を作成しました」の通知が 1 通来る。Claude は呼ばれない(`claude_called=0`)。
3. もう 1 回起動する。赤のまま・**Issue は増えず**、同じ Issue の本文の「本文の更新」の時刻だけが進む(`PATCH` で本文を書き換える)・コメントも新しい通知も出ない。
4. シークレットを**戻して**、もう 1 回起動する。**緑**になり(`failing_items=0`)、失敗用 Issue に「回復した」とコメントが付いて**閉じる**(コメントの作成と、`PATCH` で状態を閉じる)。
5. (任意)両方のシークレットを置いて起動すると、赤で、失敗用 Issue の理由に**名前だけ**(値は出ない)が並ぶ。

24 時間後の再通知は、この手順では確かめません(24 時間かかるため)。

間に公式の新着があれば、2・3 の間はイベントが保留のまま(記録は進まない)で、4 で Claude が呼ばれて手順書ができます。

### 待ちの動き(任意)

「scheduled」を、続けて 3 回起動します。同じ組(`advisory-runbook`)で 1 つが走り、待てるのは 1 つだけなので、真ん中の 1 つが `cancelled` になる、と公式の頁にあります(R17)。**手動実行(`manual`)は、後から起こした定期実行の待ちに置き換わりうる**ので、`manual` が `cancelled` になっていたらもう一度起こしてください。待ちを増やす公式の仕組み(`queue: max`)が使えるかは、まだ確かめていません。

## 6. 要人手の解き方

同じイベント(`event_key`)で、手順書の生成か検証が **3 回続けて失敗**すると、4 回目からは Claude を呼びません。失敗用 Issue の項目に「要人手。手動実行(release)で再試行してください」と、製品・版・CVE・根拠の URL が載り、記録は進みません。

- **普通の要人手**(`new_release`。項目の `event_key` が `<製品>:release:<版>`): 「manual」を、その製品と版で起動します(4 と同じ)。手順書と Issue ができれば、**次の定期実行**が Claude を呼ぶ前に、その `event_key` の印のある Issue を見つけ、成功として扱って数を消し、記録を進めます。手動実行は記録のブランチを書かないので、数が消えるのは次の定期実行の回です。
- **新しい CVE の要人手**(`new_cve`。項目の `event_key` が `<製品>:cve:<アドバイザリ id>`): 手動実行(版を名指す)は、`<製品>:release:<版>` の Issue を作るので、この項目の鍵には**合いません**。特に版が `unknown` の項目は手動実行で解けません。次の手順で、人が Issue を作ります。
  1. 新しい Issue を作る。題と中身は任意(手順書の代わりに、確認した結果を書いてよい)。
  2. ラベル `advisory-runbook` を付ける。
  3. 本文の**先頭**に、次の 2 行を入れる(`<…>` は失敗用 Issue の項目に出ている値で置き換える)。

     ```
     <!-- advisory-runbook:event_key=<その項目の event_key> -->
     <!-- advisory-runbook:advisory=<製品>:<アドバイザリ id> -->
     ```

  4. 次の定期実行が、その印の Issue を見つけて項目を解きます(待たずに今すぐ試すなら、「scheduled」を手動で起動する)。印は先頭の連続した行だけが読まれます(本文の途中に置いても効きません)。

## 7. 終わったら

- 4 まで合格し、Actions の画面で `scheduled` を無効にしていたなら、**有効に戻します**(Actions → `scheduled` → `…` のメニューの Enable workflow。[公式](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows))。以後、6 時間おきに自動で動きます。
- 頻度を変えるときは、`scheduled.yml` の `cron` の行(「ここを変えると頻度が変わる」の注記がある行)を編集して push します。
- 公開リポジトリでは、60 日間リポジトリの動きが無いと定期実行が自動で無効になります。記録のブランチへの push がその動きに数えられるかは、確かめられていません(R12)。無効になったら、Actions の画面で有効にし直してください。
- 結果(合格・不合格と、外れた行)は、`docs/ci.md` の R の表の「結果」の列と、10-6 節に書き足しておくと、次に読む人が分かります(最初の確かめの結果は 10-6 節にあります)。

## 8. 実機で確かめる項目と、この手順の対応

「R」は `docs/ci.md` 8 節・10-5 節の番号です。

| 項目 | どこで確かめるか | 合格の目安 |
| --- | --- | --- |
| R1 ホステッドランナーで、固定した版の `claude --version` が出る | 3・4 の `Install Claude Code` | `2.1.332 (Claude Code)` |
| R2 バイナリの SHA256 が、署名を確かめた manifest と一致する | 同上 | 手順が止まらず先へ進む(外れれば `::error::`) |
| R3 入れた `claude` が後の手順から見つかる | 3・4 の `Check that Claude Code did not change version` | 同じ版の行 |
| R4 トークンだけで、道具が組む引数の `claude -p` が認証できる | 4 | `claude_called=1`・`issues_created=1`・失敗の項目なし |
| R5 空の `CLAUDE_CONFIG_DIR` で `claude -p` が最後まで走る | 4 | 同上 |
| R6 `GITHUB_TOKEN`(`issues: write`・`contents: write`)で、Issue の作成・ラベルの作成と付与が通る。ラベルが付く | 4-1 | 作られた Issue にラベルが付いている |
| R7・R16 記録のブランチへの `git push` が通る(token を HTTP の見出しで渡す形) | 3 | `pushed the record to advisory-runbook-state` とブランチの中身 |
| R8 php-src の公開の GHSA と Apache の一覧を、この repo の `GITHUB_TOKEN` を付けて取れる | 3 | `state.json` に `php` と `apache` がある・失敗の項目なし |
| R9 本文・コメントの上限の字数 | 確かめない | 上限に当たれば 422 が失敗として出る |
| R10 コード内の `@名前`・`#番号`・`owner/repo#番号` が働かず、通知が飛ばない | 4-4 | 通知が来ず、リンクにならない |
| R11 短い hash の自動リンク | 4-4 | コードの外でリンクになるか(結果を記録) |
| R12 公開リポジトリで、記録のブランチへの push が 60 日の無効化を止めるか | 60 日後 | 無効になったら有効に戻す |
| R13 Slack に `ok` が返り、`&` `<` `>` を含む題が字どおり表示される | 4-2 | 字どおり表示され、特別な記法が働かない |
| R14 `write` が `read` を含む(非公開リポジトリで一覧が通る) | 4(Issue の一覧が通る) | 4 が緑 |
| R15 直に取ったバイナリが `claude install` 無しで動く | 3・4 | R1 と同じ |
| R17 待ちの置き換わりと、`queue: max` が使えるか | 5 の「待ちの動き」 | 真ん中の実行が `cancelled` |
| R18 **欠番**(番号は詰めていません。`docs/ci.md` の表と同じ) | — | — |
| R19 `actions/checkout`・`actions/setup-python` の版が動く | 1 の `ci`・3・4 | 緑 |
| REST の API の版 `2026-03-10` が通るか(通らねば `2022-11-28` へ戻す) | 4-1 | 4 が緑 |
| Issue の編集(`PATCH` の本文・状態)の応答 | 5 の「失敗の道」 | 本文の書き換えと、閉じるが通る |
| 存在しないラベルを `POST /labels` で作れる | 4-1 | 初回に `advisory-runbook` などのラベルが作られている |
| コメントの作成 | 5 の「失敗の道」の 4 | 「回復した」のコメントが付く |
| Issue の本文で `&#64;名前` などの文字参照が働くか | 4-4 | 結果を記録 |
