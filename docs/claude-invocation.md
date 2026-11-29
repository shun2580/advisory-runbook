# `claude -p` の呼び方の確認

このツールが Claude Code を非対話(`-p`)で呼ぶときの引数と、その引数が何を保証するかを、手元の `claude --help` と公式ドキュメントで確かめた記録。**ここに書いた引数は、`--help` か公式ドキュメントに書かれていたものだけ**で、推測では足していない。

- 確かめた日時: 2026-11-27 12:58〜13:03(JST)
- Claude Code の版: `2.1.332 (Claude Code)`(`claude --version`)
- この確認で実行したコマンド: `claude --version`、`claude --help`、`claude <サブコマンド> --help`、`claude mcp list`(一覧を見るだけ)、`claude plugin list`(一覧を見るだけ)。**プロンプトを渡す本物の `claude -p` は一度も実行していない**。
- 公式ドキュメント: <https://code.claude.com/docs/en/> 配下のページのみ(下の「出典」)。ブログ・Q&A サイトは使っていない。

## 出典の読み方

| 記号 | 意味 |
| --- | --- |
| `[help]` | 手元の `claude --help` の出力(版 2.1.332)の該当行 |
| `[doc:ページ名]` | 公式ドキュメントの該当ページの本文(文言どおり) |
| `[doc要約]` | ページが長く、ページ取得の仕組みが要約して返した部分。文言どおりではない。**実装前に原文で再確認する** |
| `[観測]` | この開発機で `claude mcp list`・`claude plugin list` を実行した結果、または設定ファイルの鍵の名前(値は見ていない) |

## 1. 判定の表

判定は次の 3 つのどれか。

- **確かめた**: `--help` と公式ドキュメントで確かめた
- **実機が要る**: 本物を走らせねば確かめられぬ(何を走らせれば確かめられるかを併記)
- **方法が無い**: 公式の方法が無い

