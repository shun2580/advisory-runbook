# CI(GitHub Actions)の実物の確かめ

> 文中の commit の hash は、公開の前の履歴の物で、公開の repo には無い(公開の repo では履歴を書き換えるため)。

GitHub Actions で定期実行・手動実行を動かすために、Claude Code の入れ方・認証・GitHub の REST API・Slack の Incoming Webhook・自動リンクを、**公式の頁の原文**で確かめた記録。**ここに書いた事は、公式の頁に書かれていたものだけ**で、推測では足していない。公式に書かれていない事は「公式に記述なし」と書き、判定は「実機が要る」にした。

- 確かめた日時: 2026-11-27 16:23〜16:30(JST)
- 本物の `claude -p` は一度も走らせていない。GitHub の API(`api.github.com`)・Slack・Webhook には一度も送っていない(読んだのは公式の文書の頁と、Claude Code の配布元の署名つきの一覧だけ)。
- 頁の字は**すべて原文**で読んだ(要約を経た所は無い)。`docs/claude-invocation.md` の `[doc要約]` に当たる印は、この文書には無い。
- 公式の文書に無い事は、ブログ・Q&A サイトなどの二次情報を根拠にしていない(本文の上限の字数で、二次情報が 65,536 と言っていることだけは 3 節に書いたが、根拠には使っていない)。

## 出典の読み方

| 記号 | 意味 |
| --- | --- |
| `[doc:頁名]` | `code.claude.com/docs/en/<頁名>.md`(公式の文書の Markdown 原本)の文言どおり |
| `[gh-docs:路]` | `docs.github.com` の頁の原本(公式リポジトリ `github/docs` の `content/<路>.md` または `data/reusables/…`)の文言どおり。`{% … %}` は文書の生成用の記法 |
| `[gh-page:路]` | `docs.github.com/en/<路>` の描画された頁を、手元で HTML から字だけにした物。REST の各口の頁はこの形でしか読めない(原本は生成物) |
| `[slack:路]` | `docs.slack.dev/<路>` の描画された頁を、同じく字だけにした物 |
| `[script]` | 公式の配布元 `https://claude.ai/install.sh` の中身を**読んだ**(走らせてはいない)。文書の頁の文言ではない |
| `[手元]` | この開発機で実際に実行して確かめた(読むだけの実行。Claude は呼んでいない) |

判定は次の 3 つ。

- **確かめた**: 公式の頁(または `[手元]`)で確かめた
- **実機が要る**: 本物の GitHub・本物の `claude` を動かさねば確かめられぬ。末尾の「実機が要る項目の一覧」に載せ、`docs/first-run.md` の手順で確かめる
- **方法が無い**: 公式の方法が無い

## 1. 判定の表

| # | 項目 | 判定 | 結論(1 行) |
| --- | --- | --- | --- |
| 1a | CI の Linux に Claude Code を入れる正式な方法 | 確かめた | ネイティブのインストーラー `curl -fsSL https://claude.ai/install.sh \| bash`(Linux 向けに文書にある)。npm 版(`@anthropic-ai/claude-code`・Node.js 22 以上)と apt・dnf・apk もある。GitHub Actions 用の公式 action `anthropics/claude-code-action` もあるが、使わない(2 節) |
| 1b | 版を 2.1.332 に固定できるか | 確かめた(入れた結果は**実機が要る**) | インストーラーに版を渡せる: `curl -fsSL https://claude.ai/install.sh \| bash -s 2.1.332`。入ったあとの `claude --version` は渡した版そのままを出すと文書にある。2.1.332 の署名つき一覧(manifest)が配布元にあることを `[手元]` で確かめた |
| 1c | 自動更新で版が動くか | 確かめた | ネイティブ版は既定で裏で自動更新する。`DISABLE_UPDATES=1` で更新の全経路を止められる(`DISABLE_AUTOUPDATER=1` は背景の更新だけ)。**子の `claude` には `claude.py` の `FIXED_ENV` が `DISABLE_UPDATES=1` を渡す**(a02319a。2 節の決め T0-2) |
| 1d | 入れた実体の改ざん検査 | 確かめた | 版ごとの manifest に各プラットフォームの SHA256 があり、manifest は Anthropic の GPG 鍵で署名される。手順は文書にあり、`[手元]` で 2.1.332 の署名が通ることを確かめた(2 節) |
| 2a | `CLAUDE_CODE_OAUTH_TOKEN` で CI の認証ができるか | 確かめた(`claude.py` を通した動作は**実機が要る**) | 「CI やスクリプト向け」と文書にある。`claude setup-token` で作る 1 年のトークン。サブスクリプション(Pro/Max/Ultra/Team/Enterprise)が要る |
| 2b | `ANTHROPIC_API_KEY` で CI の認証ができるか | 確かめた(同上) | `-p` では「あれば常に使われる」。API の課金になる |
| 2c | `runbook/claude.py` が 2 つのどちらでも子に渡すか | 確かめた(コードを読んだ) | 渡す。両方とも空でなければ**両方**渡し、その場合は API キーが勝つ(下の優先順位)。部品は、空の値は渡さない |
| 2d | Bedrock・Vertex・Foundry | 確かめた | 認証の優先順位の最上位。環境変数 `CLAUDE_CODE_USE_BEDROCK` などで選ぶ。`claude.py` は既定では渡さず `pass_env_names` で渡す作りのまま(README へ) |
| 3a | CI の `HOME` に利用者の設定が無い前提でよいか | **方法が無い**(公式に記述なし) | GitHub のホステッドランナーが「毎回まっさらな環境」と書いた公式の頁を、調べた範囲で見つけられなかった。前提にしない(3 節の決め T0-4) |
| 3b | `CLAUDE_CONFIG_DIR` で空の置き場を指す | 確かめた(効き方は**実機が要る**) | 「設定・セッション履歴・プラグインはこの下に保存される」と文書にある。CI の認証は環境変数のトークンなので、置き場が空でも認証は失われない(文書) |
| 3c | 起動の記録の検査(`docs/claude-invocation.md` 10 節)が CI でも同じに効くか | 確かめた(コードを読んだ) | 検査は `claude` の出力の `system/init` などを読むだけで、環境(`HOME`・`CLAUDE_CONFIG_DIR`)に依らない。CI でも同じに効く |
| 4a | Issue の作成・本文の編集・コメント・ラベル・一覧・閉じる、の各口 | 確かめた | 3 節の表。すべて `Issues` の write(読む口は read)で足りる |
| 4b | `GITHUB_TOKEN` に要る権限 | 確かめた(`git push` の分は**実機が要る**) | Issue・コメント・ラベルの口は `issues: write` だけ。ほかの権限は要らない(`metadata: read` は常に付く)。記録のブランチへの `git push` に `contents: write` で足りるかは、REST ではないので文書で確かめられぬ |
| 4c | 本文の上限(65,536 字) | **方法が無い**(公式に記述なし) | 公式の頁(Issue・コメントの口・書式の頁)に上限の字数の記述が無い。65,536 は二次情報でしか見ておらず、確かめられていない。実機が要る |
| 4d | ラベルを付ける・Issue を作る時の権限の落とし穴 | 確かめた | Issue の作成・更新で、`labels` は「push 権限のある者だけが付けられ、無ければ**黙って捨てられる**」と文書にある(3 節) |
| 5 | Slack の Incoming Webhook | 確かめた | 4 節 |
| 6a | `#番号`・`GH-番号`・`owner/repo#番号`・URL・コミットの hash の自動リンク | 確かめた | 5 節の表 |
| 6b | `@名前` のメンション | 確かめた | 通知が飛ぶ。**本文の編集で足した場合も通知が飛ぶ**(5 節) |
| 6c | コードブロック・インラインコードの中では自動リンク・メンションが働かぬか | **方法が無い**(公式に記述なし)→ 実機が要る | 公式の頁は「バッククォートの中の字は整形されない」としか書かず、自動リンク・メンションが働かぬとは書いていない(5 節) |
| 7a | php-src の GHSA を #01 で手元から取れたか | 確かめた | 取れた(認証なし・HTTP 200・83 件・1 頁・838 KB・`Link` ヘッダ無し)。`docs/sources.md` 1-2 節 |
| 7b | 未認証の回数制限と `GITHUB_TOKEN` の差 | 確かめた | 認証なし 60 回/時間(IP 単位)、`GITHUB_TOKEN` 1,000 回/時間/リポジトリ(6 節) |
| 7c | 他のリポジトリ(php-src)の公開分を、この repo の `GITHUB_TOKEN` で読めるか | 実機が要る | 公式の頁は「公開分だけなら認証も権限も要らない」とだけ書く。別のリポジトリへ向けて、このリポジトリの token を付けた時の応答は書かれていない(6 節) |

## 2. Claude Code を CI に入れる(項目 1)

### 公式の方法(確かめた)

- **ネイティブのインストーラー**(推奨の経路)`[doc:setup]`:

  ```bash
  curl -fsSL https://claude.ai/install.sh | bash
  ```

  版を指定する形も、同じ頁の「Install a specific version」にある `[doc:setup]`:

  ```bash
  curl -fsSL https://claude.ai/install.sh | bash -s 2.1.89
  ```

  同頁の字: "To confirm which version installed, run `claude --version`: the command prints the exact version you passed, such as `2.1.89 (Claude Code)`."