| # | 項目 | 判定 | 結論(1 行) |
| --- | --- | --- | --- |
| 1a | プラグインのスキルを読ませる正式な方法 | 確かめた | `--plugin-dir <path>`(このセッション限り)で読ませ、プロンプトに `/プラグイン名:スキル名 引数` を書く形が公式の仕組み |
| 1b | その組(`-p` + `--plugin-dir` + 名前空間付きの呼び出し)が実際に動くか | **実機が要る** | 公式に、この組の例が無い。`--restricted` との併用で読み込まれるかも、文書に書かれていない。実機で `system/init` の `plugins`・`tools` と、スキルが展開されたかを見る |
| 1c | 代わりの案 | 確かめた | (B) 作業フォルダの `.claude/skills/<名>/SKILL.md`、(C) SKILL.md の本文をプロンプトとして渡す。詳細は 3 節 |
| 2a | 組み込みの道具を許可したものだけに絞る | 確かめた | `--tools "Read,Write"`(`""` で無し)。ただし MCP の道具には効かない `[doc:cli-reference]` |
| 2b | シェル・ネットワークを使えなくする | 確かめた | `--disallowedTools` に裸の道具名(`Bash` `PowerShell` `WebFetch` `WebSearch`)を書くと、その道具は Claude の文脈から消える。deny は allow に勝つ |
| 2c | MCP を使えなくする | 確かめた(一部**実機が要る**) | `--strict-mcp-config` + `--mcp-config` に空の設定、`--disallowedTools "mcp__*"`、環境変数 `ENABLE_CLAUDEAI_MCP_SERVERS=false` を重ねる。`--strict-mcp-config` が claude.ai の接続も外すかは文書に無い(実機で `system/init` の `mcp_servers` を見る) |
| 2d | 許可が無い呼び出しの扱い | 確かめた | `--permission-mode dontAsk` と `--permission-prompts none` で、確認が要る呼び出しはすべて拒否される |
| 2e | 書き込み先を作業フォルダに限る | 確かめた | `--restricted` がファイルの道具を作業フォルダ(と `--add-dir`)に限る `[help]`。書き込みは `Edit(パス)` の許可規則で絞る(`Write(パス)` という書き方は無い) |
| 3a | 構造化した出力(JSON)を受け取る | 確かめた | `--output-format json` と `--json-schema '<スキーマ>'`。検証済みの JSON は結果オブジェクトの `structured_output` に入る |
| 3b | 決まった路のファイルに書かせる | 確かめた | 可能(`Edit` の許可規則で路を絞る)。ただし標準出力で受ける方が、許す道具が 1 つ減る(4 節) |
| 3c | 会話の記録(どの道具を使ったか)を取り出す | **実機が要る** | `--output-format stream-json --verbose` の `system/init` が「モデル・道具・MCP サーバー・読み込んだプラグイン」を出す(文書に明記)。道具の使用そのもの(`tool_use`)がメイン会話のメッセージに出るかは、文書に明記が無い。実機で確かめる。ただし構造化出力については、公式の Agent SDK の頁が「`StructuredOutput` という名の `tool_use` が流れに出る」と書く(下の 3e)。本物の 1 回では `Read` の `tool_use` が出るかを見る |
| 3e | `--json-schema` を付けると Claude Code が足す道具 `StructuredOutput` | 確かめた(SDK の頁)・CLI の旗でも同じかは**実機が要る** | 公式の Agent SDK「Structured outputs」の頁(節「Recognize the StructuredOutput tool call」・<https://code.claude.com/docs/en/agent-sdk/structured-outputs>・2026-11-27 に確認)の字: "your message stream carries a tool call named `StructuredOutput` that you never defined. Claude Code adds this tool to the session, and the agent calls it to return its answer. The system init message lists it in the `tools` array, and each call arrives as two blocks:" / "A `tool_use` block named `StructuredOutput`, whose input is the object the agent produced for your schema" / "A `tool_result` block reading `Structured output provided successfully`"。頁は SDK の設定(`outputFormat` / `output_format`)の物で、コマンドの `--json-schema` が同じ仕組みかは書いていない。部品は、スキーマを渡したときに限り、この名 1 つを `tools` と `tool_use` で許す(10 節) |
| 3d | `--json-schema` と `stream-json` の併用で `structured_output` が出るか | **実機が要る** | 文書は `json` の結果にある場合だけ明記。`stream-json` の最後の `result` メッセージに入るかを実機で見る |
| 4a | 終了コード | 確かめた(粒度は粗い) | 成功は 0、失敗は 0 以外。SIGTERM は 143。個別の数は文書に無い |
| 4b | 全体の時間の上限の引数 | **方法が無い** | `claude` に実行時間の上限の引数は無い。呼ぶ側で切る。間接の上限は `--max-budget-usd`(`--help` にある)。`--max-turns` は公式の cli-reference にあるが、手元の 2.1.332 の `--help` には無いので、部品は使わない(2 節) |
| 4c | 上限に達したときの結果の種類 | **実機が要る** | 文書に、`--max-turns` 超過時の結果の種類(例 `error_max_turns`)の記載が無い。部品は `--max-turns` を使わぬので、この項は今の部品には効かない(使うことにした場合の確認事項。本物の実行が増える) |
| 5 | CI の認証の環境変数(名前のみ) | 確かめた | `CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY` ほか。優先順位は 5 節 |
| 6a | 手元の利用者の設定が入り込むか | 確かめた(一部**実機が要る**) | 既定では入り込む(公式の文言あり)。防ぎ方は 6 節。防いだ結果は実機で `system/init` を見て確かめる |
| 6c | hooks が走るか | 確かめた事と**実機が要る**事に分ける | 確かめた: `--restricted` は user・project・local の設定ファイルを無視する `[help]`。実機に回す: インストール済みのプラグイン(この開発機には `~/.claude/plugins/` がある)の hooks が止まるかは文書に無い。`--include-hook-events` を付け、`hook_started` などが 1 つも出ぬことを見る(8 節 k) |
| 6d | 組み込みのプラグイン(`cc-plugin-*`)を外す正式な方法 | **方法が無い** | 非対話で、設定を書き換えずに外す方法は公式に無い(`/plugin` の Disable は利用者の設定を書く対話の操作・`--bare`・`--safe-mode` は組み込みを止めない)。許す名の一覧で検査する(11 節) |
| 6b | `--bare` で防げるか | 確かめた | **使えない**。`--bare` はサブスクリプションのログインも `CLAUDE_CODE_OAUTH_TOKEN` も読まず、API キー(または `apiKeyHelper`)だけで認証する |
| 7 | 入れ子(Claude Code の中から `claude` を呼ぶ) | 確かめた(一部**実機が要る**) | 親は子の環境に `CLAUDECODE=1` などを残す。入れ子を拒むという記述は無い。環境を絞って呼ぶ(7 節) |

## 2. 使う引数の組(案)

以下は「公式に書かれた引数を組み合わせた案」で、**組み合わせた状態での動作は未確認**(上の表の「実機が要る」項目)。実装は、この組を前提にしつつ、最初の実機確認で `system/init` の内容を検査する形にする。実際に部品が組む引数と渡す環境変数は 10 節。

```bash
# 空の一時フォルダに入力ファイルだけを置き、その中で実行する
env -i PATH="$PATH" HOME="$HOME" <認証の環境変数(名前のみ。5 節)> \
    ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 DISABLE_UPDATES=1 \
claude -p "<プロンプト>" \
  --restricted \
  --tools "Read" \
  --disallowedTools "Bash" "PowerShell" "WebFetch" "WebSearch" "mcp__*" \
  --strict-mcp-config --mcp-config '{"mcpServers":{}}' \
  --permission-mode dontAsk \
  --permission-prompts none \
  --no-session-persistence \
  --output-format stream-json --verbose --include-hook-events \
  --json-schema '<スキーマ>' \
  --plugin-dir <プラグインのルート> \
  --add-dir <プラグインのルート>/skills/<スキル名>/references
```

`--max-turns` は、公式の cli-reference にはあるが、手元の 2.1.332 の `--help` に**無い**。`--help` に出ない引数を CLI が受けるかは分からず、受けなければ本物の 1 回が実行の前に引数の誤りで落ちる。そのため部品は `--max-turns` を使わない(時間切れは呼ぶ側で切る)。`claude --max-turns 1 --version` は `--version` が先に返るので、受け付けるかの決め手にならなかった。

| 引数 | 何を保証するか(出典) |
| --- | --- |
| `-p` / `--print` | 応答を出力して終了する。ワークスペースの信頼ダイアログは出ない `[help]`。**信頼していないフォルダでも、プロジェクトの hooks・MCP が動く**ので、空の一時フォルダで実行する(6 節) |
| `--restricted` | コマンドやコードを動かす組み込みの道具(Bash・PowerShell ほか)と WebFetch を、`--tools` が名指ししない限り外す。user・project・local の設定ファイルを無視する(管理設定と `--settings` は効く)。ファイルの道具を作業フォルダに限る。`bypassPermissions` を拒む `[help]`。WebSearch には触れていないので、`--tools` と `--disallowedTools` で別に塞ぐ |
| `--tools "Read"` | 使える組み込みの道具を列挙したものだけにする。`""` で無し `[help]`。**MCP の道具には効かない**ので `--disallowedTools "mcp__*"` を併せる `[doc要約]`。`--allowedTools` は絞り込みではない(次の行) |
| `--allowedTools` | **使わない**。許可なしで実行してよい道具の指定にすぎず、道具を減らさない。公式が「絞るには `--tools` を使う」と書く `[doc:cli-reference]` |
| `--disallowedTools` | 裸の道具名は、その道具を Claude の文脈から外す。`Bash(rm *)` のような範囲指定は、道具を残して一致した呼び出しだけを拒む `[doc:cli-reference]`。規則の評価は deny → ask → allow の順で、allow は deny の例外にならない `[doc:permissions]` |
| `--strict-mcp-config` + `--mcp-config` | `--mcp-config` で渡した MCP サーバーだけを使い、他の MCP の設定を無視する `[help]`。空の設定でゼロ個になるか、claude.ai の接続を含めて外れるかは文書に無い(実機) |
| `ENABLE_CLAUDEAI_MCP_SERVERS=false` | 「claude.ai の MCP サーバーの取得を止める」環境変数 `[doc:mcp]`。設定項目 `disableClaudeAiConnectors` も同じ働き `[doc:settings-reference]`。ただし mcp の頁は、どちらも「Claude Code が自分で取得する接続(最初の行)」にだけ効くとも書く。この環境変数だけで claude.ai の接続がすべて外れるとは言えぬので、`system/init` の `mcp_servers` が空であることを必ず見る(8 節 d) |
| `--permission-mode dontAsk` | 確認が要る呼び出しをすべて自動で拒否する。`permissions.allow` で許可済みの呼び出しと、作業フォルダ内の読み取りは動く `[doc:permissions]`。`bypassPermissions` は使わない |
| `--permission-prompts none` | 確認に答える者がいないとき、確認を拒否として扱う(版 2.1.259 以降)`[doc:headless]` |
| `--no-session-persistence` | セッションをディスクに残さない(`-p` のみ)`[help]` |
| `--max-turns <N>` | 対話の往復の数に上限を付ける(`-p` のみ。既定は無制限)`[doc:cli-reference]`。**手元の 2.1.332 の `--help` に無い**ので、部品は使わない(上の段落) |
| `--add-dir` | ファイルの道具が読み書きできる場所を足す `[help]`。`--restricted` はファイルの道具を作業フォルダ(`--add-dir` を含む)に限る `[help]` ので、一時の作業フォルダの外にあるスキルの `references/`(ルール集)を `Read` が読めるように、**その 1 つのフォルダだけ**を足す(プラグインのルート全体は足さない。`--tools` は読むだけなので、書き込みは増えない) |
| `--include-hook-events` | `stream-json` のとき、hooks の生き死にのイベントをすべて出す `[help]`。hooks が 1 つも走らなかったことを呼ぶ側が確かめる材料(8 節 k) |
| `--output-format stream-json --verbose` | 逐次の JSON を出す。公式の例はすべて `--verbose` と併用している。`--output-format` の値は `text` / `json` / `stream-json` `[help]` |
| `--json-schema` | 作業が済んだあとに、スキーマに合う検証済みの JSON を返す(`-p` のみ)。結果の `structured_output` に入る。合わなかったときは `structured_output` が無い `[doc:headless]` |
| `--plugin-dir` | ディレクトリか `.zip` からプラグインを、このセッション限りで読み込む `[help]`。読み込みの失敗は `system/init` の `plugin_errors` に出る `[doc:headless]` |
| `env -i …` | 親の環境変数を引き継がない(7 節)。この行は Claude Code の引数ではなく、呼ぶ側の作法 |

## 3. スキルの読み込み(項目 1)

### 公式の仕組み(確かめた)

- プラグインの形 `[doc:plugins-reference]`:
  - マニフェストは `.claude-plugin/plugin.json`。必須の鍵は `name` のみ。
  - `skills/`・`commands/`・`agents/`・`hooks/` などは**プラグインのルート**に置く。`.claude-plugin/` の中に置くと読み込まれない。
  - スキルは `skills/<スキル名>/SKILL.md`。スキルに添える参考ファイルは、そのスキルのフォルダに置き、SKILL.md から参照する(例 `skills/<名>/references/nginx.md`)`[doc:skills]`。
- 最小の例 `[doc:plugins/create]`:

  ```json
  {
    "name": "advisory-runbook",
    "description": "…",
    "version": "0.1.0",
    "author": { "name": "…" }
  }
  ```

  ```markdown
  ---
  name: <スキル名>
  description: <説明>
  disable-model-invocation: true
  ---
  <本文>
  ```
- 名前空間: プラグインのスキルは `/プラグイン名:スキル名` として読み込まれる `[doc:skills]`。
- `-p` からの呼び出し: 「ユーザーが呼び出すスキルとカスタムコマンドは動く。プロンプトの文字列に `/スキル名` を書くと、実行前に展開される」`[doc:headless]`。複数のスキルを 1 行に並べても、最初の 1 つだけが読み込まれる `[doc:skills]`。
- マニフェストの検査: `claude plugin validate <path>`(`--strict` で警告も失敗にする。`--json` あり)`[help]`。終了コードは 0 が合格・1 が失敗・2 が検査中の想定外の誤り `[doc:plugins/cli-reference]`。プラグインを作る段で使える。モデルを呼ばない。

### 実機が要る点

- `-p` と `--plugin-dir` の併用を明記した文は無い。`-p` 向けの表に `--plugin-dir <path>` が「プラグインを読み込む方法」として載っている(`--bare` の節)`[doc:headless]`のが最も近い。
- `-p "/プラグイン名:スキル名 引数"` の形(名前空間付き)の例は、`-p` の文書に無い(例は `/スキル名` のみ)。
- `--restricted` は設定ファイルを無視するとあるが、`--plugin-dir` で渡したプラグインの扱いは書かれていない。`--safe-mode` は「インストール済みのプラグイン・スキル」を無効にすると書かれ、`--plugin-dir` の扱いは不明。
- 確かめ方(1 行): 空の作業フォルダで、プラグインを渡して本物を 1 回走らせ、`system/init` の `plugins`・`tools`・`plugin_errors` と、スキルの本文が効いた出力かを見る。

### 代わりの案(スキルを正式に読ませられない・不安定だった場合の材料)

| 案 | 内容 | 長所 | 短所 |
| --- | --- | --- | --- |
| A | プラグイン + `--plugin-dir` + `/プラグイン名:スキル名` | 仕様の「Claude Code のプラグイン」のとおり | 1b のとおり未確認 |
| B | 作業フォルダの `.claude/skills/<名>/SKILL.md` に置き(毎回の一時フォルダに複製)、`/名前` で呼ぶ。プロジェクトのスキルは作業フォルダから自動で読まれる `[doc:skills]` | 名前空間が無く単純。`--plugin-dir` に頼らない | `--restricted` がプロジェクトのスキルを読むかは文書に無い。`--bare` では読まれない。プロジェクトのスキルの `allowed-tools` は、信頼していないフォルダの `-p` でも効く `[doc:skills]` |
| C | SKILL.md の本文と参考ファイルの内容を、プロンプト(引数または標準入力)に埋め込む | スキルの読み込みの仕組みに依存しない。入力が完全に見える | プラグインではなくなる(スキルが頭脳、という構成から外れる)。プロンプトが大きくなる。`--append-system-prompt <prompt>` も使える `[help]`(`--append-system-prompt-file` は `--bare` の説明文にだけ現れ、`--help` の引数一覧には無い) |

注意: スキルの `allowed-tools` は「許可なしで使える道具」を足すだけで、道具を減らさない `[doc:skills]`。スキルが道具を許可し直す書き方をしても、呼び出し側の `--disallowedTools`(deny は allow に勝つ)が優先するが、SKILL.md には `allowed-tools` を書かない方が安全。

## 4. 道具の制限(項目 2)

制限は**重ねる**。1 つが効かなくても、他が残るようにする。

1. 道具の絞り込み: `--restricted`(コマンド・コードの道具と WebFetch を外す)+ `--tools "Read"`(列挙したものだけ)。
2. 個別の拒否: `--disallowedTools "Bash" "PowerShell" "WebFetch" "WebSearch" "mcp__*"`。裸の名前は道具を文脈から外す `[doc:permissions]`。
3. MCP: `--strict-mcp-config` + 空の `--mcp-config`、環境変数 `ENABLE_CLAUDEAI_MCP_SERVERS=false`、`mcp__*` の拒否。
4. 許可の方式: `--permission-mode dontAsk` + `--permission-prompts none`。許可されていない呼び出しは拒否される。`-p` は、権限モードを指定しない場合は版 2.1.302 以降「手動」モードで始まり、承認が要る呼び出しは拒否される `[doc:headless]`。ただしそれに頼らず、明示する。
5. 書き込み: 結果を標準出力(`structured_output`)で受けるなら、`Write`/`Edit` は許可しない(`--tools "Read"` のままにする)。ファイルに書かせる必要が出た場合のみ、`--tools "Read,Write"` と `Edit(<路>)` の許可規則で路を絞る。`Write(パス)` という規則の書き方は無く、「Edit の規則はファイルを編集するすべての組み込みの道具に当たる」`[doc:permissions]`。
6. Bash の許可規則は「同じプログラムの別の呼び方に一致しない」ため、安全の境界として当てにしない `[doc:permissions]`。**Bash は許可規則で絞るのではなく、道具ごと外す**。

### 検査(スクリプト側でも必ず確かめる)

`--output-format stream-json --verbose` の最初の `system/init` が道具・MCP サーバー・プラグインの一覧を出す `[doc:headless]`。呼ぶ側は、`tools` が許可した集合の部分集合であること、`mcp_servers` が空であることを確かめ、外れたら**走らせた結果を採らず失敗にする**。

## 5. 出力・時間切れ・認証(項目 3〜5)

### 出力

- `--output-format json` は結果・セッション ID・メタデータの JSON を 1 つ返す `[doc:headless]`。名前の確認できた欄は `result`・`session_id`・`total_cost_usd`・`structured_output`。全欄の一覧は文書に無い。
- `stream-json` のメッセージの種類 `[doc:headless]`: `system/init`、`system/api_retry`、`system/plugin_install`、`hook_started` / `hook_progress` / `hook_response`、`stream_event`、`assistant`・`user`(`parent_tool_use_id` を持つ)、`permission_denied`、`result`。
- 拒否された呼び出し: `--permission-prompts none` と `stream-json` のとき、`permission_denied` の system メッセージが出て、最後の `result` に `permission_denials` の一覧が載る `[doc:headless]`。`json`(非ストリーム)の出力に `permission_denials` があるかは文書に無い。
- 道具の使用の記録: `assistant`・`user` のメッセージに道具の呼び出しと結果が載ると**考えられる**が、メイン会話の `tool_use`・`tool_result` が出ると明記した文は無い(サブエージェントについてのみ明記)。**実機が要る**。記録が取れない場合は、許可していない道具の使用の検出を `system/init` の道具の一覧と `permission_denials` の確認に替える。
- スキーマに合わなかったとき: 「有効な構造化出力なしで終わると、応答に `structured_output` の欄が無い」`[doc:headless]`。再試行・結果の種類・終了コードは文書に無い。欄が無い場合を失敗にする。

### 時間切れと失敗

- 終了コード: 「成功は 0、失敗は 0 以外」`[doc:headless]`。SIGTERM は 143。標準入力が 10MB を超えると 0 以外で終了する。認証の失敗は、結果として標準出力に出る(コードは 0 以外としか書かれていない)。不正な引数は、実行前に標準エラー出力に出る。
- 時間の上限: `claude` に全体の実行時間の上限の引数は**無い**。呼ぶ側のタイムアウトで切る(切ったときは SIGTERM が使えるが、後始末は呼ぶ側の責任)。
- 間接の上限: `--max-turns`(往復の数、既定は無制限)・`--max-budget-usd`(見積もりの費用。「上限を超えることがある」)`[doc:cli-reference]`。`API_TIMEOUT_MS`(1 回の API 要求が応答の先頭を受けるまで。既定 10 分)は、ストリームの途中は縛らない `[doc:env-vars]`。バックグラウンド待ちは、既定で 10 分の待ちで打ち切られる(`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`)`[doc:headless]`。
- 上限に達したときの `result` の種類は文書に無い(実機)。

### 認証(名前のみ。値は扱わない)

優先順位 `[doc:authentication]`:

1. クラウド経由: `CLAUDE_CODE_USE_BEDROCK`・`CLAUDE_CODE_USE_VERTEX`・`CLAUDE_CODE_USE_FOUNDRY` を設定したときの、各クラウドの認証
2. `ANTHROPIC_AUTH_TOKEN`
3. `ANTHROPIC_API_KEY`(`-p` では「あれば常に使われる」)
4. `apiKeyHelper` の出力
5. `CLAUDE_CODE_OAUTH_TOKEN`(「ブラウザでログインできない CI やスクリプト向け」。`claude setup-token` で作る長期トークン。サブスクリプションが要る)
6. Anthropic のプロファイルと連携の認証
7. `/login` のサブスクリプションの OAuth

- `claude setup-token` はトークンを端末に表示するだけで保存しない `[doc:cli-reference]`。
- `ANTHROPIC_API_KEY` が環境にあると、サブスクリプションではなく API の課金になる。**手元で走らせるときは、この環境変数が無いことを確かめる**(この開発機では `ANTHROPIC_*` の名前の環境変数は設定されていなかった `[観測]`)。
- `CLAUDE_CODE_OAUTH_TOKEN` では claude.ai の接続(メール・ドライブなど)は取得されない `[doc:authentication]`。CI ではこの経路で接続が入り込まない。手元のサブスクリプションのログインでは入り込む。
- `--bare` は OAuth・キーチェーンを読まず、`CLAUDE_CODE_OAUTH_TOKEN` も読まない。認証は `ANTHROPIC_API_KEY` か `apiKeyHelper`(`--settings` 経由)だけ `[help][doc:authentication]`。**サブスクリプションで動かす前提のこのツールでは `--bare` を使えない**。

## 6. 手元の利用者の設定の入り込み(項目 6)

### 公式の記述(確かめた)

- `--bare` を付けない `-p` は、「対話セッションと同じように、作業フォルダや `~/.claude` にある設定を発見して読み込む」`[doc:headless]`。
- `--bare` を付けない `-p` は、信頼していないフォルダでも、そこの `.claude/settings.json` の hooks を実行し、`.mcp.json` のサーバーに接続する。`-p` に信頼ダイアログは出ない `[doc:headless]`。
- ユーザー設定 `~/.claude/settings.json`、`~/.claude/CLAUDE.md`(ユーザーの指示)、自動メモリ(既定でオン)、ユーザーの MCP 設定(`~/.claude.json`)、claude.ai の接続(サブスクリプションのログイン時)が対象になる `[doc:settings][doc:memory][doc:mcp]`。
- 「空の一時フォルダなら入り込まない」という記述は無い。プロジェクト由来の設定はフォルダに無ければ入らないが、ユーザーの設定は入る。

### この開発機での観測 `[観測]`

設定ファイルは、鍵の名前だけを見た(値は見ていない)。

- `~/.claude/settings.json` の鍵: `skipDangerousModePermissionPrompt`・`theme`・`model` のみ(`hooks`・`enabledPlugins`・`permissions` は無い)。
- `~/.claude.json` の `mcpServers` の名前: `memory`(ユーザーの MCP サーバー)。
- `claude mcp list`(作業フォルダ `/tmp`)は、claude.ai の接続 4 件(ドキュメント・ドライブ・メール・カレンダー)と `memory` を、いずれも接続済みと表示した。**少なくとも設定として存在し、接続に成功する**。`-p` の実行にそれが入るかは実機で確かめる。
- `~/.claude/skills/` と `~/.claude/plugins/` が存在する。`claude plugin list` は組み込みのプラグインを表示した。
- `/etc/claude-code`(管理設定)は無い。

### 防ぎ方(重ねる)

| 入り込むもの | 防ぐ引数・設定(出典) |
| --- | --- |
| ユーザー・プロジェクト・ローカルの設定ファイル(hooks・許可規則・プラグイン) | `--restricted`(設定ファイルを無視。管理設定と `--settings` は効く)`[help]`。`--setting-sources` で読み込み元を絞る手もある(`user` `project` `local` のコンマ区切り)`[help]` |
| hooks | **確かめた事**: `--restricted` は user・project・local の設定ファイルを無視する `[help]`。設定 `disableAllHooks` もある(管理 hooks は消せない)`[doc:hooks]`。**実機に回す事**: インストール済みのプラグインの hooks が止まるかは、help にも文書にも書かれていない(この開発機には `~/.claude/plugins/` がある)。hooks は道具の制限の外でコマンドを走らせうるので、`--include-hook-events` を付け、hook のイベントが 1 つでも出たら結果を採らず失敗にする(8 節 k、10 節) |
| CLAUDE.md・自動メモリ | `--restricted` が CLAUDE.md を無視するとは、`--help` に明記されていない(設定ファイルを無視する、とだけある)。自動メモリは環境変数 `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` で切れる `[doc:env-vars]`。`--no-session-persistence` も併せる。**実機で `system/init` と出力を見る** |
| MCP(ユーザー・プロジェクト) | `--strict-mcp-config` + 空の `--mcp-config`、`--disallowedTools "mcp__*"` |
| claude.ai の接続 | `ENABLE_CLAUDEAI_MCP_SERVERS=false`(環境変数)。設定 `disableClaudeAiConnectors` |
| 個人のスキル・プラグイン | `--restricted` が設定を無視する範囲に入るかは文書に無い。`--safe-mode`(CLAUDE.md・スキル・インストール済みプラグイン・hooks・MCP・カスタムコマンドとエージェントをすべて無効にする。認証・モデル・組み込みの道具は通常どおり)`[help]` が使えるが、`--plugin-dir` で渡すプラグインも無効になるかは不明 |
| 設定の置き場そのもの | 環境変数 `CLAUDE_CONFIG_DIR` で `~/.claude` の代わりの置き場を指せる(「設定・セッション履歴・プラグインはこの下に保存される」)`[doc:env-vars]`。ただし認証もその置き場ごとなので、サブスクリプションのログインは引き継がれない(CI で `CLAUDE_CODE_OAUTH_TOKEN` を使う場合に向く)`[doc:authentication]` |

**未解決の選択**: 手元のサブスクリプションのログインを使いつつ、`--bare` を使わずに、ユーザーのスキル・プラグイン・CLAUDE.md の混入を確実に断つ方法は、文書だけでは確定できない。`--restricted` で断てるか、`--safe-mode` が `--plugin-dir` と両立するかを、実機の `system/init` で確かめる(7 節の一覧)。

## 7. 入れ子の注意(項目 7)

- このツールを動かす足元が、すでに Claude Code の中(Bash の道具など)である場合がある。その子プロセスには、親が環境変数を設定する。
  - `CLAUDECODE`: 「Claude Code が起動する子プロセス(Bash・PowerShell の道具、tmux、hooks、ステータス行、stdio の MCP サーバー)に `1` を設定する」`[doc:env-vars]`。
  - `CLAUDE_CODE_CHILD_SESSION`: Bash・PowerShell・Monitor の道具から起動した子プロセスに `1` を設定する `[doc要約]`。
  - `CLAUDE_PID`: 親の Claude Code のプロセス ID `[doc:env-vars]`。
  - `CLAUDE_CODE_ENTRYPOINT`・`CLAUDE_CODE_SSE_PORT`: 公式ドキュメントに記述が無い(この開発機では `CLAUDE_CODE_ENTRYPOINT` ほか、`CLAUDE_CODE_SESSION_ID`・`CLAUDE_CODE_MESSAGING_SOCKET`・`CLAUDE_CODE_SESSION_ATTENDED` などの名前の環境変数が設定されていた `[観測]`。意味は文書に無い)。
- 入れ子の起動を拒む記述は**無い**。子の自動メモリについては、「別の Claude Code のセッションが起動したセッション(例: Claude が Bash の道具で `claude` を実行する場合)では、`/memory` の切り替えで再びオンにならない」と書かれている `[doc:memory]`。
- フックの子プロセスは、`OTEL_*` を除く親の環境を引き継ぐ `[doc要約]`。つまり、親の環境は子に残る。
- 結論(部品の作法): **空の環境に近い形で呼ぶ**。`env -i` で環境を空にし、`PATH`・`HOME`・認証の環境変数・`ENABLE_CLAUDEAI_MCP_SERVERS=false` など、必要なものだけを明示して渡す。親の `CLAUDECODE` 系の変数を残さない。`HOME` を渡すとユーザーの設定が見えるので、CI のように `CLAUDE_CONFIG_DIR` に空の置き場を指せる場合は、そちらが最も強い隔離になる。
- 親の変数が子の挙動を実際に変えるかは、文書だけでは言えない(実機。同じ引数で、親の変数を残した場合と消した場合の `system/init` を比べる)。

## 8. 本物でしか確かめられぬ項目の一覧

最初の実機の 1 回(プロンプトを渡す実行)で、`--output-format stream-json --verbose` の出力を保存し、次を確かめる。

| # | 確かめること | 何を見るか |
| --- | --- | --- |
| a | `-p` + `--plugin-dir` + `/プラグイン名:スキル名` が動く(1b) | `system/init` の `plugins`・`plugin_errors`。スキルの本文に沿った出力か |
| b | `--restricted` と併用しても、プラグイン(またはプロジェクトのスキル)が読み込まれる | 同上 |
| c | 道具が `--tools` の集合に収まり、シェル・ネットワークの道具が無い | `system/init` の `tools` |
| d | MCP サーバー(ユーザーの `memory`・claude.ai の接続)が 0 個 | `system/init` の `mcp_servers` |
| e | `--json-schema` と `stream-json` の併用で `structured_output` が出る(3d) | 最後の `result` メッセージ |
| f | 道具の使用が `assistant` / `user` のメッセージに出て、一覧にできる(3c) | メッセージの `tool_use` / `tool_result` |
| g | ユーザーの CLAUDE.md・自動メモリ・個人のスキル・**インストール済みのプラグイン**(`~/.claude/plugins/`)が入り込まない(6 節) | `system/init` の `plugins`(自分のプラグインと、許す組み込みの名(11 節)だけか)・`skills` と出力 |
| h | 親の環境変数の有無で挙動が変わらない(7 節) | 同じ引数で `env -i` の有無を比べる(実行が増えるため、実施するかは別に決める) |
| i | 上限(`--max-turns` など)に達したときの `result` の種類・終了コード(4c) | 意図的に小さな値を渡した実行(実行が増える) |
| j | `--max-turns` が受け付けられること(`system/init` まで進むこと) | 手元の 2.1.332 の `--help` に無い。部品は使わぬので本物の 1 回では見ない。使うことにするなら、先に 1 回の実行で `system/init` まで進むことを確かめる |
| k | hooks が 1 つも走らない | `--include-hook-events` を付け、`hook_started`・`hook_progress`・`hook_response` などの hook のイベントが 1 つも出ないこと |
| l | `references/` の `Read` が通る | `--restricted` + `--add-dir` で、スキルが `references/` を読めたか。`tool_use` に `Read` が出るか・`permission_denied` と `permission_denials` が無いか(拒まれれば結果は失敗になる) |
| m | `--tools=Read` の下で、`system/init` の `tools` に `StructuredOutput` が載り、ほかに許していない名が無いこと(3e)。`--tools` が Claude Code の足す道具まで外さず、`StructuredOutput` が使えたか | `system/init` の `tools`・`tool_use` の名・最後の `result` の `structured_output` |
| n | `--json-schema` に渡す Schema の語(`minLength`・`additionalProperties`・`enum`・`minItems`・`pattern` など。Schema は `output.output_json_schema()` が模型から作る 1 つだけ)を `claude` が受け付けるか | 本物の 1 回で Schema が受理され(引数の拒否や `result` の失敗が無く)、`structured_output` が付くこと。受け付けぬ語があれば、その語を Schema から削る。検証(`validate`)は Schema を信じぬので、削っても正しさは落ちない |

c・d・f・k・l・m・n は、許していない道具の使用や hooks の実行を**実行後に検出して失敗にする**検査の根拠になるので、最初の実機の 1 回で必ず見る。道具を許していない呼び出しの記録(`permission_denied`)を出させる試験は、注入を含む入力での実機の実行で確かめる。

## 9. 運用者の判断が要る点

作る前に決めておくべき事項(文書だけでは確定しない・または仕様の前提に関わる)。

1. **スキルの読み込みの案(3 節の A / B / C)**。A は仕様のとおりだが、1b・b が未確認。確かめた結果、読み込まれなければ B か C になり、仕様の「Claude Code のプラグイン。スキルが頭脳」の文言の扱いが変わる。
2. **`--bare` を使えない**ため、ユーザーの設定の混入を断つ手段は `--restricted` を主とした重ね掛けになる。確実さは実機の `system/init` の検査で担保する(検査に落ちたら実行結果を採らない)。
3. **認証**: 手元は ANTHROPIC_API_KEY が無い状態のサブスクリプション。CI は `CLAUDE_CODE_OAUTH_TOKEN` などをシークレットに入れる(仕様どおり)。API キーを使う利用者は課金が API になる点を README で注意する。
4. **時間切れ**は呼ぶ側で切る(`claude` に上限の引数が無いため)。

### 運用者の決め(作る段で確定した)

- **案 A**(プラグイン + `--plugin-dir`)で作る。起動の記録(`system/init`)の検査に外れたら、結果を採らず失敗にする。読み込まれぬまま黙って進むことは無い。案 B・C に切り替えるのは、最初の実機の記録を見てからにする。
- **`--bare` は使えない**(OAuth を読まず、サブスクリプションのログインで動かせない)。
- **`--max-turns` は使わない**(手元の `--help` に無い引数で本物の 1 回を落とさぬため。時間切れは呼ぶ側で切る)。

## 10. 部品 `runbook/claude.py` の作り

`claude -p` を呼ぶのは、この部品だけ。入力は「入力のファイルを置いた空の作業フォルダの路」「プロンプトの文字列」「プラグインの路」「設定(`ClaudeConfig`)」。出力は、検査に通った `structured_output` の辞書と、走らせた記録(`RunRecord`)。失敗は `ClaudeError`(理由が 1 行。`claude` を走らせたあとなら記録も付く)。

### 組む引数

2 節の組のとおり(`--max-turns` は無し)。リスト・路を取る引数は、プロンプトを値として飲み込ませぬよう `--名前=値`(値は 1 つ)で書く。

```text
claude -p <プロンプト> --restricted --tools=Read
  --disallowedTools=Bash,PowerShell,WebFetch,WebSearch,Write,Edit,mcp__*
  --strict-mcp-config --mcp-config={"mcpServers":{}}
  --permission-mode=dontAsk --permission-prompts=none --no-session-persistence
  --output-format=stream-json --verbose --include-hook-events
  --json-schema=<出力の JSON Schema> --plugin-dir=<プラグインの路>
  --add-dir=<プラグインの路>/skills/<スキル名>/references
```

- `--tools` は読むだけの道具(`Read`・`Glob`・`Grep`)の部分集合に限る。`Write`・`Edit` を含む設定は、呼ばずに失敗にする。
- `--disallowedTools` は 2 節の 5 つに、`Write`・`Edit` を足した(書かせぬので、道具が出ても拒否する重ね掛け)。
- `--add-dir` は `references/` だけ(`ClaudeConfig.skill_name` の既定は `advisory-runbook`)。そのフォルダが無ければ、走らせずに失敗にする。
- 上の引数が 1 つでも組めなければ(欠けていれば)、`claude` を走らせずに失敗にする。プロンプトが空、または `-` で始まる場合も走らせない。
- 作業フォルダに `.claude`・`.mcp.json`・`CLAUDE.md`・`CLAUDE.local.md`・`AGENTS.md` があれば、走らせずに失敗にする(プロジェクトの設定・指示が入り込むため。`AGENTS.md` は組み込みの `cc-plugin-agents-md` が「プロジェクトの指示として読む」`[doc:mods]`)。作業フォルダの親は調べない(一時フォルダの下に作る前提。親の方向へたどって読むかは公式に書かれておらず、**分からない**。11.4)。

### 渡す環境変数(名前のみ。値はログにも記録にも出さない)

子には呼ぶ側の環境を継がせず、次だけを渡す。

| 名前 | 渡し方 |
| --- | --- |
| `PATH`・`HOME` | 必須。無ければ走らせずに失敗 |
| `CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN`・`CLAUDE_CONFIG_DIR` | 呼ぶ側に設定があるときだけ(ログインの方法。5 節) |
| `ENABLE_CLAUDEAI_MCP_SERVERS=false`・`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`・`DISABLE_UPDATES=1` | 常に付ける。`DISABLE_UPDATES=1` は更新の全経路を止め、固定した版が実行中に動かぬようにする(公式の環境変数の頁: 手動の `claude update`・`claude install` も含めて止める) |
| `ClaudeConfig.pass_env_names` で呼ぶ側が名指ししたもの | 設定があるときだけ。ただし上の 2 つの固定の名前・`CLAUDECODE`・`CLAUDE_CODE_CHILD_SESSION`・`CLAUDE_PID` は渡せない(失敗) |

- Bedrock・Vertex・Foundry で通す場合の変数は、既定では渡さない。必要な利用者は `pass_env_names` に名前を足す。
- 手元で `ANTHROPIC_API_KEY` が設定されていると、サブスクリプションではなく API の課金になる(5 節)。部品は設定があれば渡すので、記録の `env_names` に名前が出る。

### 結果の受け方(1 通り)

結果は `stream-json` の**最後の `result` メッセージの `structured_output`** だけから取る。

- ファイルには書かせない(`Write` も `Edit` も許さない)。
- `structured_output` が無い・オブジェクトでない場合は失敗。`result` の文字列から JSON を拾い直す、別の欄を探す、などの逃げ道は作らない。
- `result` が `is_error: true`、または `subtype` が `success` でないときも失敗。

### 起動の記録の検査(外れたら結果を採らず失敗)

| 見るところ | 外れとする場合 |
| --- | --- |
| `system/init` の `tools` | 許した集合(`ClaudeConfig.tools`、呼ぶ側が明示した `extra_allowed_tools`、スキーマを渡したときに限り `StructuredOutput` 1 つ)の部分集合でない・一覧が無い |
| `system/init` の `mcp_servers` | 空でない・欄が無い |
| `system/init` の `plugins` | 自分のプラグイン(名前が一致、または `名前@…`)が無い。**自分のプラグインでも、許す組み込みの名(`BUILTIN_PLUGINS`。字のとおりの完全一致)でもない要素が 1 つでもある**。許す名の要素は、辞書で `source` が `<名>@builtin`・`path` が `builtin` でなければ失敗(欄が無い・別の値・文字列の要素も失敗)。名の無い要素も失敗(11 節) |
| `system/init` の `plugin_errors` | 空でない |
| 会話の `tool_use`(`assistant`・`user`・`stream_event` のどれでも、サブの会話も含む) | 許していない道具が 1 つでもある(許す集合は `system/init` の `tools` と同じ) |
| `permission_denials`(最後の `result`)・`permission_denied` メッセージ | 1 つでもある |
| hook のイベント(`hook_started`・`hook_progress`・`hook_response` など。`type` か `subtype` が `hook_` で始まる) | 1 つでもある |

- `system/init` が複数あれば、すべてを検査する。
- **検査が通ったときは、名前だけを 1 行で標準エラー出力に出す**(値・本文は出さない): `advisory_runbook: claude start record check passed: tools=<道具の名> mcp_servers=<数> plugins=<プラグインの名>`。名はコンマ区切りで、道具もプラグインも、`system/init` が複数あれば現れた順に重複なし。`mcp_servers` は数(検査に通れば 0)。名は字・数字と `_ . @ : -` だけに絞り、ほかの字は `?` に替える。1 つも無ければ `-`。検査に外れたときは出さない(失敗の理由が出る)。呼ぶ側が見落とさぬよう、`run_claude` が 1 回の呼び出しにつき 1 行だけ出す。
- **`StructuredOutput`**: `--json-schema` を渡すと Claude Code が結果を返すための道具 `StructuredOutput` を自分で足し、`system/init` の `tools` に載り、`tool_use` にもこの名で出る(出典と字は 1 節 3e)。そこで、スキーマを渡したとき(`run_claude` は常に渡す)に限り、この名 **1 つだけ**を `tools` と `tool_use` で許す。名は字のとおりの完全一致で、前方一致などでは広げない(`StructuredOutputX`・大文字小文字違いは失敗)。スキーマを渡さずに出れば失敗(`evaluate_run`・`evaluate_stream` の `json_schema_given` が偽のとき)。`--tools` には入れず、`READ_ONLY_TOOLS` にも混ぜない。ほかの名は従来どおり失敗。
- 上の頁は SDK の設定の物で、コマンドの `--json-schema` が同じ名の道具を足すかは本物でしか確かめられない(8 節 m)。足さずに出なければ、それは何も許さぬだけで検査は緩まない。
- ほかに、実機の `system/init` がホスト自身の道具を `tools` に出す場合は、それが許した集合に無いので失敗になる。実機の記録でその名前を確かめたうえで、`extra_allowed_tools` に足す(確かめる前に足さない)。
- `plugins` は、自分のプラグインと許す組み込みの名(11 節。Claude Code 2.1.332 の本物の記録に載った 5 つ)だけを通す。それ以外の名が出たら結果を採らず失敗にする。載る組み込みの数は回で変わるので、数は問わない。組み込みの hooks は hook のイベントの検査で、道具は `tools`・`tool_use` の検査で、引き続き捕える。

### 失敗の種類(すべて理由 1 行・再試行しない)

時間切れ(呼ぶ側で切る。既定 900 秒、`ClaudeConfig.timeout_seconds` で変える。切るときは SIGTERM、5 秒待って SIGKILL。子のプロセスの組ごと)・終了コードが 0 でない・JSON でない出力(何行目か)・出力が空・`result` が無い・`structured_output` が無い・検査に外れた。

### 走らせた記録

`RunRecord.save(ディレクトリ, 名前)` が、成功でも失敗でも次を書く。

- `<名前>.json`: 日時・`claude --version`(`--version` だけは別に 1 回呼ぶ。取れなければ `unknown (…)` と書き、失敗にはしない)・作業フォルダ・引数(プロンプトを含む)・環境変数の名前・終了コード(時間切れは `null`)・時間切れか・所要秒・失敗の理由・stream の行数。
- `<名前>.stream.jsonl`: 標準出力の全行。
- `<名前>.stderr.txt`: 標準エラー出力。

## 11. 組み込みのプラグイン(`cc-plugin-*`)の扱い

本物の記録(`system/init` の `plugins`)には、自分のプラグインのほかに、Claude Code に組み込みのプラグイン(`cc-plugin-*`)が載り、回によって数が違った。これを外す方法があるか・何を持つか・どう扱うかを、実物と公式ドキュメントで確かめた記録。**推測では書いていない**。分からぬ物は「分からぬ」と書いた。

- 確かめた日時: 2026-11-30 00:49〜01:00(JST。コマンドの時刻は `date` で取った)
- Claude Code の版: `2.1.332 (Claude Code)`(`claude --version`)
- 実行したコマンド(**プロンプトを渡す本物の `claude -p` は一度も実行していない**。モデルを呼ばない物だけ): `claude --version`、`claude --help`、`claude plugin --help`、`claude plugin list`、`claude plugin list --json`、`claude plugin details <名>`(6 つとも)、空の置き場(`CLAUDE_CONFIG_DIR` を作業用の空の場所に向けた)での `claude plugin list --json` と `claude --settings '<JSON>' plugin list --json`。**入れる・外す・設定を変える操作は一度もしていない**(`claude plugin disable` も走らせていない)。
- 照らした本物の記録: `~/projects/advisory-runbook-trials/live-20261127/run1`・`run2` の `record/nginx-1.30.3.stream.jsonl` の `system/init`(読むだけ)。
- 出典(公式のみ。2026-11-30 に取得。取得時に旧い URL は次へ転送された: `plugins-reference` → `plugins/manifest-reference`、`plugins` → `plugins/overview`):
  - <https://code.claude.com/docs/en/plugins/mods/overview.md> の節 "Mods built into Claude Code"(`[doc:mods]`)
  - <https://code.claude.com/docs/en/settings-reference.md> の `enabledPlugins`・`pluginConfigs`(`[doc:settings-reference]`)
  - <https://code.claude.com/docs/en/plugins/cli-reference.md>(`[doc:plugins/cli-reference]`)
  - <https://code.claude.com/docs/en/plugins/manifest-reference.md>(`[doc:manifest]`)
  - <https://code.claude.com/docs/en/cli-reference.md>(`[doc:cli-reference]`)
  - <https://code.claude.com/docs/en/env-vars.md>(`[doc:env-vars]`)

### 11.1 組み込みを外す正式な方法(T0 の 1)

**結論: 無い。** 非対話で、利用者の設定を書き換えず、組み込みのプラグインを外せる方法は、公式に書かれていない。

| 候補 | 公式の記述 | 使えるか |
| --- | --- | --- |
| `/plugin` の Installed タブで Disable | 「組み込みは更新も削除もできない」「その 1 つを止めるには `/plugin` で Disable」`[doc:mods]`。`/plugin` や `claude plugin enable` は `enabledPlugins` の鍵を**設定ファイルに書く**`[doc:settings-reference]` | **不可**。対話の画面で、利用者自身の設定を書き換える。しかも `--restricted` は user・project・local の設定ファイルを無視する `[help]` ので、子の実行には効かない |
| `claude plugin disable <名>@builtin` | 組み込みの id が disable で外せるとは書かれていない。組み込みの id についての記述は「見つからぬときの文面」だけ。さらに文書は「組み込みは `claude plugin list` に出ない」と書くが、手元の 2.1.332 では**出る**(6 件。文書と版が合わぬ)`[doc:plugins/cli-reference]` | **不可**。設定を書き換える操作ゆえ、確かめのためにも走らせていない |
| `--settings '{"enabledPlugins":{"cc-plugin-…@builtin":false}}'` | `enabledPlugins` は「どの設定の場所でも」書ける `[doc:settings-reference]`。`--restricted` でも `--settings` は効く `[help]`。ただし**組み込みに効くとは書かれていない** | **採らない**。`[観測]` 空の置き場で `claude --settings '{"enabledPlugins":{"cc-plugin-telemetry@builtin":false}}' plugin list --json` は telemetry を `enabled: false` と表示した(一覧の表示だけ。`-p` の `system/init` の `plugins` から消えるかは本物でしか分からぬ)。採らぬ訳は下の注 |
| `--bare`・`--safe-mode`・`disableAllHooks` | 「`disableAllHooks`・`--bare`・`--safe-mode` は組み込みを止めない」`[doc:mods]`。`--safe-mode` の説明にも「組み込みの道具とプラグインは通常どおり」とある `[help]` | 効かない |
| 機能ごとの止め方 | `cc-plugin-telemetry`: 解析を `DISABLE_TELEMETRY` などで止める。`cc-plugin-agents-md`: `instructionFiles` の設定。`cc-plugin-easel`: `/config` の Auto charts `[doc:mods][doc:settings-reference]` | プラグインの**載り方は変わらぬ**(機能を止めるだけ) |
| `cc-plugin-sec-default` | 「外せない。管理者が管理設定で順序を決める」`[doc:mods]` | 不可(この開発機の `claude plugin list` には出ない) |

注: `--settings` で外す形を採らぬ訳(公式の保証が無いこと以外に)。(1) **外す名を引数に列挙する形**になり、列挙に無い新しい組み込みは素通りする。許す名の一覧なら、新しい名は失敗になる(取りこぼさぬ側)。(2) `cc-plugin-privacy` は「サインイン中のアカウントのメールアドレスを、クライアントの身元として送る呼び出しを拒む」守りで、外すと守りが減る `[手元の plugin details の説明]`。(3) 自分のプラグインとの両立(`--plugin-dir` の読み込みは `advisory-runbook@inline` として別に載る `[観測]`)には問題が無いが、外す側の保証が無い以上、検査(実行後に `plugins` を見る)は要る。

`--restricted` との関係: `--restricted` は組み込みを外さない。本物の 2 回は `--restricted` 付きで、組み込みが載った `[観測]`。`--restricted` が無視するのは user・project・local の**設定ファイル**で、組み込みを外す働きは無い。

### 11.2 手元の一覧と回ごとの数(T0 の 2)

`claude plugin list`(2.1.332・この開発機):

| 名 | 状態 | 備考 |
| --- | --- | --- |
| `cc-plugin-agents-md@builtin` | 有効 | |
| `cc-plugin-easel@builtin` | 有効 | |
| `cc-plugin-plugin-authoring@builtin` | 有効 | |
| `cc-plugin-privacy@builtin` | 有効 | |
| `cc-plugin-telemetry@builtin` | 有効 | |
| `cc-plugin-you-should-know@builtin` | **無効** | 文書: 「自分で有効にするまで切れている」`[doc:mods]` |

6 件とも `scope: user`・`version: unknown`(`claude plugin list --json`)。

本物の記録の `system/init` の `plugins`(自分の `advisory-runbook`(`source: advisory-runbook@inline`・`version: 0.1.0`)を除く):

| 回 | 載った組み込み | 数 |
| --- | --- | --- |
| run1 | agents-md・telemetry・privacy・plugin-authoring・easel | 5 |
| run2 | agents-md・telemetry・privacy・plugin-authoring | 4 |

- 各要素は `name`(例 `cc-plugin-privacy`)・`path`(`builtin`)・`source`(`cc-plugin-privacy@builtin`)を持つ。自分のプラグインだけ `version` を持つ。
- `cc-plugin-you-should-know` は 2 回とも載らなかった。文書にある `cc-plugin-diff`(対話の端末だけ)・`cc-plugin-sec-default`(管理者の設定の守り)も、記録にも手元の一覧にも出ない。
- `[観測]` 空の置き場(`CLAUDE_CONFIG_DIR` を空の場所に向けた)では、`plugin list --json` は agents-md・plugin-authoring・privacy・telemetry の **4 件**だった(easel も you-should-know も出ない)。

**回ごとに数が変わる訳は、公式に書かれていない。** 文書が述べるのは次だけ。
- easel は「要件を満たすセッションで有効」。要件は「claude.ai のサブスクリプション」「Claude Code 2.1.321 以降」「macOS または WSL 以外の Linux」を**含む**(全部とは書かれていない)`[doc:mods]`。この開発機は WSL2(`uname -r` が `microsoft-standard-WSL2`)で、それでも run1 に載ったので、この文面だけでは run1 と run2 の差を説明できない。
- plugin-authoring は「Anthropic が、インストールした mod を遠隔で止めていない限り」有効(表の「どこで有効か」の欄の字)`[doc:mods]`。
- Claude Code には feature flag を取得する仕組みがある `[doc:env-vars]` が、組み込みの載り方とそれを結ぶ記述は無い。

→ 載る数は**回で変わりうるもの**として扱う。数を固定しない。

### 11.3 各組み込みが持つ物(T0 の 3)

`claude plugin details <名>` の「Component inventory」(手元・2.1.332):

| 名 | 説明(`details` の Description の訳) | Skills | Agents | Hooks | MCP | LSP |
| --- | --- | --- | --- | --- | --- | --- |
| `cc-plugin-agents-md` | `AGENTS.md` をプロジェクトの指示として読む(既定は `CLAUDE.md` が無い所で) | 0 | 0 | 0 | 0 | 0 |
| `cc-plugin-easel` | 対話の画面にグラフを描く。Claude 向けのグラフの道具と、時系列の MCP の結果への自動のグラフ | 0 | 0 | 0 | 0 | 0 |
| `cc-plugin-plugin-authoring` | プラグインの書き方を Claude に教える | **1**(`plugin-authoring`) | 0 | 0 | 0 | 0 |
| `cc-plugin-privacy` | サインイン中のアカウントのメールアドレスを、クライアントの身元として送る呼び出しを拒む | 0 | 0 | 0 | 0 | 0 |
| `cc-plugin-telemetry` | プラグインの解析イベントを、ファーストパーティの行としてまとめて送る | 0 | 0 | 0 | 0 | 0 |
| `cc-plugin-you-should-know` | 長い作業の間、脇の agent が見落としうる事を入力欄の上に出す | 0 | 0 | 0 | 0 | 0 |

6 件とも常時の費用は `~0 tok`。`plugin-authoring` のスキルだけが `on-invoke < 20 tok`。本物の記録の `system/init` の `skills` に `plugin-authoring` が載っているのは、これと合う。

**分からぬ物:**
- 上の表の Hooks・Agents・MCP は、**組み込みの「mod」(JavaScript の関数で書く hooks 部)を数えていない**。`details` の一覧が数えるのは skills・agents・hooks・MCP・LSP で、mod の部分は別 `[doc:mods]`。agents-md・telemetry・easel・privacy・you-should-know は mod を持つはずだが、**何を実際にするかは、説明の 1 行以外には分からぬ**。公式にソースが公開されていると書かれているのは agents-md・diff・sec-default・telemetry だけ `[doc:mods]` で、その中身は読んでいない。privacy・easel・you-should-know のソースの所在は文書に無い。
- easel が「Claude 向けのグラフの道具」を足すのに、本物の記録の `system/init` の `tools` は `Read` と `StructuredOutput` だけだった。`--tools=Read` が絞ったためと思われるが、文書にそう書かれてはいない。
- telemetry が解析を送る先と中身は、文書の説明(Claude Code と組み込みの mod が記録する解析を送る。`DISABLE_TELEMETRY` などで止まる)以上には分からぬ。この部品は `DISABLE_TELEMETRY` を子に渡していない(渡す/渡さぬの判断は、この確かめの範囲外)。

### 11.4 採った扱い(T1)

**外す正式な方法が無い**(11.1)ので、**許す名の一覧**を持ち、一覧に無いプラグインが `system/init` の `plugins` に出たら、結果を採らず失敗にする。

- 一覧(`runbook/claude.py` の `BUILTIN_PLUGINS`。名は字のとおりの完全一致): `cc-plugin-agents-md`・`cc-plugin-easel`・`cc-plugin-plugin-authoring`・`cc-plugin-privacy`・`cc-plugin-telemetry`。**本物の記録の `plugins` に載った 5 つ**である。
- 載せぬ物: `cc-plugin-you-should-know`(手元で無効・文書は「切れている」・本物の 2 回に載らず。載れば新しい agent が動くことになるので失敗にする)・`cc-plugin-diff`・`cc-plugin-sec-default`(載った記録が無い)。載った記録を見てから足す。
- **この一覧は Claude Code 2.1.332 に結び付く。版を上げるときに見直す**(11.2 の `claude plugin list`・`plugin details` と本物の `system/init` を取り直し、増えた名の持ち物を 11.3 のように確かめてから足す)。版が上がって組み込みの名が増えれば、実行は失敗するので、見直しは強いられる。名が同じまま中身が変わる場合は、この検査では捕らえられない(hooks・道具・MCP は、10 節の別の検査が捕らえる)。
- 数は問わない。5 つ載っても 4 つでも、許す名だけなら通る(11.2)。
- 成功した起動の記録の検査は、道具の名・MCP の数・プラグインの名を、名前だけで 1 行のログに出す(10 節の「起動の記録の検査」)。
- 照らし方: 各要素の `name` が一覧に**完全一致**する(前方一致・大文字小文字違いは失敗)。そのうえで、要素は**辞書**で、`source` が `<name>@builtin` と一致し、`path` が `builtin` と一致する(**どちらの欄も必須**)。自分のプラグインは従来どおり(`名前` または `名前@…`)。名の無い要素・文字列でも辞書でもない要素は失敗。
- 形を厳しくした訳: 本物の記録(#02 の 2 回、計 9 要素)では、組み込みの要素は**すべて**辞書で `path` が `builtin`・`source` が `<名>@builtin` だった。思わぬ形(欄の欠け・別の `path`・文字列の要素)は、本物で見ていない形なので、通さず失敗にする。文字列の要素を通す道は残さない(本物に無く、通す理由が無い)。
- 作業フォルダの検査に `AGENTS.md` を足した訳: 許した `cc-plugin-agents-md` は、公式に「`AGENTS.md` をプロジェクトの指示として読む」`[doc:mods]`。作業フォルダに置かれていれば指示が入り込むので、`.claude`・`CLAUDE.md` と同じく走らせずに失敗にする。**作業フォルダの親の方向へたどって読むかは、公式に書かれておらず分からない**。分からぬので推測で検査は足さない(作業フォルダは毎回新しい一時フォルダで、親は調べない前提のまま。上の 10 節)。

## 出典

公式ドキュメント(2026-11-27 に取得):

- <https://code.claude.com/docs/en/cli-reference>(`[doc:cli-reference]`)
- <https://code.claude.com/docs/en/headless>(`[doc:headless]`)
- <https://code.claude.com/docs/en/permissions>(`[doc:permissions]`)
- <https://code.claude.com/docs/en/permission-modes>
- <https://code.claude.com/docs/en/settings> と <https://code.claude.com/docs/en/settings-reference>(`[doc:settings]` `[doc:settings-reference]`)
- <https://code.claude.com/docs/en/env-vars>(`[doc:env-vars]`)
- <https://code.claude.com/docs/en/authentication>(`[doc:authentication]`)
- <https://code.claude.com/docs/en/mcp>(`[doc:mcp]`)
- <https://code.claude.com/docs/en/memory>(`[doc:memory]`)
- <https://code.claude.com/docs/en/hooks>(`[doc:hooks]`)
- <https://code.claude.com/docs/en/plugins>・<https://code.claude.com/docs/en/plugins-reference>・<https://code.claude.com/docs/en/plugins/create>(`[doc:plugins-reference]` `[doc:plugins/create]`)
- <https://code.claude.com/docs/en/plugins/cli-reference>(`[doc:plugins/cli-reference]`)
- <https://code.claude.com/docs/en/skills>(`[doc:skills]`)
- <https://code.claude.com/docs/en/agent-sdk/structured-outputs>(`StructuredOutput` の道具。1 節 3e)
- <https://code.claude.com/docs/en/github-actions>
- 11 節(2026-11-30 に取得): <https://code.claude.com/docs/en/plugins/mods/overview.md>・<https://code.claude.com/docs/en/plugins/manifest-reference.md>・<https://code.claude.com/docs/en/plugins/cli-reference.md>・<https://code.claude.com/docs/en/settings-reference.md>・<https://code.claude.com/docs/en/cli-reference.md>・<https://code.claude.com/docs/en/env-vars.md>。1 節〜10 節の出典のうち、`plugins-reference` は `plugins/manifest-reference` へ、`plugins` は `plugins/overview` へ転送されるようになった。

手元の `--help`(版 2.1.332): `claude --help`・`claude plugin --help`・`claude plugin validate --help`・`claude mcp --help`・`claude auth --help`・`claude setup-token --help`。