- **npm**: `npm install -g @anthropic-ai/claude-code@latest`。Node.js 22 以上が要る(古い Node は `EBADENGINE` の警告で続行する)。同じネイティブのバイナリが入る `[doc:setup]`。版を固定する書き方(`@<版>`)は頁に書かれていない(例は `@latest` のみ。npm 一般の書き方としては成り立つが、公式の頁の文言ではない)。
- **Linux のパッケージマネージャー**(apt・dnf・apk)は、チャネル(`stable` と `latest`)ごとのリポジトリで、版の固定は文書に無い `[doc:setup]`。
- **GitHub Actions の公式 action** `anthropics/claude-code-action`: 頁の入力の表(「most commonly used inputs」)に、Claude Code の版を指す入力は無い(全入力は別リポジトリの `docs/usage.md` で、そこは読んでいない)`[doc:github-actions]`。この action は `@claude` のメンションや PR のレビューを動かす物で、`claude -p` の引数と環境を呼ぶ側が 1 つずつ決める本ツールの作り(`docs/claude-invocation.md` 10 節)とは合わない。**使わず、CLI を直接入れる**。

### 版の固定(確かめた事と、実機が要る事)

`[script]` `install.sh` を読んだ結果(文書の頁には無い事。走らせてはいない):

- 引数は `stable`・`latest`・`X.Y.Z(-接尾辞)` の形だけを受け、ほかは使い方を出して終わる。
- 引数が版でも、まず**最新の版のバイナリ**を取って(`.../claude-code-releases/latest`)SHA256 を照らし、その `claude install <版>` を実行して、指定の版を入れる(「最新の installer が最も新しいので」とコメントにある)。
- 配布元は `https://downloads.claude.ai/claude-code-releases`。

`[手元]` 確かめたこと(2026-11-27 16:24、読むだけ):

- `https://downloads.claude.ai/claude-code-releases/2.1.332/manifest.json` と `manifest.json.sig` が HTTP 200 で取れる。manifest の `version` は `2.1.332`、`buildDate` は `2026-11-24T21:00:12Z`、プラットフォームは `linux-x64`・`linux-arm64`・`linux-x64-musl`・`linux-arm64-musl`・`darwin-*`・`win32-*`。
- `linux-x64` の `checksum`(SHA256)は `a2df1f41bb00250992926420d0063f89b127cb81abdd284dbefb80c50ff1d026`、`size` は 402325736。
- 配布元の公開鍵(`https://downloads.claude.ai/keys/claude-code.asc`)を、使い捨ての `GNUPGHOME` に取り込み、フィンガープリントが文書の `31DD DE24 DDFA B679 F42D  7BD2 BAA9 29FF 1A7E CACE` と一致することを見た。manifest の署名は `Good signature from "Anthropic Claude Code Release Signing <security@anthropic.com>"`(署名の日時 2026-11-25 06:25 JST)。文書にある「`WARNING: This key is not certified with a trusted signature!`」も同じに出た(文書が「想定どおり」と書く警告)。
- 取った時点の `latest` は `2.1.332`、`stable` は `2.1.326`。

署名の検査の手順は `[doc:setup]` の「Binary integrity and code signing」。文書の字: "Each release publishes a `manifest.json` containing SHA256 checksums for every platform binary. The manifest is signed with an Anthropic GPG key, so verifying the signature on the manifest transitively verifies every binary it lists." 入れたバイナリの検査は、同頁の字 "To verify an installed native binary instead, run the command against `~/.local/share/claude/versions/VERSION`" のとおり、`~/.local/share/claude/versions/2.1.332` の SHA256 と manifest の `platforms.linux-x64.checksum` を比べる。

**実機が要る**: ホステッドランナー(ubuntu)で上の入れ方をして、(1)`claude --version` が `2.1.332 (Claude Code)` になること、(2)`~/.local/share/claude/versions/2.1.332` の SHA256 が上の `checksum` と一致すること、(3)ランナーの `PATH` に `~/.local/bin` を足さねば `claude` が見つからぬこと(文書: ランチャーは `~/.local/bin/claude`)。

### 自動更新(確かめた)

- ネイティブの入れ方は、既定で裏で更新する `[doc:setup]`。更新を止める環境変数は `DISABLE_AUTOUPDATER`(背景の更新だけ。手動の `claude update`・`claude install` は動く)と `DISABLE_UPDATES`("block all updates including manual `claude update` and `claude install`")`[doc:env-vars]`。設定ファイルの `env` に書く形も文書にあるが、`--restricted` は user・project・local の設定ファイルを無視する(`docs/claude-invocation.md` 2 節)ので、設定ファイルでは止められない。
- `claude.py` が子に渡す環境は、`PATH`・`HOME`・ログインの 4 つ(`CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN`・`CLAUDE_CONFIG_DIR`)・固定の 3 つ(`ENABLE_CLAUDEAI_MCP_SERVERS`・`CLAUDE_CODE_DISABLE_AUTO_MEMORY`・`DISABLE_UPDATES`)・`pass_env_names` で、ジョブの環境の `DISABLE_UPDATES` は子には届かない(CLI の引数にも `pass_env_names` を渡す口が無い)。T0 の時点では固定の 2 つで `DISABLE_UPDATES` が入っておらず、更新を止められなかったが、a02319a で固定の環境に足されて解消した(`src/advisory_runbook/runbook/claude.py` を読んだ)。

### 決め(正確さを落とさぬ側)

- **T0-1(入れ方)**: **T6-1 で改めた(10 節)。下は T0 の時点の決めで、workflow は `| bash` を使わず、署名つきの manifest で照らして入れる。** ジョブで `curl -fsSL https://claude.ai/install.sh | bash -s 2.1.332` を使う(文書にある経路)。版は workflow の 1 か所(環境変数 `CLAUDE_CODE_VERSION`)に書く。インストーラーの本文は版ではなく流動する(最新を指す)ので、**入れた後に必ず検査する**: `claude --version` が `2.1.332 (Claude Code)` でなければ、Claude を呼ばず失敗にする。可能なら続けて、`~/.local/share/claude/versions/2.1.332` の SHA256 を、署名を確かめた manifest の `linux-x64` の値と比べる(署名の手順は上)。インストーラーを使わず、配布元から直接バイナリを取る方法は、URL の形が文書の頁に無い(`[script]` の読みだけ)ので採らない。npm 版も、版の固定の書き方が頁に無いので採らない。
- **T0-2(更新を止める)**: 版が実行中に動かぬよう、子の `claude` に `DISABLE_UPDATES=1` が届く必要がある。**解消済み(a02319a)**: `claude.py` の `FIXED_ENV` が子の環境に常に `DISABLE_UPDATES=1` を入れる。加えて workflow は、入れた後の `claude` の版を、実行の後にもう一度検査する(10 節)。

## 3. CI の認証と設定の置き場(項目 2・3)

### 公式の記述(確かめた)

認証の優先順位 `[doc:authentication]`(番号は文書のまま。上が勝つ):

1. クラウド経由(`CLAUDE_CODE_USE_BEDROCK`・`CLAUDE_CODE_USE_VERTEX`・`CLAUDE_CODE_USE_FOUNDRY`)
2. `ANTHROPIC_AUTH_TOKEN`
3. `ANTHROPIC_API_KEY`: "In non-interactive mode (`-p`), the key is always used when present."
4. `apiKeyHelper` の出力
5. `CLAUDE_CODE_OAUTH_TOKEN`: "A long-lived OAuth token generated by `claude setup-token`. Use this for CI pipelines and scripts where browser login isn't available."
6. Anthropic のプロファイル・連携の認証
7. `/login` のサブスクリプションの OAuth

- `claude setup-token`: "generate a one-year OAuth token"。トークンは端末に表示されるだけで保存されない。サブスクリプション(Pro・Max・Ultra・Team・Enterprise)が要る。"It can only make model requests, so it can't establish Remote Control sessions or fetch claude.ai connectors. MCP servers you configure locally still work." `[doc:authentication]`
- `ANTHROPIC_API_KEY` が環境にあると、サブスクリプションではなくこのキーの課金になる `[doc:env-vars]`。
- `--bare` は `CLAUDE_CODE_OAUTH_TOKEN` を読まぬ `[doc:authentication]`。本ツールは `--bare` を使わない(`docs/claude-invocation.md` 5 節)。
- GitHub Actions の公式の頁(`[doc:github-actions]`)も、シークレットを `ANTHROPIC_API_KEY`(Claude Console のキー)か `CLAUDE_CODE_OAUTH_TOKEN`(`claude setup-token` で作る)の名で置く形を示す。同頁: "an OAuth token is tied to the subscription of the person who ran `claude setup-token`"(複数のリポジトリで共有するなら API キーを勧める)。
- `CLAUDE_CONFIG_DIR`: "Override the configuration directory (default: `~/.claude`). All settings, session history, and plugins are stored under this path." `[doc:env-vars]`。認証の資格情報も、この置き場の下の `.credentials.json` に置かれる `[doc:authentication]`(環境変数のトークンを使う CI では使われない)。

### `claude.py` の読み(確かめた)

`src/advisory_runbook/runbook/claude.py` の `build_env`: `PATH`・`HOME` は必須(無ければ走らせず失敗)。`CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN`・`CLAUDE_CONFIG_DIR` は、**空でない値で設定されているときだけ**子に渡す。Actions の `env: X: ${{ secrets.X }}` は、シークレットが無ければ空文字になるので、渡されない(空の値は無視される)。よって、1 つだけを設定した CI では、設定した物だけが子に届く。2 つ以上を設定するとそれぞれが届き、優先順位(上の表)で上の物が勝つ(その回は、下の T0-3 のとおり実行の側が先に止める)。

### 決め(正確さを落とさぬ側)

- **T0-3(認証)**: 認証の道は、`CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN` の 3 つと、`--pass-env` で渡された `CLAUDE_CODE_USE_BEDROCK`・`_VERTEX`・`_FOUNDRY`(値が空でない物。**3 つ合わせて 1 道**。上の優先順位の 1 番目)で、**1 つだけ**設定されている前提とする(仕様どおり。workflow が渡すのは前の 2 つだけで、`ANTHROPIC_AUTH_TOKEN` は workflow で設定せず、クラウド経由は workflow に書かぬ)。**2 つ以上が設定されていたら、Claude を呼ばず失敗にする**(理由: 黙って優先順位の上の物が勝ち、利用者がサブスクリプションのつもりでいても API の課金になるため)。メッセージは設定のあるシークレットの**名前**だけで、値を出さない。1 つも無いときは、`scheduled.py` の `login_problem` の検査のとおり、Claude を呼ばず失敗にする(取得と検知は走らせる)。`--pass-env` で渡さぬ `CLAUDE_CODE_USE_*` は子に届かぬので数えぬ。数え方の細部(空の値・`0` の値)は `docs/scheduled.md` 5 節。上の優先順位の字(クラウド経由が最上位)は、2026-11-30 に <https://code.claude.com/docs/en/authentication> の「Authentication precedence」を読み直して、この節の並びと一致することを確かめた。
- **T0-4(設定の置き場)**: ジョブで `CLAUDE_CONFIG_DIR` に、**そのジョブのために作った空のディレクトリ**(`$RUNNER_TEMP` の下・利用者だけが読み書きできる権限)を指す。`HOME` は変えない(`claude.py` が必須とし、ネイティブのランチャーは `~/.local/bin` にある)。ホステッドランナーの `HOME` が空である前提には頼らない(公式の頁に無い)。トークンは環境変数で渡すので、置き場が空でも認証は失われない(上の文書)。この置き場は、記録(`--record-dir`)の置き場とは別にする。
- **T0-5(起動の記録の検査)**: `docs/claude-invocation.md` 10 節の検査(`tools`・`mcp_servers`・`plugins`・`plugin_errors`・`tool_use`・`permission_denials`・hook のイベント)は、CI でも**そのまま**効かせる(緩めない)。CI の追加の利点: トークンでは claude.ai の接続が取得されない(上の文書)ので、`mcp_servers` は空になりやすい。ただし空になることの確認は、`claude.py` の検査が毎回する。

## 4. Slack の Incoming Webhook(項目 5)

出典: <https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks>・<https://docs.slack.dev/messaging/formatting-message-text>・<https://docs.slack.dev/apis/web-api/rate-limits>・<https://docs.slack.dev/reference/methods/chat.postMessage>・<https://docs.slack.dev/reference/block-kit/blocks/section-block>(すべて `[slack]`。2026-11-27 16:26〜16:27)。

| 事 | 公式の文言 | 判定 |
| --- | --- | --- |
| 送る形 | `POST https://hooks.slack.com/services/T…/B…/…`・`Content-type: application/json`・本文 `{"text": "Hello, world."}` で足りる。Block Kit(`blocks`)は同じ本文に `text` と並べて足せる | 確かめた |
| 成功 | "in most cases you'll receive a "HTTP 200" response with a plain text `ok`" | 確かめた |
| エスケープ | "Slack uses `&`, `<`, and `>` as control characters for special parsing in text objects, so they must be converted to HTML entities": `&` → `&amp;`、`<` → `&lt;`、`>` → `&gt;`。"You shouldn't encode the entire piece of text, as only the specific characters shown above will be decoded for display in Slack." | 確かめた(表の実体は描画された頁の元の HTML で確かめた) |
| 自動の解析 | 上位の `text` は、`link_names` を渡さなければ自動の解析(`@here`・`#channel` のメンション化)は**既定で無効**。通常の URL はリンクになる(`parse: none` で止められる)。`@everyone` のような字が通知になる危険の例が頁にある | 確かめた |
| 失敗の応答 | "Incoming webhooks return more expressive errors than our Web API, including more relevant HTTP status codes (like "HTTP 400 Bad Request", "HTTP 403 Forbidden", and "HTTP 404 Not Found")." 名前: `action_prohibited`・`channel_is_archived`・`invalid_payload`("the message text is not properly escaped. The request should not be retried without correction")・`invalid_token`・`no_active_hooks`・`no_service`・`no_service_id`・`no_team`・`no_text`・`posting_to_general_channel_denied`・`team_disabled`・`too_many_attachments`・`user_not_found`・`channel_not_found` | 確かめた(どの名がどのステータスかの対応は頁に無い) |
| 回数制限 | incoming webhooks は 1 回/秒("Short bursts >1 allowed")。超えると HTTP 429 と `Retry-After`(秒) | 確かめた |
| 長さ | `chat.postMessage` の頁: `text` は 4,000 字以下を勧め、40,000 字を超えると切られる(`message_truncated`)。section ブロックの `text` は最大 3,000 字。**Incoming Webhook の頁自体には長さの記述が無い** | 確かめた(webhook に同じ値が当たるかは頁に無い) |
| `text` が無い時 | `no_text`: "the `text` attribute was missing from the payload" | 確かめた。`blocks` だけの本文が通るかは頁に書かれていない |
| メッセージの削除 | "Incoming webhooks do not allow you to delete a message after it's been posted." | 確かめた |
| URL は秘密 | "Your webhook URL contains a secret. Don't share it online, including via public version control repositories. Slack actively searches out and revokes leaked secrets." | 確かめた |

### 決め(正確さを落とさぬ側)

- **T0-6(送る形)**: 本文は `{"text": "…"}` の**上位の `text` だけ**(Block Kit は使わない)。`blocks` だけの本文が通るかが頁に無く、`text` が無いと `no_text` で失敗するため。長さは 4,000 字以下に収める(長い要約は切って Issue の URL を残す)。`link_names`・`parse` は渡さない(渡さなければ、メンション化は既定で無効)。
- **T0-7(エスケープ)**: 題・製品名・版・深刻度の字・URL など、**外から来た字はすべて** `&`(最初に)→ `&amp;`、`<` → `&lt;`、`>` → `&gt;` に置き換えて `text` に入れる。全体を符号化しない。`<` を置き換えるので、`<!channel>`・`<@U…>` などの特別な記法は働かぬ。
- **T0-8(失敗)**: HTTP 200 で本文が `ok` のときだけ成功。それ以外(4xx・5xx・429・200 でも `ok` 以外・接続の失敗・時間切れ)は失敗として知らせる(`NotifyError`)。理由は 1 行(ステータスと、返ってきた応答の名前だけ。URL は入れない)。再試行はしない(仕様)。429 の `Retry-After` に従って待つことはしない(失敗として次回の再通知の仕組みに任せる)。応答の本文は 1 行目の短い字だけを載せ、URL・秘密を含みうる字を載せない。

## 5. GitHub の自動リンク・メンション(項目 6)

出典: <https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/autolinked-references-and-urls>(`[gh-docs:get-started/writing-on-github/working-with-advanced-formatting/autolinked-references-and-urls]`)・<https://docs.github.com/en/get-started/writing-on-github/getting-started-with-writing-and-formatting-on-github/basic-writing-and-formatting-syntax>(`[gh-docs:…/basic-writing-and-formatting-syntax]`)。2026-11-27 16:25。

### 自動リンク(確かめた)

頁の字: "Within conversations on GitHub, references to issues and pull requests are automatically converted to shortened links." / "Autolinked references are not created in wikis or files in a repository."(Issue の本文・コメントは「conversations」)。

| 書いた字 | 働き(公式の表) |
| --- | --- |
| Issue または PR の URL | 短いリンク `#26` になる |
| `#26` | Issue または PR へのリンク |
| `GH-26` | 同上 |
| `jlord/sheetsee.js#26`(`owner/repo#番号`) | 他のリポジトリの Issue または PR へのリンク |
| コミットの URL | 短い hash のリンク |
| SHA(例は 40 字) | コミットへのリンク |
| `jlord@a5c3785…`(`user@SHA`)・`jlord/sheetsee.js@a5c3785…`(`owner/repo@SHA`) | コミットへのリンク |
| ラベルの URL(同じリポジトリのみ) | ラベルとして表示 |

- **他のリポジトリを指す参照は、相手の Issue に逆向きのリンク(backlink)を作る**: "By default, references generate a backlink. For example, manually linking to an issue in a pull request will automatically generate another link from the issue back to the pull request."(`redirect.github.com` に替えれば避けられる、と同頁にある。URL についての記述)。Claude が書いた字に `owner/repo#5` があれば、他者のリポジトリの Issue に、このツールの Issue への逆リンクが付く可能性がある。
- 短い hash(7 字など)も SHA として扱われるかは、頁に書かれていない(表の例はすべて 40 字)。**実機が要る**。

### メンション(確かめた)

頁の字: "You can mention a person or team on GitHub by typing @ plus their username or team name. This will trigger a notification and bring their attention to the conversation. **People will also receive a notification if you edit a comment to mention their username or team name.**" / "A person will only be notified about a mention if the person has read access to the repository and, if the repository is owned by an organization, the person is a member of the organization."

- 公開リポジトリでは、読む権限は誰にでもあるので、`@名前` は実在の利用者に通知を飛ばしうる。
- **編集でも通知が飛ぶ**: Issue の本文を書き換える(失敗用 Issue の本文の更新・分けた本文の足し直し)ときも、メンションが残っていれば通知が飛ぶ。

### コードの中(公式に記述なし)

頁の字は "You can call out code or a command within a sentence with single backticks. The text within the backticks will not be formatted." と、トリプルバッククォートでコードのブロックにする説明だけで、**コードの中で `@名前`・`#番号`・`GH-番号`・`owner/repo#番号` が働かぬとは書いていない**。コードブロックの頁(`creating-and-highlighting-code-blocks`)にも、メンション・自動リンクの記述は無い。バックスラッシュのエスケープも、頁では「Markdown の整形の字」についてだけで(例は `\*`)、`\@`・`\#` が自動リンク・メンションを止めるとは書いていない。

→ **判定: 実機が要る**(本物の GitHub の Issue で、コード内の `#番号`・`@名前` の描画と通知を見る。通知を飛ばさぬよう、自分のアカウント名と自分のリポジトリの番号で試す)。

### 決め(正確さを落とさぬ側)

- **T0-9(本文に入れる前の処理)**: コードブロック・インラインコードの**外**にある `@名前`・`#番号`・`GH-番号`・`owner/repo#番号`・短い hash らしい字(7〜40 字の 16 進)は、働かぬ形にする。働かぬ形は「インラインコードで囲む」(公式が「整形されない」と書く唯一の形)。コードの中にある字は変えない(引用の照合のため。#02 の決め)。コードの中で働かぬかは公式に無いので、`docs/first-run.md` の手動実行で、本物の Issue の描画を見て確かめる(実機が要る)。働いていたら、その時点で引用の置き方を直す(#04)。
- **T0-10**: 失敗用 Issue の本文を書き換えるとき(編集でも通知が飛ぶ)も、同じ処理を通す。Issue の本文に入れる外から来た字(取得元の題・Claude の文)は、すべて 1 か所の関数を通す。

## 6. GitHub REST API と `GITHUB_TOKEN`(項目 4・7)

出典(`[gh-page]` は REST の頁): <https://docs.github.com/en/rest/issues/issues>・<https://docs.github.com/en/rest/issues/comments>・<https://docs.github.com/en/rest/issues/labels>・<https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps>・<https://docs.github.com/en/rest/security-advisories/repository-advisories>・<https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api>・<https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api>・`[gh-docs:actions/concepts/security/github_token]`・`[gh-docs:actions/tutorials/authenticate-with-github_token]`・`[gh-docs:actions/reference/workflows-and-actions/workflow-syntax]`(permissions の節)・`[gh-docs:actions/reference/workflows-and-actions/events-that-trigger-workflows]`。取得は 2026-11-27 16:24〜16:29。

### 各口と要る権限(確かめた)

「Fine-grained access tokens for …」の欄の字による。`GITHUB_TOKEN` は GitHub App のインストールの access token(IAT)で、各口の頁の対象に "GitHub App installation access tokens" がある(`[gh-docs:actions/concepts/security/github_token]`: "The `GITHUB_TOKEN` secret is a GitHub App installation access token.")。

| やりたい事 | 口 | 要る権限(頁の字) | 備考(頁の字) |
| --- | --- | --- | --- |
| Issue の作成 | `POST /repos/{owner}/{repo}/issues` | "Issues" repository permissions (write) | 応答 201。本文のほか `title`(必須)・`labels` など。"Creating content too quickly using this endpoint may result in secondary rate limiting."・"This endpoint triggers notifications."・Issue が無効なら 410。422 は "Validation failed, or the endpoint has been spammed." |
| Issue の本文の編集・閉じる | `PATCH /repos/{owner}/{repo}/issues/{issue_number}` | "Issues" write **または** "Pull requests" write | `body`・`state`(`open`/`closed`)・`state_reason`・`labels`(置き換え)。応答 200 |
| Issue の一覧 | `GET /repos/{owner}/{repo}/issues` | "Issues" read(公開リポジトリは認証も不要) | `state`(`open`(既定)・`closed`・`all`)・`labels`("A list of comma separated label names")・`per_page`(最大 100・既定 30)・`page`・`sort`・`direction`・`since`。"Only open issues will be listed."は `state` 既定の説明。**PR も返る**("You can identify pull requests by the `pull_request` key") |
| コメントの一覧 | `GET /repos/{owner}/{repo}/issues/{issue_number}/comments` | "Issues" read または "Pull requests" read | `per_page`(最大 100)・`page` |
| コメントの作成 | `POST /repos/{owner}/{repo}/issues/{issue_number}/comments` | "Issues" write または "Pull requests" write | `body`(必須)。通知が飛ぶ。作りすぎると二次の制限 |
| ラベルの一覧 | `GET /repos/{owner}/{repo}/labels` | "Issues" read または "Pull requests" read | `per_page`(最大 100) |
| ラベルの作成 | `POST /repos/{owner}/{repo}/labels` | "Issues" write または "Pull requests" write | `name`(必須)・`color`(`#` 抜きの 16 進)・`description`(100 字以下)。既にあれば 422(頁に書かれた 422 の理由は "Validation failed, or the endpoint has been spammed.") |
| ラベルを足す | `POST /repos/{owner}/{repo}/issues/{issue_number}/labels` | "Issues" write または "Pull requests" write | `labels`("The labels to add to the issue's existing labels") |
| コメントの編集 | `PATCH /repos/{owner}/{repo}/issues/comments/{comment_id}` | "Issues" write ほか(頁の対応表では「複数の権限、または別の権限でもよい」) | 本ツールは使わぬ見込み(コメントは足すだけ) |

- `permissions-required-for-github-apps` の頁の対応表でも、上の書き込みの口はすべて「Issues」の write に載っている(`POST /repos/{owner}/{repo}/issues`・`PATCH …/issues/{issue_number}`・`POST …/issues/{issue_number}/comments`・`POST …/labels`・`POST …/issues/{issue_number}/labels`)。読む口(`GET …/issues`・`GET …/labels`)は「Issues」の read。
- **`issues: write` だけで足りる**。`contents: write` は REST の Issue の口には要らない。記録のブランチへの `git push` に使う(下の「実機が要る」)。`pull-requests`・`metadata` を足す必要も、頁の対応表からは見当たらない(`metadata: read` は `GET /repos/{owner}/{repo}` などで必要だが、`GITHUB_TOKEN` には常に付く。この点は頁に明記が無いが、本ツールは Issue の口しか使わぬ)。
- **write が read を含むか**は、頁に明記が無い(`permissions` の値は `read|write|none`)。ただし公開リポジトリの読み取りは権限なしで通る。非公開のリポジトリで読む口が通るかは、初回の実行で見る(実機が要る)。
- `permissions` に 1 つでも書くと、書かなかった権限はすべて `none` になる `[gh-docs:actions/reference/workflows-and-actions/workflow-syntax]`("If you specify the access for any of these permissions, all of those that are not specified are set to `none`.")。workflow の既定の権限に頼らず、要る物だけを書く(`issues: write`・`contents: write`)。
- 組織・リポジトリの設定で `GITHUB_TOKEN` の既定の権限を絞れるが、workflow の `permissions` が最終的に調整する(同頁)。

### ラベルが黙って捨てられる(確かめた・要注意)

Issue の作成: "`labels` … NOTE: Only users with push access can set labels for new issues. Labels are silently dropped otherwise." 更新でも同じ("Without push access to the repository, label changes are silently dropped.")。`GITHUB_TOKEN` が「push 権限」を持つとみなされるか(`issues: write` と `contents: write` を付けたときに)は、頁に書かれていない(実機が要る)。

**決め T0-11**: Issue を作った(更新した)後、**応答の `labels` が望んだ物をすべて含むか**を調べ、足りなければ失敗として知らせる(黙ってラベル無しの Issue を成功とはしない)。ラベルが無ければ作る(`GET …/labels` → `POST …/labels`)。**実装(089bc75)は、後からラベルを足す口(`POST …/issues/{n}/labels`)を持たず、失敗にするだけ**(落ちる原因の push の権限が無いことは、後から足す口でも同じに落ちうるため)。ラベルの落ちた Issue は、ラベルの一覧に出ず次回に二重になりうる(`docs/issue.md` 2 節・`docs/first-run.md` 4-1)。

### 本文の上限(公式に記述なし)

調べた範囲(Issue・コメント・ラベルの各口の頁、OpenAPI の記述 `github/rest-api-description`、Issue を作る手順の頁)に、本文・コメントの**字数の上限の記述は無い**(`65536`・`65,536` を含む記述の検索で 0 件)。ラベルの `description`(100 字以下)・題(`docs/issue.md` が 256 字とする)以外は書かれていない。65,536 という値は二次情報(コミュニティの議論など)にしか見えず、**確かめられていない**(文字数かバイト数かも不明)。

→ **判定: 実機が要る**。**決め T0-12**: 1 つの本文・コメントは 60,000 バイト(UTF-8)以下に分ける(`docs/issue.md` 7 節の決めと同じ。二次情報の値に届かず、字数でもバイトでも超えない側)。上限に当たって 422 が返れば、失敗として知らせる(黙って切らない)。本物の上限は `docs/first-run.md` では確かめない(大きな本文を本物に送らない)。

### 一覧で照らす(確かめた事)

- ラベルで絞って `state=all` で一覧すれば、閉じた Issue も入る(`state` の取りうる値に `all`)。**検索の API は使わぬ**(仕様のとおり)。`labels` に複数を書いたときの結合(AND か OR か)は頁に書かれていない。本ツールは `advisory-runbook` の 1 つだけで絞る。
- 頁が増えたら `Link` ヘッダで続きを取る(`per_page` 最大 100)`[gh-docs:rest/using-the-rest-api/best-practices-for-using-the-rest-api]` 系の頁。一覧は PR も返すので `pull_request` の欄があるものは除く。

### 回数の制限(確かめた)

`[gh-docs:data/reusables/rest-api/…]`(`rate-limits-for-the-rest-api` の頁が取り込む部品)の字:

- 認証なし: "The primary rate limit for unauthenticated requests is 60 requests per hour." 認証なしは "associated with the originating IP address, not with the user or application"。
- `GITHUB_TOKEN`: "The rate limit for `GITHUB_TOKEN` is 1,000 requests per hour per repository."
- 二次の制限: 同時 100 件まで・"no more than 80 content-generating requests per minute and no more than 500 content-generating requests per hour"(コンテンツを作る口。口によってはもっと低い)・REST の POST・PATCH・PUT・DELETE は 1 件 5 点(1 エンドポイントに 900 点/分)。"These secondary rate limits are subject to change without notice."
- `[gh-page:rest/using-the-rest-api/best-practices-for-using-the-rest-api]`: "If you are making a large number of `POST`, `PATCH`, `PUT`, or `DELETE` requests, wait at least one second between each request."・二次の制限は 403 または 429(`retry-after` があれば、その秒数のあいだ再試行しない)。

**決め T0-13**(書き込みの間の 1 秒は実装済み: 7f42adb): 書き込み(Issue・コメント・ラベルの作成・編集)の間は少なくとも 1 秒あける。403・429 は(`retry-after` を守る再試行をせず)その回の失敗として知らせる(仕様: 再試行しない。二重の作成は印で防ぐので、次回の実行で続きから進む)。

### php-src の GHSA の取得(項目 7)

- #01 の実物(`docs/sources.md` 1-2 節): `GET https://api.github.com/repos/php/php-src/security-advisories?per_page=100&sort=published&direction=desc` を**認証なし**で取り、HTTP 200・83 件・1 頁(`Link` ヘッダ無し)・838 KB(2026-11-27T10:10:42)。100 件を超えれば `Link: rel="next"` で続きを取る(`sources/php.py` は次の頁が `api.github.com` でなければ失敗にする)。
- 公式の頁(`List repository security advisories`)の字: "This endpoint can be used without authentication or the aforementioned permissions if only public resources are requested." 付けるなら "Repository security advisories" repository permissions (read) の token だが、`GITHUB_TOKEN` に指定できる権限の一覧(`permissions` の値)に、この権限は無い(`security-events` は別の物)。したがって workflow の `permissions` では足せず、公開分の取得は上の「認証も権限も要らない」に頼る。
- 回数: 認証なしは 60 回/時間(IP 単位)。本ツールの 1 回の実行は GHSA を 1〜数回(100 件ごとに 1 回)・Apache の一覧を 1 回呼ぶ。6 時間おきなら 1 日に数回なので、**回数だけなら認証なしでも足りる**。ただし認証なしの枠は IP 単位で、ホステッドランナーの IP を他の利用者と分け合うかは、調べた公式の頁に書かれていない(`docs/sources.md` 3 節の「共有する」は推測)。分け合うなら他者の呼び出しで枯れうる。
- `GITHUB_TOKEN` を付ければ 1,000 回/時間/リポジトリ(上)。

**決め T0-14**: CI では php-src の GHSA の取得に `GITHUB_TOKEN` を付ける(`sources/php.py` の `github_token` 引数。`api.github.com` にだけ送る作りで、他のホストへは送らぬ)。付けて 401・403 が返ったら、**認証なしに黙って切り替えず**、製品の取得の失敗として知らせる(失敗用 Issue に載る)。理由: 失敗を隠さぬ側。ただし、他のリポジトリの公開分を、この repo の token で読めるかは公式の頁に無い(実機が要る)ので、初回の実行(`docs/first-run.md`)の PHP の取得の行で確かめる。
**済み(36b7850)**: `run-scheduled`・`run-manual` は環境変数 `GITHUB_TOKEN` を、php と Apache の取得だけに渡す(`run.py` の `GITHUB_TOKEN_PRODUCTS`。Apache の一覧の取得 `sources/apache.py` にも同じ `github_token` の口を足した)。token は `api.github.com` への呼び出しにだけ付き、`raw.githubusercontent.com` へは送らぬ。401・403 は認証なしにやり直さず、取得の失敗になる。Apache の一覧(`apache/httpd-site`)も他のリポジトリの公開分なので、この repo の token で読めるかは php と同じく実機で確かめる(R8)。

## 7. workflow を作る人への前提

公式の頁で確かめた、workflow の挙動(workflow を作るとき、ここを土台にする)。

- **`schedule`**: `[gh-docs:actions/reference/workflows-and-actions/events-that-trigger-workflows]`: "Scheduled workflows will only run on the default branch."・"In a public repository, scheduled workflows are automatically disabled when no repository activity has occurred in 60 days."(「repository activity」に記録のブランチへの commit が入るかは書かれていない。実機が要る)・cron の `@daily` などの別名は使えない(頁に注記あり)。開始の遅れに関する注記もあるが、その部品(`schedule-delay`)の中身は読んでいない。定期実行の通知は「cron の行を最後に変えた利用者」に送られる。
- **`workflow_dispatch`**: Run workflow のボタンは、workflow のファイルが**デフォルトブランチ**にあるとき出る。入力は `type: choice`(選択肢)・`boolean`・文字などを宣言できる(同頁)。
- **`GITHUB_TOKEN` による push は、新しい workflow の実行を起こさない**("events triggered by the `GITHUB_TOKEN` will not create a new workflow run"。例外は `workflow_dispatch`・`repository_dispatch`)。記録のブランチへの push が workflow を再起動することは無い。
- **`permissions`**: 上の 6 節。

## 8. 実機が要る項目の一覧(`docs/first-run.md` の手順に回す物)

| # | 何を確かめるか | 何を見るか(Actions のログ・本物の画面) | 結果(10-6・10-7) |
| --- | --- | --- | --- |
| R1 | ホステッドランナーで、10 節の手順(署名の検査 → SHA256 → `$RUNNER_TEMP/claude-bin/claude`)で入り、`claude --version` が `2.1.332 (Claude Code)` になる(2 節・10 節) | 手順 `Install Claude Code (pinned and verified)` の最後の行 `claude --version: 2.1.332 (Claude Code)` | 合格(手順 4) |
| R2 | `~/.local/share/claude/versions/2.1.332` の SHA256 が署名を確かめた manifest の `linux-x64` の値(`a2df1f41…d026`)と一致する(2 節) | 検査の行 | 合格(手順 4) |
| R3 | `$GITHUB_PATH` に足した `claude-bin` で、後の手順から `claude` が見つかる(10 節) | 手順 `Check that Claude Code did not change version` の行 | 合格(手順 4) |
| R4 | `CLAUDE_CODE_OAUTH_TOKEN`(または `ANTHROPIC_API_KEY`)だけで、`claude.py` が組む引数(`--restricted` と `--plugin-dir` など)の `claude -p` が認証できる。公式の頁にこの組の例は無い(3 節) | 手動実行の記録(`--record-dir`)の `system/init` と終了コード・認証の失敗が出ていないこと | 合格(手順 4) |
| R5 | `CLAUDE_CONFIG_DIR` に空のディレクトリを指して、`claude -p` が最後まで走る(3 節。`~/.claude.json` が置き場に従うかは頁に書かれていない) | 同上 | 合格(手順 4) |
| R6 | `issues: write` と `contents: write` の `GITHUB_TOKEN` で、Issue の作成・編集・コメント・ラベルの作成と付与が通る。作った Issue にラベルが付く(「黙って捨てられる」条件に当たらない)(6 節) | 手動実行で作られた Issue のラベル。応答の `labels` の検査の行 | 合格(手順 4) |
| R7 | 記録のブランチへの `git push`(`contents: write`)が通る。push が workflow を起こさない(6・7 節) | 初回の定期実行のログ・ブランチの中身 | 合格(手順 3) |
| R8 | 他のリポジトリ(php-src の公開 GHSA・`apache/httpd-site` の一覧)を、この repo の `GITHUB_TOKEN` を付けて取れる(6 節) | 初回の実行で `state.json` に `php` と `apache` がある・失敗の項目なし | 合格(手順 3) |
| R9 | 本文・コメントの上限の字数(公式に記述なし)。大きな本文を本物に送らずに、分ける規則(60,000 バイト)が正しいことだけを見る(6 節) | (確かめない。上限に当たれば 422 が失敗として出る) | 確かめない項目 |
| R10 | コードブロック・インラインコードの中の `@名前`・`#番号`・`owner/repo#番号` が、自動リンク・メンションにならず、通知も飛ばない(5 節) | 手動実行で作られた Issue の描画(手順は `docs/first-run.md` 9-1。結果は 10-7 節の表へ) | 合格(10-7 節) |
| R11 | 短い hash(7 字など)の自動リンクが働くか(5 節。働かぬなら処理は不要・働くなら T0-9 のとおり囲む) | 同上(手順は `docs/first-run.md` 9-2。結果は 10-7 節の表へ) | 合格(10-7 節) |
| R12 | public リポジトリで、記録のブランチへの commit が「repository activity」として定期実行の無効化(60 日)を止めるか(7 節) | 60 日後でなければ確かめられぬ。README に「無効化されたら Actions の画面で有効にする」と書く | 未確かめ(60 日後) |
| R13 | Slack の Webhook に、4 節の形で送ると `ok` が返り、通知の表示(5 行・URL・字の崩れなし)が字どおりになる。`&` `<` `>` の置き換えは本物では試さず(任意の題を送る口が無い)、`tests/test_notify_slack.py` の `escape_text` の試験でのみ確かめた | Slack の画面・手動実行の通知の行(手順は `docs/first-run.md` 9-3。結果は 10-7 節の表へ) | 表示は合格(10-7 節)。置き換えは試験のみ |
| R14 | `write` が `read` を含むか(非公開リポジトリで一覧が通る)(6 節) | 初回の実行の一覧の行 | 合格(手順 4) |

## 9. 決めたこと(この文書で、字の足りなかった所。正確さを落とさぬ側)

| # | 決め |
| --- | --- |
| T0-1 | (T6-1 で改めた: 10 節) Claude Code は文書にある `install.sh \| bash -s 2.1.332` で入れ、入れた後に `claude --version` を検査して外れたら Claude を呼ばず失敗。公式 action・npm・直接のバイナリ取得は採らぬ |
| T0-2 | (解消: `claude.py` の `FIXED_ENV` が `DISABLE_UPDATES=1` を子に渡す。workflow も入れた後の `claude` に同じ値を付ける) 更新を止める `DISABLE_UPDATES=1` は、T0 の時点の `claude.py` では子に届かなかった。`FIXED_ENV` に足すか `pass_env_names` の口が要る(持ち主へ)。直るまでは記録の `claude --version` をジョブの最後で検査 |
| T0-3 | 認証の道は 1 つだけ。2 つ以上あれば Claude を呼ばず失敗(名前だけ出し、値は出さぬ)。`ANTHROPIC_AUTH_TOKEN` を含めて数え、workflow では設定しない。`--pass-env` で渡した `CLAUDE_CODE_USE_BEDROCK`・`_VERTEX`・`_FOUNDRY`(値が空でない物)は、合わせて 1 道として数える |
| T0-4 | `CLAUDE_CONFIG_DIR` はジョブごとの空のディレクトリ(`$RUNNER_TEMP` の下)。`HOME` は変えず、空である前提に頼らぬ |
| T0-5 | 起動の記録の検査は CI でも緩めず、そのまま効かせる |
| T0-6 | Slack は上位の `text` だけ(Block Kit は使わぬ)・4,000 字以下・`link_names`/`parse` は渡さぬ |
| T0-7 | 外から来た字はすべて `&` `<` `>` をエスケープ(`&` を最初に)して `text` へ |
| T0-8 | HTTP 200 かつ本文 `ok` だけが成功。ほかは失敗として知らせ(ステータスと応答の名前だけ・URL は出さぬ)、再試行・`Retry-After` 待ちはしない |
| T0-9 | コードの外の `@名前`・`#番号`・`GH-番号`・`owner/repo#番号`・hash らしい字はインラインコードで囲む。コードの中は変えず、働かぬかは実機で確かめる |
| T0-10 | 失敗用 Issue の本文の書き換え(編集でも通知が飛ぶ)も同じ処理を通す。外から来た字は 1 か所の関数を通す |
| T0-11 | Issue の作成・更新の後、応答の `labels` を検査し、足りなければ失敗として知らせる(実装 089bc75。後から足す口は持たぬ) |
| T0-12 | 本文・コメントは 60,000 バイト以下に分ける(`docs/issue.md` と同じ)。422 は失敗として知らせる |
| T0-13 | 書き込みの間は 1 秒以上あける(実装 7f42adb)。403・429 はその回の失敗(再試行しない) |
| T0-14 | CI では php-src の GHSA と Apache の一覧に `GITHUB_TOKEN` を付ける(済み: 36b7850)。401・403 は認証なしに切り替えず製品の取得の失敗 |

## 10. workflow(T6)

足した物: `.github/workflows/scheduled.yml`(定期実行)・`manual.yml`(手動実行)・`ci.yml`(既存。外部の action を hash で固定し、`persist-credentials: false` と `timeout-minutes` を足した。のちに actionlint の 2 手順を足した。10-3 節)・`tests/test_workflows.py`。配線の流れは `docs/scheduled.md`(2 節)。ここは workflow の側の決めと、設定の一覧。

### 10-1. 作りの要点

| | `scheduled.yml` | `manual.yml` |
| --- | --- | --- |
| 起動 | `schedule`(`23 */6 * * *` = 6 時間おき・UTC)と `workflow_dispatch`。cron の行の上に「ここを変えると頻度が変わる」の注記 | `workflow_dispatch` だけ。入力 `product`(`choice`: nginx・apache・php・node の 4 つ)と `version`(文字) |
| 呼ぶ口 | `run-scheduled --state-dir <記録のブランチの写し> --out-dir …` | `run-manual --product … --version … --out-dir …`(`--state-dir` は取らぬ) |
| `permissions` | `contents: write`(記録のブランチへの push)・`issues: write`。workflow の先頭に明記し、ジョブでは足さぬ | `contents: read`(チェックアウトのみ)・`issues: write`。リポジトリには何も書かぬ |
| `concurrency` | `group: advisory-runbook`・`cancel-in-progress: false` | 同じ組(同時に走らせず、走り中を殺さず待たせる) |
| `timeout-minutes` | 60 | 30 |
| 記録のブランチ | `advisory-runbook-state` を `$RUNNER_TEMP/record` にチェックアウトし、変わった回だけ `state.json`・`failures.json` を push | **触らぬ(チェックアウトもせぬ)** |
| main | 何も commit・push せぬ(コードは `persist-credentials: false` でチェックアウト) | 同じ |

手順の順(`scheduled.yml`): コードのチェックアウト → Python 3.12 → 道具の依存(`pip install --require-hashes -r requirements.txt`・`pip install --no-deps -e .`)→ Claude Code を入れる → 設定の置き場を作る → 記録のブランチをチェックアウト → `run-scheduled` → 記録を push → 版が動いていないかの再検査 → 終了コードで赤にする。`manual.yml` は先頭に入力の検査があり、記録のブランチの 2 手順と push が無い。両者の「入れる」までの手順は**同じ文**(試験が同一であることを確かめる)。

### 10-2. シークレットと設定の一覧

| 名 | 置き場 | 要るか | 使い道 |
| --- | --- | --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | リポジトリのシークレット | **この行か次の行のどちらか 1 つ** | `claude setup-token` で作るサブスクリプションのトークン(3 節) |
| `ANTHROPIC_API_KEY` | リポジトリのシークレット | 同上 | API キー(API の課金になる) |
| `SLACK_WEBHOOK_URL` | リポジトリのシークレット | 任意 | Slack の Incoming Webhook の URL。無ければ Slack へは送らぬ(失敗にならぬ) |
| `GENERIC_WEBHOOK_URL` | リポジトリのシークレット | 任意 | 汎用 Webhook の URL。無ければ送らぬ |
| `GENERIC_WEBHOOK_SECRET` | リポジトリのシークレット | 任意 | あれば本文の HMAC-SHA256 をヘッダーに付ける(`docs/notify.md`) |
| `GITHUB_TOKEN` | Actions が自動で渡す | 設定は要らぬ | Issue・コメント・ラベルの REST の口と、記録のブランチの push。権限は `permissions`(10-1) |
| `GITHUB_REPOSITORY` | Actions の既定の値(workflow が `github.repository` を明示) | 設定は要らぬ | 操作するリポジトリ(`owner/repo`) |
| `ADVISORY_RUNBOOK_LANG` | リポジトリの変数(Variables) | 任意(既定 `ja`) | 手順書・Issue・通知の言語。`ja` か `en`。それ以外は引数の誤りで赤 |

- 認証の道が**1 つも無い・2 つ以上ある**回は、`run-scheduled` が Claude を呼ばず、取得と検知は走り、失敗用 Issue に載せて赤で終わる(T0-3・`docs/scheduled.md` 5 節)。
- シークレットは、要る手順の `env:` にだけ置く(認証と通知は `Run`、`GITHUB_TOKEN` は記録のブランチの 2 手順と `Run`)。ジョブ全体の `env:` には置かず、Claude Code を入れる手順には渡さぬ。`set -x` は使わず、値を `echo` しない。
- Bedrock・Vertex の変数は workflow に書かぬ(README に書くだけ・T0 の決めのまま)。道具の側には、変数の**名前**を渡す口がある: `runbook`・`run-scheduled`・`run-manual` の `--pass-env NAME`(繰り返せる)。名前だけで、値は渡さず・どこにも書かぬ。**渡した `CLAUDE_CODE_USE_BEDROCK`・`_VERTEX`・`_FOUNDRY`(値が空でない物)は、認証の道として数える**(合わせて 1 道。シークレットと併せて 2 つ以上なら Claude を呼ばず失敗。Bedrock だけなら呼ぶ。`docs/scheduled.md` 5 節)。渡さぬ物は子に届かぬので数えぬ。`NAME=値` の形や、渡せぬ名(`DISABLE_UPDATES` など `runbook/claude.py` の `FORBIDDEN_ENV_NAMES`)は、Claude を呼ぶ前に引数の誤り(終了コード 64)で止める。渡せぬ名の禁止は `build_env` の側にも残っている。

### 10-3. 外部の action と hash

`git ls-remote`(読むだけ・認証なし)で、公式のリポジトリの tag の指す commit を引いた。2026-11-27 16:38。どちらも軽い tag(注記付き tag ではない)で、指す先がそのまま commit。

| action | tag | commit |
| --- | --- | --- |
| `actions/checkout` | `v7.0.1` | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-python` | `v7.1.0` | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |

3 つの workflow の同じ行に、tag を行末の注記で書いた。

#### actionlint(`ci.yml` の 2 手順)

workflow のファイル自体を `actionlint` で検査する。公式の release(<https://github.com/rhysd/actionlint/releases>)から、版と SHA-256 を `ci.yml` に固定して取る。確かめた日時: 2026-11-30 00:53(JST)。

| 項目 | 値 |
| --- | --- |
| 版 | `v1.7.12`(release の公開 2026-03-30。GitHub の API の `releases/latest` が返した最新) |
| 取る物 | `actionlint_1.7.12_linux_amd64.tar.gz`(`https://github.com/rhysd/actionlint/releases/download/v1.7.12/…`) |
| SHA-256 | `8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8` |
| 値の出処 | release の `actionlint_1.7.12_checksums.txt` の行と、GitHub の API の `assets[].digest` の値が、**同じ**であることを手元で照らした。取ったアーカイブの `sha256sum` もこの値だった |

- 手順: 取る(`curl --fail --proto '=https' --tlsv1.2`)→ `sha256sum --check --strict` で固定の値と照らす → 一致したときだけ `tar` で `actionlint` だけを取り出す → 版を表示する → 次の手順で走らせる。**照らす前に取り出さず・走らせず**、`| bash` も公式の `download-actionlint.bash` も使わぬ。照らしに失敗すれば `set -euo pipefail` で手順が止まる。
- Python の版の組(3.12・3.13)のうち 3.12 の側だけで走らせる(workflow のファイルは Python の版に依らぬため)。`actions/checkout` は 1 つのまま。
- 手元の確かめ(本物の Actions は管理者): 同じ版を取って(同じ SHA-256 で照合)、3 つの workflow に走らせ、指摘 0・終了コード 0。`shellcheck`(公式の release の v0.11.0)を PATH に置いた場合も同じ(actionlint は `run:` の中の shell を `shellcheck` があれば検査する)。本物のランナーに `shellcheck` が入っているかは確かめておらず(公式の頁に当たっていない)、入っていれば同じ検査が `run:` の shell にも及ぶ。本物の Actions での結果は、`docs/first-run.md` の 1 の `ci` で見る。
- 版を上げるとき: 新しい release の `…_checksums.txt` の `linux_amd64` の行の値に、版と SHA-256 の 2 か所を書き換える。試験(`tests/test_ci_actionlint.py`)が、値の形・照らしが取り出しの前にあること・一致しないアーカイブは取り出されぬことを確かめる。

### 10-4. 決めたこと(T6-n。字の足りなかった所。正確さを落とさぬ側)

| # | 決め |
| --- | --- |
| T6-1 | **Claude Code は `\| bash` で入れず、署名つきの manifest で照らして入れる**(要件: pipe-to-shell を書かぬ)。(1)`claude.ai/install.sh` は使わぬ。(2)配布元から公開鍵・`manifest.json`・`manifest.json.sig` を取り、`gpg --verify` が `GOODSIG` と `VALIDSIG` を出し、署名の鍵(または親の鍵)の指紋が固定した `31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE`(`[doc:setup]` が載せる指紋)と一致することを確かめる。(3)manifest の `version` が固定した版で、`platforms.linux-x64.checksum` が 64 字の 16 進であることを確かめる。(4)`…/2.1.332/linux-x64/claude` を取り、SHA256 が manifest の値と一致することを確かめる。(5)`$RUNNER_TEMP/claude-bin/claude` に置き、`$GITHUB_PATH` に足し、`claude --version` が `2.1.332 (Claude Code)` と一致しなければ失敗。どれかが外れたら Claude を呼ばず止める。**バイナリの URL の形(`<配布元>/<版>/<platform>/claude`)は文書の頁には無く、`install.sh` を読んで得た(2 節の `[script]`)。** T0-1 が「採らぬ」とした理由の「頁に無い」は残るが、`\| bash` を使えぬ・署名の検査より前に動く物を作らぬ、を優先した。この開発機で同じ手順を実際に動かし(本物の配布元から取る・`claude --version` だけを走らせた)、署名の検査・SHA256・版の表示が通ることを見た。ホステッドランナーでの動作は R15 |
| T6-2 | 外部の action は `actions/checkout`(v7.0.1)と `actions/setup-python`(v7.1.0)の 2 つだけ。直前の tag を選ばず最新の tag を引いた。`ci.yml` は元が `v4`・`v5` で、`v7` への移行の影響は読んでいない(R19) |
| T6-3 | `permissions`: 定期実行は `contents: write`・`issues: write`、手動実行は `contents: read`・`issues: write`(リポジトリに書かぬので `write` を持たせぬ)、`ci.yml` は `contents: read`。6 節のとおり REST の口は `issues: write` だけで足り、他は足さぬ |
| T6-4 | コードのチェックアウトは `persist-credentials: false`(main に push できる資格を作業木に残さぬ)。記録のブランチの `git` は、token を環境変数 `GIT_CONFIG_*` の `http.<サーバ>/.extraheader`(Basic)で渡す。引数にも `.git/config` にも残さず、符号化した値は `::add-mask::` で隠す。試験は、これらの手順を本物の `git` とディスク上の bare リポジトリで走らせ、token の値が出力に出ぬことも見る |
| T6-5 | `Run` の手順は終了コードを控えて自分は成功で終わり、後の手順が使う。`0` と `8` のときだけ記録を push する(進んだ記録は残す)。`9`・`10`・`64` は何も push せぬ(記録を保存できなかった・何も処理しなかった回の中途の状態を残さぬ)。最後に、控えた終了コードで赤にする。push の失敗(競合など)も赤にし、記録が進まなかった分は次回に印の Issue で二重を防ぐ |
| T6-6 | 記録のブランチの有無は `git ls-remote --exit-code` の戻り値で見る。`0` は有り、`2` は無し(空の履歴から作る)、それ以外(認証・通信の失敗)は「無い」と取らず失敗にする(別の履歴を作って後で push が拒まれるのを避ける) |
| T6-7 | `concurrency` の待ちは 1 件まで。公式の文言: "any existing `pending` job or workflow in the same concurrency group will be canceled and the new queued job or workflow will take its place"(`[gh-docs:data/reusables/actions/actions-group-concurrency]`)。走り中の物は殺さぬが、**待っている物は、後から待つ物に置き換わる**(待ちの手動実行が、後の定期実行の待ちに置き換わりうる)。同じ文書に待ちを増やす `queue: max` があるが、版の条件つきの記述(`actions-nga`)で github.com で使えるか確かめられておらぬので使わぬ(R17)。手動実行は結果が見えるので、置き換わったら Actions の画面で気づく |
| T6-8 | 手動実行の入力の検査は `grep` でなく bash の `[[ … =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]`(`grep` は行ごとに調べるので改行を含む値が通る)。製品は `case` で 4 つの名のどれかに限る。外れは終了コード 64 で、後の手順は走らぬ。値は `env:` で渡し、`run:` の字に `${{ }}` を書かぬ。版の形は `models.RELEASE_VERSION_RE` と同じ |
| T6-9 | commit の作者は `github-actions[bot]`、メールは `41898282+github-actions[bot]@users.noreply.github.com`(広く使われる bot の noreply の形)。公式の頁での確認は取っておらぬ(作者の表示にしか効かぬ)。commit の題は `chore: update the processed record` |
| T6-10 | 定期実行・手動実行の道具の依存は `pip install --require-hashes -r requirements.txt`(`pip` を最新にする手順は置かぬ)。`ci.yml` は元のまま。PyYAML は dev に足した(`pyyaml`・`types-pyyaml`・`requirements-dev.txt` は pip-compile・hash つきで作り直し、既存の版は動かず 2 つだけ増えた。CI の `Install` の段が `requirements-dev.txt` を入れるので、そこで入る) |
| T6-11 | `--record-dir`(Claude の呼び出しごとの記録)は渡さず、成果物(artifact)も上げぬ。理由: 記録の中身を全部は確かめておらず、成果物は読む権限のある者が取れる。したがって Actions のログに残るのは `run-scheduled`・`run-manual` の 1 行の要約(`docs/scheduled.md` 7 節)で、起動の記録の検査(`docs/claude-invocation.md` 10 節)が通ったことは、`claude_called` の数と、失敗の項目が出ていないこと(検査に落ちれば、そのイベントは失敗として Issue か失敗用 Issue に載る)で見る |

### 10-5. この文書で足した実機が要る項目

| # | 何を確かめるか | 何を見るか | 結果(10-6・10-7) |
| --- | --- | --- | --- |
| R15 | ホステッドランナーで、`install.sh` を使わず直接取ったバイナリ(`claude-bin/claude`)が `claude install` 無しで動く(T6-1) | 手順の最後の行 `claude --version: 2.1.332 (Claude Code)` と、`run-manual` の `claude_called=1` | 合格(手順 4) |
| R16 | `contents: write` の `GITHUB_TOKEN` を `http.<サーバ>/.extraheader` で渡した `git push` が記録のブランチへ通る(T6-4。R7 の具体) | 初回の定期実行の `Push the record` の行 `pushed the record to advisory-runbook-state` とブランチの中身 | 合格(手順 3) |
| R17 | 待ちの置き換わり(T6-7): 実行中に手動実行と定期実行を続けて起こしたときの挙動。`queue: max` が使えるか | Actions の画面で、置き換わった実行が `cancelled` になること(手順は `docs/first-run.md` 9-4。結果は 10-7 節の表へ) | 合格(状態の字が `cancelled` かは管理者の確かめ待ち・10-7 節) |
| R18 | **欠番**。番号は詰めない(詰めると、この文書・`docs/first-run.md`・過去の記録にある番号の参照が別の項目を指すおそれがあるため)。この番号の項目は無い | — | — |
| R19 | `actions/checkout` v7.0.1・`actions/setup-python` v7.1.0 が、`ci.yml` と 2 つの workflow で動く | CI の通過 | 結果の記録に無い(`ci` #2 は緑) |

実機が要らぬと確かめた物(この開発機で、ネットワークを手元だけにして試験した): 手動実行の入力の検査・Claude Code の入れ方の各分岐(署名が別の鍵・良い署名の行が無い・gpg が失敗・SHA256 が違う・manifest の版が違う・版の表示が違う・対応せぬ CPU)・記録のブランチの初回・2 回目・変わらぬ回・片方のファイルだけ・先の確かめの失敗。YAML は GitHub の公式の schema(`check-jsonschema` の `vendor.github-workflows`)に適合する。

### 10-6. 本物の確かめの結果(2026-11-29。この道具の管理者が、公開の前の非公開の repo で行った回の記録)

`docs/first-run.md` の 1・3・4 を、リポジトリの管理者が本物の GitHub の Actions の画面とログで確かめた。貼られたログの行を、この文書の期待と照らした。下の字がその記録で、ここに無い事は書き足していない。上の R の表の「結果」の列は、この節から写した(R10・R11・R13・R17 は 10-7 節から)。

- 1 push: `ci` #2(e9b9d97)が緑
- 3 初回の定期実行(scheduled #1・手動起動・緑): `advisory_runbook: scheduled run: events=0 claude_called=0 issues_created=0 comments=0 already_there=0 not_run=0 notices_sent=0 notices_failed=0 failing_items=0 state_written=true events_recorded=0`・`run-scheduled exit code: 0`・`pushed the record to advisory-runbook-state`。記録のブランチは 1 commit(fc89891・github-actions[bot]・`chore: update the processed record`)で、ファイルは `state.json` と `failures.json` だけ。`state.json` の `products` に nginx・apache・php・node の 4 つ → R7・R8・R16 合格
- 4 手動実行 nginx 1.30.3(manual #1・緑・43 秒): `advisory_runbook: manual run: events=1 claude_called=1 issues_created=1 comments=0 already_there=0 not_run=0 notices_sent=0 notices_failed=0`・`run-manual exit code: 0`。Issue #1「[advisory-runbook] nginx 1.30.3 セキュリティリリース(CVE 2 件)」、ラベル advisory-runbook・product:nginx・needs-review。CVE の一覧に「アドバイザリ ID」の列は出ていない。手動実行の後も記録のブランチの先頭は fc89891 のまま → R1〜R6・R14・R15・REST の API の版・ラベルの作成 合格
- Slack・汎用 Webhook は未設定(`notices_sent=0` は正常)。R13 は未確かめ
- 4-4(メンション・自動リンクの実験)・5(失敗の道)は未実施。R10・R11・R17・PATCH・コメントの作成は未確かめのまま残す

| 項目 | 結果 | 確かめた手順 |
| --- | --- | --- |
| R1〜R6・R14・R15 | 合格 | 4(手動実行) |
| R7・R8・R16 | 合格 | 3(初回の定期実行) |
| REST の API の版 | 合格 | 4(手動実行) |
| ラベルの作成 | 合格 | 4(手動実行) |
| R10・R11・R17 | 未確かめ | 4-4・5 が未実施 |
| R13 | 未確かめ | Slack が未設定 |
| Issue の編集(`PATCH`) | 未確かめ | 5 が未実施 |
| コメントの作成 | 未確かめ | 5 が未実施 |

R9(上限の字数)は確かめない項目、R12 は 60 日後でなければ確かめられぬ項目で、この確かめの対象ではない。R19 は、この確かめの記録に項目として挙がっていない(`ci` #2 は緑)。

### 10-7. 公開の前の確かめの結果(記入欄)

以下は、管理者が公開の前に、非公開の旧 repo で 2026-12-02 に確かめた結果。

`docs/first-run.md` 9 節の結果を書き込む表。9-5 の 2 行は未確かめ(管理者の決めで省いた)。R13 の `&`・`<`・`>` の行は、本物で試さぬことが決まっているので、その旨を書いてある。管理者が確かめた日時(JST)・合否・見た物(Actions の実行の URL・ログの行・Slack や Issue の見た目)を書く。管理者が言った字を、別の人が写してもよい。書いたら、上の 8 節・10-5 節の「結果」の列も、この表に合わせて直す。

| 項目 | 手順 | 日時 | 合否 | 見た物 |
| --- | --- | --- | --- | --- |
| R10 コード内の `@名前`・`#番号`・`owner/repo#番号` | `docs/first-run.md` 9-1 | 2026-12-02 00:39 | 合格 | 試しの Issue で、インライン 3 つとブロックの 2 行が等幅のままで、リンク・メンションにならず |
| R11 短い hash の自動リンク | 9-2 | 記録なし | 合格 | コードの中の 7 字の hash はコードのまま。コードの外の同じ hash はコミットへのリンクになった |
| R13 Slack の表示(5 行・URL・字の崩れなし) | 9-3 | 2026-12-02 00:37 | 合格 | 手動実行(nginx 1.30.8)・`notices_sent=1`・`notices_failed=0`・Slack に 5 行が字どおり・Issue の URL が正しい |
| R13 `&`・`<`・`>` の置き換え | 9-3 | — | — | 本物では試さず、`tests/test_notify_slack.py` の `escape_text` の試験でのみ確かめた |
| R17 手動実行と定期実行の重なり | 9-4 | 2026-12-02 00:40 台(分の記録なし) | 合格 | 定期実行 2 本はともに緑で止まらず、間の手動実行は待ちの後に緑でなく終わった。状態の字が `cancelled` かは管理者の確かめ待ち |
| Issue の編集(`PATCH` の本文・状態) | 9-5 | — | 未確かめ | 管理者の決めで省いた |
| コメントの作成 | 9-5 | — | 未確かめ | 管理者の決めで省いた |

## 出典

公式の文書(2026-11-27 に取得):

- Claude Code: <https://code.claude.com/docs/en/setup>・<https://code.claude.com/docs/en/authentication>・<https://code.claude.com/docs/en/env-vars>・<https://code.claude.com/docs/en/github-actions>・<https://code.claude.com/docs/en/headless>
- Claude Code の配布元(読むだけ): <https://claude.ai/install.sh>・<https://downloads.claude.ai/claude-code-releases/2.1.332/manifest.json>・同 `manifest.json.sig`・<https://downloads.claude.ai/keys/claude-code.asc>
- GitHub: <https://docs.github.com/en/rest/issues/issues>・<https://docs.github.com/en/rest/issues/comments>・<https://docs.github.com/en/rest/issues/labels>・<https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps>・<https://docs.github.com/en/rest/security-advisories/repository-advisories>・<https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api>・<https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api>・<https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/autolinked-references-and-urls>・<https://docs.github.com/en/get-started/writing-on-github/getting-started-with-writing-and-formatting-on-github/basic-writing-and-formatting-syntax>・<https://docs.github.com/en/actions/concepts/security/github_token>・<https://docs.github.com/en/actions/tutorials/authenticate-with-github_token>・<https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax>・<https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows>
- Slack: <https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks>・<https://docs.slack.dev/messaging/formatting-message-text>・<https://docs.slack.dev/apis/web-api/rate-limits>・<https://docs.slack.dev/reference/methods/chat.postMessage>・<https://docs.slack.dev/reference/block-kit/blocks/section-block>
