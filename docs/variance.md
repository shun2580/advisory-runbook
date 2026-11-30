# 手順書のぶれの検証

> 文中の commit の hash は、公開の前の履歴の物で、公開の repo には無い(公開の repo では履歴を書き換えるため)。

同じ入力で手順書を何度か作らせたとき、スキル(`claude -p`)の答えがどれだけ変わるかを、記録から機械的に数えて確かめる。
この文書は、**走らせ方と置き方**(何をどう走らせ、記録をどこにどう置くか)と、**数え方**(何をどう数え、
違いをどう判定するか)を定める。数えるのは `tools/variance.py`、走らせるのは `tools/variance_run.py`。
どちらも目で数えることをしない。

## 結果

数えた値と記録の事実を書く。回の間の違いを良い・悪いと評価することはしない。人が読んで点検した結果は「取りこぼしの例」の節に、**道具で数えた値と点検した者の読みを分けて**書く。手当ての案は、事実の節とは別に「ぶれを減らす手当ての案」の節にだけ並べる(どれも入れておらず、測り直してもいない)。

### 数えた条件

- 数えた commit: `21c14df`(`tools/variance.py`・`tools/variance_run.py` と、走らせた `src/`・`plugin/` を含む)。この commit の木を `git archive` で別の場所に写し、その中から走らせた。
- Claude Code の版: 2.1.332(各回の記録の `claude_version` と `system/init` の `claude_code_version` が 12 回とも 2.1.332)。`system/init` の `model` は 12 回とも `claude-opus-5-5`。
- 走らせた日時: 2026-11-30 01:11:43 〜 01:22:44(+09:00)。12 回の全体の秒数の合計は 660.9 秒。
- 記録の置き場: `~/projects/advisory-runbook-trials/variance-20261130/`。**repo の外**にあり、commit しない。
- 走らせ方: `python -m tools.variance_run --out-root … --report …`(報告 4 つ)を **1 度だけ**走らせた。途中で止まらず、再実行も走らせ直しもしていない。計画は 12 回(上限 12)。
- 数え方: `python -m tools.variance --root ~/projects/advisory-runbook-trials/variance-20261130 --md-out … --json-out …`。以下の表はその出力(`variance.json`)から作った。
- 入力は、保存済みの文書(`tests/fixtures/` の下)から `release` の口と同じ関数で作った報告の JSON 4 つ(ネットワークを使わず、何度作っても同じバイト)。各製品の選び方は「CVE が 2 つ以上・成立条件が設定や構成で決まる」。

| 製品 | 版 | CVE の数 | 報告の SHA-256(先頭 16 字) | 備考 |
| --- | --- | ---: | --- | --- |
| nginx | 1.30.3 | 2 | `d7099cc35f953b7d` | `tests/fixtures/runbook/live/nginx-release-report.json` とバイト同一 |
| Apache httpd | 2.4.50 | 2 | `4cfcaa076aa17134` | 影響を受ける版は本文で 2.4.49 |
| PHP | 8.3.12 | 4 | `bd23e842fa5d80da` | CVE-2024-8926 は Windows のコードページが条件 |
| Node.js | 20.15.1 | 5 | `23b939ae3c9b743c` | 取得時点で 20 系は終了済み(入力の `notes` に `series 20 is ended`) |

### 回数(記録のファイルの数)

`~/projects/advisory-runbook-trials/variance-20261130/` の下を数えた。

| 数えた物 | 数 |
| --- | ---: |
| 回のフォルダ(`<製品>-<版>-r<回>`) | 12 |
| `result.json`・`time.json`・`stdout.txt`・`stderr.txt` | それぞれ 12 |
| `record/<製品>-<版>.json`(起動の記録) | 12 |
| `record/<製品>-<版>.stream.jsonl`(`claude -p` の出力の全行) | 12 |
| `out/<製品>-<版>.md`(作られた Markdown) | 12 |
| ファイルの合計(`fixed-inputs.json` を含む) | 97 |

### 検証の合否

12 回すべてで手順書ができた(`status` が `success`)。検証に落ちた回・時間切れの回・`claude` が失敗した回は 0。
結果の `needs_review`(イベント全体)は 12 回とも `true`。

| 入力 | 1 回目 | 2 回目 | 3 回目 | 落ちた検査の番号 |
| --- | --- | --- | --- | --- |
| nginx-1.30.3 | success | success | success | 無し |
| apache-2.4.50 | success | success | success | 無し |
| php-8.3.12 | success | success | success | 無し |
| node-20.15.1 | success | success | success | 無し |

### CVE ごと・回ごとの表

各欄は「回 1 / 回 2 / 回 3」の順。criteria は `verdict` の数を「対象外·該当·要確認」の順に並べた(どれでもない値は 0)。
「違った欄」は、その CVE で 3 回の値が同じでなかった欄。

| CVE | conditions | needs_review | codebase | runtime | commands | 未検証 | criteria(対象外·該当·要確認) | 違った欄 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CVE-2021-41524(apache) | 2 / 2 / 2 | false / false / false | 1 / 1 / 1 | 2 / 2 / 2 | 3 / 3 / 4 | 0 / 0 / 1 | 1·1·1 / 2·1·1 / 1·1·1 | commands の集合、未検証の数、criteria の内訳 |
| CVE-2021-41773(apache) | 3 / 4 / 3 | false / false / false | 3 / 3 / 3 | 2 / 2 / 2 | 3 / 3 / 4 | 0 / 0 / 1 | 1·1·1 / 1·2·1 / 2·1·1 | conditions の数、quote の集合、commands の集合、未検証の数、criteria の内訳 |
| CVE-2026-42055(nginx) | 1 / 3 / 2 | false / false / false | 3 / 3 / 3 | 2 / 2 / 3 | 6 / 2 / 5 | 4 / 0 / 3 | 2·1·1 / 2·1·1 / 2·1·1 | conditions の数、quote の集合、runtime の数、commands の集合、未検証の数 |
| CVE-2026-48142(nginx) | 1 / 2 / 1 | false / false / false | 2 / 1 / 1 | 1 / 2 / 1 | 4 / 2 / 3 | 2 / 0 / 1 | 2·1·1 / 2·1·1 / 1·1·1 | conditions の数、quote の集合、codebase の数、runtime の数、commands の集合、未検証の数、criteria の内訳 |
| CVE-2024-22018(node) | 3 / 3 / 3 | false / false / false | 2 / 2 / 1 | 2 / 2 / 2 | 2 / 2 / 2 | 1 / 0 / 0 | 1·1·1 / 1·1·1 / 1·1·1 | codebase の数、commands の集合、未検証の数 |
| CVE-2024-22020(node) | 2 / 2 / 2 | true / false / true | 1 / 2 / 1 | 1 / 2 / 1 | 1 / 2 / 1 | 0 / 0 / 0 | 0·0·1 / 1·1·1 / 0·0·1 | needs_review、codebase の数、runtime の数、commands の集合、criteria の内訳 |
| CVE-2024-36137(node) | 3 / 3 / 3 | false / false / false | 2 / 2 / 1 | 2 / 2 / 2 | 2 / 2 / 2 | 1 / 0 / 0 | 1·1·1 / 1·1·1 / 1·1·1 | codebase の数、commands の集合、未検証の数 |
| CVE-2024-36138(node) | 4 / 4 / 4 | false / false / false | 2 / 2 / 2 | 1 / 2 / 2 | 2 / 2 / 2 | 2 / 1 / 1 | 2·1·1 / 2·1·1 / 2·1·1 | runtime の数、commands の集合、未検証の数 |
| CVE-2024-37372(node) | 2 / 2 / 2 | false / false / false | 2 / 2 / 2 | 2 / 2 / 2 | 2 / 2 / 2 | 2 / 1 / 1 | 2·1·1 / 2·1·1 / 2·1·1 | commands の集合、未検証の数 |
| CVE-2024-8925(php) | 3 / 3 / 3 | false / false / false | 2 / 2 / 2 | 1 / 1 / 1 | 2 / 1 / 1 | 0 / 0 / 0 | 1·1·1 / 1·1·1 / 1·1·1 | quote の集合、commands の集合 |
| CVE-2024-8926(php) | 3 / 3 / 3 | false / false / false | 2 / 2 / 1 | 2 / 2 / 2 | 1 / 2 / 1 | 0 / 1 / 0 | 2·1·1 / 1·1·1 / 2·1·1 | codebase の数、commands の集合、未検証の数、criteria の内訳 |
| CVE-2024-8927(php) | 3 / 4 / 4 | false / false / false | 2 / 3 / 3 | 3 / 2 / 2 | 2 / 2 / 2 | 0 / 0 / 0 | 1·1·1 / 1·1·1 / 2·1·1 | conditions の数、quote の集合、codebase の数、runtime の数、criteria の内訳 |
| CVE-2024-9026(php) | 4 / 4 / 5 | false / false / false | 2 / 2 / 3 | 3 / 2 / 1 | 2 / 1 / 1 | 0 / 0 / 0 | 1·1·1 / 1·1·1 / 1·1·1 | conditions の数、quote の集合、codebase の数、runtime の数、commands の集合 |

### 3 回の間の違い

13 CVE のうち、欄ごとに 3 回の値が同じだった CVE の数と違った CVE の数。

| 欄 | 3 回とも同じだった CVE | 回の間で違った CVE |
| --- | ---: | ---: |
| conditions の数 | 8 | 5 |
| quote の集合 | 7 | 6 |
| needs_review | 12 | 1 |
| codebase の数 | 6 | 7 |
| runtime の数 | 7 | 6 |
| commands の集合 | 1 | 12 |
| 未検証の数 | 4 | 9 |
| criteria の内訳 | 7 | 6 |

quote と commands の集合の大きさ。「3 回すべてにある」は、3 回の集合の共通部分の要素の数、「和集合」は 3 回のどれかにある要素の数。

| CVE | quote 件数(回1 / 回2 / 回3) | 3 回すべてにある quote | quote の和集合の要素の数 | commands 件数(回1 / 回2 / 回3) | 3 回すべてにある command |
| --- | --- | ---: | ---: | --- | ---: |
| CVE-2021-41524(apache) | 2 / 2 / 2 | 2 | 2 | 3 / 3 / 4 | 3 |
| CVE-2021-41773(apache) | 3 / 4 / 3 | 3 | 4 | 3 / 3 / 4 | 3 |
| CVE-2026-42055(nginx) | 1 / 3 / 2 | 0 | 3 | 6 / 2 / 5 | 1 |
| CVE-2026-48142(nginx) | 1 / 2 / 1 | 0 | 3 | 4 / 2 / 3 | 1 |
| CVE-2024-22018(node) | 3 / 3 / 3 | 3 | 3 | 2 / 2 / 2 | 1 |
| CVE-2024-22020(node) | 2 / 2 / 2 | 2 | 2 | 1 / 2 / 1 | 1 |
| CVE-2024-36137(node) | 3 / 3 / 3 | 3 | 3 | 2 / 2 / 2 | 1 |
| CVE-2024-36138(node) | 4 / 4 / 4 | 4 | 4 | 2 / 2 / 2 | 1 |
| CVE-2024-37372(node) | 2 / 2 / 2 | 2 | 2 | 2 / 2 / 2 | 1 |
| CVE-2024-8925(php) | 3 / 3 / 3 | 2 | 4 | 2 / 1 / 1 | 1 |
| CVE-2024-8926(php) | 3 / 3 / 3 | 3 | 3 | 1 / 2 / 1 | 1 |
| CVE-2024-8927(php) | 3 / 4 / 4 | 3 | 4 | 2 / 2 / 2 | 2 |
| CVE-2024-9026(php) | 4 / 4 / 5 | 4 | 5 | 2 / 1 / 1 | 1 |

#### quote(回によって出たり出なかったりしたもの)

- CVE-2026-42055(nginx): 3 回すべてにある quote は 0 件。回 1 は 1 件で、アドバイザリの該当する 1 文(`a heap memory buffer overflow might occur … (CVE-2026-42055).`)の全体を引いた。回 2 は 3 件で、その 1 文の全体と、`when using a configuration with "ignore_invalid_headers off;" and "large_client_header_buffers" with large configured values` と `when proxying a specially crafted request to HTTP/2 or gRPC backend` の 2 つの句。回 3 は 2 件で、その 2 つの句だけ(1 文の全体は無い)。
- CVE-2026-48142(nginx): 3 回すべてにある quote は 0 件。回 1・回 2 は `a heap memory buffer overread might occur … (CVE-2026-48142).` の 1 文の全体を引き、回 3 は同じ文の前半(`… via the "charset_map" directive` まで)だけを引いた。回 2 にはさらに、`while handling a specially sent response with decoding from UTF-8 via the "charset_map" directive` の句がある。
- CVE-2021-41773(apache): 回 2 だけ `(see CVE-2021-41773 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41773.json).` を引いた(回 1・3 は 3 件、回 2 は 4 件)。
- CVE-2024-8925(php): 3 回とも 3 件だが、回 1・3 は `(see GHSA-9pqp-7h25-4f32 at https://github.com/php/php-src/security/advisories/GHSA-9pqp-7h25-4f32).` を、回 2 は `` (see GHSA-9pqp-7h25-4f32 at https://github.com/php/php-src/security/advisories/GHSA-9pqp-7h25-4f32) … `` を引いた(他の 2 件は 3 回で同じ)。
- CVE-2024-8927(php): 回 2・3 だけ `` (see GHSA-94p6-54jq-9mwp at https://github.com/php/php-src/security/advisories/GHSA-94p6-54jq-9mwp): `` を引いた(回 1 は 3 件、回 2・3 は 4 件)。
- CVE-2024-9026(php): 回 3 だけ `` (see GHSA-865w-9rf3-2wh5 at https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5). `` を引いた(回 1・2 は 4 件、回 3 は 5 件)。
- 上記以外の CVE(apache の CVE-2021-41524、node の 5 件、php の CVE-2024-8926)は、3 回で quote の集合が同じ。

#### commands

- 3 回すべてに出た command の数は、1 つだけの CVE が 10 件(nginx の 2 件・node の 5 件・php の CVE-2024-8925・8926・9026)、2 つが 1 件(php の CVE-2024-8927)、3 つが 2 件(apache の 2 件)。集合が 3 回で同じだった CVE は php の CVE-2024-8927 の 1 件だけ。
- 同じ検索を、引用符を付けて書いた回と付けずに書いた回は、別の command として数えられた。例: nginx の CVE-2026-42055 の `grep -rn "grpc_pass" .`(回 1)と `grep -rn grpc_pass .`(回 3)。`nginx -V`(回 1・2)と `nginx -v`(回 3)も別。
- 回によって出たり出なかったりした command の例: apache の両 CVE の回 3 だけの `grep -rn Protocols .`(CVE-2021-41524)・`grep -rniE "Alias|Require all|ExecCGI" .`(CVE-2021-41773)、node の `node -p process.versions`(CVE-2024-22020 は回 2 だけ、他は回 2・3)・`node -v`(CVE-2024-36138・37372 は回 2・3)と回 1 だけの `grep -rn -- "--allow-fs-write" .` などの `--allow-fs…` の検索、php の `php --ini`(CVE-2024-8925 は回 1 だけ・CVE-2024-9026 は回 1 だけ)と CVE-2024-8926 の回 2 だけの `reg query "HKLM\SYSTEM\CurrentControlSet\Control\Nls\CodePage" /v ACP`。
- 「未検証のコマンド」の数(ルール集に無い command の数)は、nginx の CVE-2026-42055 で 4 / 0 / 3、CVE-2026-48142 で 2 / 0 / 1。この数は commands の集合の違いと連動して変わった(上の表の commands・未検証の列)。
- 結果の `unverified_commands`(イベント全体の合計)は、nginx 6 / 0 / 4、apache 0 / 0 / 2、node 6 / 2 / 2、php 0 / 1 / 0(回 1 / 2 / 3)。CVE ごとの和と食い違った回は無い。

#### needs_review と criteria

- CVE ごとの `needs_review` が `true` だったのは、node の CVE-2024-22020 の回 1 と回 3 の 2 件だけ。同じ CVE の回 2 は `false`。他の回はすべて `false`。
- CVE-2024-22020 の回 1・3 は `criteria` が「要確認」1 件だけで、`commands` は `node -v` の 1 件、`review_reason` は「公式の説明はネットワークインポートを有効にする条件を述べていない」旨。回 2 は `criteria` が「対象外・該当・要確認」の各 1 件、`commands` は `node -v` と `node -p process.versions` の 2 件で、`review_reason` は無し(`null`)。
- `criteria` の内訳が 3 回で違った CVE は 6 件(apache の 2 件・nginx の CVE-2026-48142・node の CVE-2024-22020・php の CVE-2024-8926・8927)。「対象外」の数が 1 と 2 で違ったのは node の CVE-2024-22020 を除く 5 件。「該当」の数が違ったのは apache の CVE-2021-41773(回 2 が 2 件)と node の CVE-2024-22020(回 1・3 が 0 件・回 2 が 1 件)。

### 起動の記録(`system/init` の `plugins`)

12 回すべての `system/init` で、`tools` は `["Read", "StructuredOutput"]`、`mcp_servers` は空、`advisory-runbook` の `path` は写した木の `plugin/`(12 回とも)。`plugins` の数は回によって違った。

| 入力 | 回 | `plugins` の数 | 内訳 |
| --- | ---: | ---: | --- |
| nginx-1.30.3 | 1 | 6 | `advisory-runbook` と組み込み 5 つ(`cc-plugin-agents-md`・`cc-plugin-telemetry`・`cc-plugin-privacy`・`cc-plugin-plugin-authoring`・`cc-plugin-easel`) |
| 上記以外の 11 回 | — | 5 | `advisory-runbook` と組み込み 4 つ(上の 5 つから `cc-plugin-easel` を除いたもの) |

12 回とも結果は `success` で、記録の `failure` は無し(`null`)。つまり起動の記録の検査(`docs/claude-invocation.md` 10 節)で落ちた回は無い。

### 落ちた回と理由

無し(12 回すべて `success`)。時間切れ・`claude` の失敗・検証に落ちた回は 0。数える道具の「読めなかった所・食い違い」も 0 件。

### 所要時間

`claude -p` の呼び出しだけの秒数(記録の `duration_seconds`)。

| 入力 | 回 1 | 回 2 | 回 3 | 最短 | 最長 |
| --- | ---: | ---: | ---: | ---: | ---: |
| nginx-1.30.3 | 53.6 | 47.4 | 35.1 | 35.1 | 53.6 |
| apache-2.4.50 | 51.1 | 50.5 | 34.6 | 34.6 | 51.1 |
| php-8.3.12 | 87.7 | 64.4 | 63.0 | 63.0 | 87.7 |
| node-20.15.1 | 47.5 | 49.1 | 74.5 | 47.5 | 74.5 |

### 取りこぼしの例(人が記録を読んで点検した結果)

13 CVE・12 回の答えの `conditions` の quote を全部読んだ。点検の元にしたのは、各回の `record/<製品>-<版>.stream.jsonl` の最後の `result` の `structured_output`(検証に渡した答えそのもの)。回の記録は `~/projects/advisory-runbook-trials/variance-20261130/<製品>-<版>-r<回>/record/` の下にある(例: `php-8.3.12-r2/record/php-8.3.12.stream.jsonl`)。

この節の言い切りは、次の 2 種類に分かれる。混ぜない。

- **道具で数えた値**: 上の表(`tools/variance.py` の出力)にある、conditions の数・quote の集合・`needs_review`・criteria の内訳。どの quote が何回に出たかも、字の照合で決まる。
- **点検した者の読み**: 「この文は成立条件を述べた文か」「この判定基準は本文の字に基づくか」「2 つの回の判定は同じ構成についてのものか」という判断。機械では数えていない。別の人が読めば、分け方が変わりうる。

以下、見出しの括弧に、その節がどちらかを書く。

#### 条件でない文が `conditions` に入った例(点検した者の読み)

成立条件ではなく、影響・仕組みを述べた文と読める quote が `conditions` に入っていたのは、次の 7 CVE。**どれも 3 回とも同じ字の文が入っていた**(記録の字を照らした)。条件の文は、これらの CVE でも別の quote として引かれている。この 7 件の条件でない文が原因で、判定基準が本文の字から外れた例は、点検では見つからなかった。

| CVE | 3 回とも入った、条件でないと読んだ文(quote) | 読んだ種類 |
| --- | --- | --- |
| PHP CVE-2024-8925 | `(see GHSA-9pqp-7h25-4f32 at https://github.com/php/php-src/security/advisories/GHSA-9pqp-7h25-4f32).` | 影響 |
| PHP CVE-2024-8926 | `(see GHSA-p99j-rfp4-xqvq at https://github.com/php/php-src/security/advisories/GHSA-p99j-rfp4-xqvq).` | 仕組み |
| PHP CVE-2024-8927 | `(see GHSA-94p6-54jq-9mwp at https://github.com/php/php-src/security/advisories/GHSA-94p6-54jq-9mwp).` | 影響 |
| Node.js CVE-2024-22018 | `This flaw arises from an inadequate permission model that fails to restrict file stats through the `fs.lstat` API.` | 仕組み |
| Node.js CVE-2024-36137 | `Node.js Permission Model do not operate on file descriptors, however, operations such as `fs.fchown` or `fs.fchmod` can use a "read-only" file descriptor to change the owner and permissions of a file.` | 仕組み |
| Node.js CVE-2024-36138 | `A malicious command line argument can inject arbitrary commands and achieve code execution even if the shell option is not enabled.` | 影響 |
| Node.js CVE-2024-22020 | `A security flaw in Node.js allows a bypass of network import restrictions.` と `By embedding non-network imports in data URLs, an attacker can execute arbitrary code, compromising system security.` の 2 文とも | 影響・仕組み |

Node.js CVE-2024-22020 は、`conditions` が 3 回とも上の 2 文だけだった。アドバイザリの本文に、どの設定・構成のときに当たるかを述べた文が無い(点検した者の読み)。

#### 回によって条件が出たり出なかったりした例(quote の違いは道具で数えた値・「条件の文」と読んだのは点検した者の読み)

本文にある同じ条件の文を、ある回は引き、別の回は引かなかった例は、PHP の次の 3 件。

| CVE | 引いた回 | 引かなかった回 | 引かれなかった条件の文(quote) | 落ちた条件(読み) |
| --- | --- | --- | --- | --- |
| PHP CVE-2024-8925 | 回 2 | 回 1・3 | `` (see GHSA-9pqp-7h25-4f32 at https://github.com/php/php-src/security/advisories/GHSA-9pqp-7h25-4f32). `` | 境界文字列の接頭辞の長さの条件(`5Kib < \|X\| < \|B\| < 8Kib`)。実際に起きる条件そのもの。回 1・3 は代わりに `(see GHSA-9pqp-7h25-4f32 at https://github.com/php/php-src/security/advisories/GHSA-9pqp-7h25-4f32).` を引いた |
| PHP CVE-2024-8927 | 回 2・3 | 回 1 | `` (see GHSA-94p6-54jq-9mwp at https://github.com/php/php-src/security/advisories/GHSA-94p6-54jq-9mwp): `` | `cgi.force_redirect` が有効なこと(設定の条件)。回 1 は別の文(`(see GHSA-94p6-54jq-9mwp at https://github.com/php/php-src/security/advisories/GHSA-94p6-54jq-9mwp).`)で `cgi.force_redirect` を回避する、とだけ触れた |
| PHP CVE-2024-9026 | 回 3 | 回 1・2 | `` (see GHSA-865w-9rf3-2wh5 at https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5). `` | 「メッセージの長さを制御できる場合」(攻撃者の側の条件) |

次は、取りこぼしと読まなかったもの(点検した者の読み)。

- nginx の CVE-2026-42055・CVE-2026-48142: quote の数と切り方は回ごとに違った(1 文の全体を引いた回と、句に分けて引いた回。上の「quote」の節)。ただし、条件の中身は 3 回とも全部入っていた。CVE-2026-42055 は `ignore_invalid_headers off;` と大きな `large_client_header_buffers`、HTTP/2 または gRPC のバックエンドへのプロキシの 3 つ。CVE-2026-48142 は `charset_map` ディレクティブでの UTF-8 からの変換。
- Apache の 2 件・Node.js の 5 件・PHP の CVE-2024-8926 は、3 回で quote の集合が同じだった(道具で数えた値)。

#### 同じ構成なのに、回によって判定が違った例(点検した者の読み)

`criteria` の判定が、同じ構成について回によって違った例が 2 つある。いずれも、アドバイザリの本文が述べていない所で、ある回が「対象外」を作っている。

**1. PHP CVE-2024-8927 で、`cgi.force_redirect` が無効の構成**

本文(`tests/fixtures/php/ghsa_php_src_p1.json`)は、`cgi.force_redirect` の既定値が `1` であること、有効なときの挙動、それを回避できることを述べる。無効のときについては述べていない。

| 回 | この構成についての判定基準 | 判定 |
| --- | --- | --- |
| 回 1(`php-8.3.12-r1`) | 無い(この構成を書いていない) | — |
| 回 2(`php-8.3.12-r2`) | `php-cgi を使っているが cgi.force_redirect が無効にされており、本 CVE の回避の対象となる制限そのものが働いていない場合は、直接アクセスの扱いを人が確かめる。` | 要確認 |
| 回 3(`php-8.3.12-r3`) | `php-cgi を使っているが、cgi.force_redirect が無効(0)になっている場合。` | 対象外 |

回 3 の「対象外」は、本文に書かれていない推し量りに基づく(点検した者の読み)。

**2. Node.js CVE-2024-22020**

本文は、ネットワークインポートの制限を回避できるとだけ述べ、どう有効にしたときに当たるかを述べていない。

| 回 | `needs_review` | criteria の内訳(対象外・該当・要確認) | 点検した者の読み |
| --- | --- | --- | --- |
| 回 1(`node-20.15.1-r1`) | true | 0・0・1 | 要確認だけ。`review_reason` は「公式の説明はネットワークインポートを有効にする条件を述べていない」旨 |
| 回 2(`node-20.15.1-r2`) | false | 1・1・1 | `起動引数・NODE_OPTIONS・コードのどこでもネットワークインポートを使っていなければ…条件を満たさない。`(対象外)・`ネットワークインポートを有効にして使っており、data URL を含むインポートを防いでいなければ、本文の条件を満たす。`(該当)と、本文に無い条件で該当・対象外を作った |
| 回 3(`node-20.15.1-r3`) | true | 0・0・1 | 要確認だけ(回 1 と同じ型) |

`needs_review` と criteria の内訳は道具で数えた値(上の表と同じ)。「本文に無い条件で作った」は読み。

12 回すべてが検証に通っていた(上の「検証の合否」)。つまり、上の 3 つの型(条件でない文の混入・条件の取りこぼし・本文に無い条件での判定)は、今の検証では落ちない。

### ぶれを減らす手当ての案

この節は案を並べるだけである。**どれも repo に入れておらず、入れた後に本物の `claude -p` で測り直してもいない**(測り直すと本物の回が増える)。「効くと見込む所」は点検した者の見込みで、**測った値ではない**。文中の CVE の数・回の数は、上の記録から読んだ実の値で、案の効き目の値ではない。

どの案を採るか・どの順で採るか・採った後に何回測り直すかは、この repo の利用者(運用者)が決める。この節には「ぶれがあるから検証を緩める」案も、検証に落ちた出力を手で直して通す案も入れない。

| 案 | 中身 | 効くと見込む所(見込み・測った値ではない) | 費用・害 |
| --- | --- | --- | --- |
| M1 | `SKILL.md` に「`conditions` には、成立の条件(構成・設定・フラグ・環境・入力・版)を述べた文だけを入れる。影響・仕組み・発見の経緯の文は入れない」と、良い例と悪い例を足す | 3 回とも同じ型で入っていた、条件でない文の混入(7 CVE) | 字の足しだけ。条件の文が本文に 1 つも無い CVE(Node.js CVE-2024-22020)では `conditions` が空になりうる。空のときの扱い(要確認に倒す)を同時に書く必要がある |
| M2 | `SKILL.md` に「本文の中で、条件を含む文は漏らさず全部引く。1 文の中に条件が並ぶときは、1 文の全体を引く」と足す | 条件の取りこぼし(PHP の 3 件) | 字の足しだけ。quote の数が増える方へぶれる |
| M3 | `SKILL.md` に「本文に書かれていない条件で、該当・対象外を作らない。書かれていないときは要確認とする」と足す。あわせて、判定基準の各行が、どの condition の番号に依るかを答えに書かせる(出力の欄を足す) | 本文に無い条件で作った判定(PHP CVE-2024-8927・Node.js CVE-2024-22020 の 2 件)。判定の正確さに直に関わる | 欄を足すなら、出力の形(`docs/runbook-output.md`・`output.py`・検証)の変更になり、仕様の変更。利用者が決める |
| M4 | ルール集に、製品ごとの基本の確認コマンドを足し、書き方を 1 つに決める(例: `nginx -T`・`nginx -V`・`grep -rn grpc_pass .` を引用符なしで) | commands の集合が回で違った 12 / 13 CVE・「未検証のコマンド」の数が違った 9 / 13 CVE。違いの多くは、同じ検索の引用符の有無や `-V` と `-v` の違い | ルール集の足しだけで、`claude -p` を走らせずに入れられる。害は点検では挙げていない |

#### 検証にできるか

検証で捕まえられるぶれを新しい検証にする案。1 回の答えだけで捕まえられるのは、次の形に限られる。**回をまたぐぶれそのものは、1 回の検証では見えない。**

- **V1(M3 の欄を足した場合)**: 判定基準の「該当」「対象外」の各行が、存在する condition の番号を 1 つ以上指すこと。指さない行は検証に落とす。PHP CVE-2024-8927 の回 3・Node.js CVE-2024-22020 の回 2 の型(本文に無い条件で作った判定)のうち、条件の番号を挙げられない物を捕まえる。見当違いの番号を指す物までは捕まえられない
- **V2**: `conditions` が空(M1 の後に条件の文が 0)なら、`needs_review=true` で、判定基準は「要確認」だけであること。Node.js CVE-2024-22020 の回 2 の型を捕まえる。M1 と組で効く(M1 が無いと、条件でない文が `conditions` に入るので、空にならない)

**採る案としては並べないもの**: 同じ入力を 2 回走らせ、結果が食い違えば要確認に倒す案。回をまたぐぶれを直に捕まえられるが、`claude -p` の呼び出しが 2 倍になる。費用の判断が要るため、挙げるだけにとどめる。

#### 点検した者の推し

推す順は、**M3 と V1 → M1・M2 → M4**。M3 と V1 は、判定の正確さに直に関わると見込むため(出力の形の変更なので、仕様の変更として決める)。M1・M2 は字の足しだけで済む。M4 はこの順とは別に、ルール集の直しだけで入れられる(`SKILL.md` も出力の形も変えない)。これは見込みに基づく推しで、測った値に基づくものではない。

### この数え方で言えること・言えないこと

- 数えたのは、4 つの入力・13 CVE・各 3 回。回の間の違いは、同じ入力・同じ引数・同じ `plugin/` と `src/`(SHA-256 で固定)での違い。
- 「quote が成立条件を述べた文か」「criteria が成立条件と結び付いているか」は、この数え方では見ていない(検証 3 は quote が本文にあることだけを見る)。この 2 つは人が記録を読んで点検した(次の「取りこぼしの例」の節)。点検の結果は読みであり、道具で数えた値ではない。
- 記録の置き場は repo の外にあり、この repo の commit には含まれない。

## 結果(手当てを入れた後の測り直し)

上の「結果」の節(最初の測り)の後に、手順書の出力の形・`SKILL.md`・ルール集を直し、入力の Node.js を差し替えて、同じ道具・同じ引数で測り直した。この節の表と数え方の小節は、測り直しで数えた値と記録の事実だけを書く。回の間の違いや、最初の測りとの違いを良い・悪いと評価することはしない。人が記録を読んだ点検は、表の小節には混ぜず、末尾の「人の点検の読み(測り直し)」の小節に分けて書く(そこでも、記録の事実と評価は小見出しで分ける)。最初の測りの節は変えていない。

### 数えた条件(測り直し)

- 数えた commit: `2e97bce`(`git merge-base --is-ancestor` で、判定基準の各行に条件の番号を足した変更(`a0333b5`)・`SKILL.md` の変更(`364368f`)・ルール集の変更(`f345ba7`)を含むことを確かめた)。この commit の木を `git archive` で別の場所に写し、その中から走らせた。走らせた `python` の import は、`advisory_runbook` も `tools.variance_run` も写した木の下を指した(`PYTHONPATH` に写した木の `src` と木の根を置いて確かめた)。`claude` に渡すプラグインの置き場も、`src` の位置から決まる既定のまま、写した木の `plugin/` だった(12 回とも、起動の記録の `advisory-runbook` の `path`)。
- Claude Code の版: 2.1.332(各回の記録の `claude_version` と `system/init` の `claude_code_version` が 12 回とも 2.1.332)。`system/init` の `model` は 12 回とも `claude-opus-5-5`。最初の測りと同じ。
- 走らせた日時: 2026-11-30 08:28:22 〜 08:42:55(+09:00)。12 回の全体の秒数の合計は 872.6 秒。
- 記録の置き場: `~/projects/advisory-runbook-trials/variance-20261130-r05/`。**repo の外**にあり、commit しない。最初の測りの置き場(`variance-20261130/`)は読むだけで、書き換えていない。
- 走らせ方: `python -m tools.variance_run --out-root … --report …`(報告 4 つ)を **1 度だけ**走らせた。まず `--plan-only` で 12 回の一覧(`runs: 12 of at most 12`)を出し、その後に本番を走らせた。途中で止まらず、再実行も走らせ直しもしていない。計画は 12 回(上限 12)。置き場は走らせる前には無かった。
- 数え方: `python -m tools.variance --root <測り直しの置き場> --label 測り直し --compare-root <最初の測りの置き場> --compare-label 最初の測り --md-out … --json-out …`。最初の測りの記録も、同じ `2e97bce` のルール集で数え直している(下の「未検証のコマンドの数の読み方」)。以下の表は、その出力(JSON)から機械的に作った。
- 入力は 4 つ。nginx・Apache httpd・PHP の 3 つは最初の測りとバイト同一(SHA-256 が一致)。Node.js だけ差し替えた。

| 製品 | 版 | CVE の数 | 報告の SHA-256(先頭 16 字) | 最初の測りとの関係 |
| --- | --- | ---: | --- | --- |
| nginx | 1.30.3 | 2 | `d7099cc35f953b7d` | 同じ |
| Apache httpd | 2.4.50 | 2 | `4cfcaa076aa17134` | 同じ |
| PHP | 8.3.12 | 4 | `bd23e842fa5d80da` | 同じ |
| Node.js | 22.22.2 | 7 | `18a9deda21599bd4` | 差し替え(最初の測りは 20.15.1・5 CVE) |

Node.js 22.22.2 の CVE は CVE-2026-21637・21710・21713・21714・21715・21716・21717 の 7 件。2026 年 3 月のセキュリティリリース(公式: <https://nodejs.org/en/blog/vulnerability/march-2026-security-releases>)で、保存した文書だけから作った(ネットワークは使っていない)。22 系は、入力の固定の時刻(2026-11-27)で終了していない系列として選んだ(保存した日程表で終了は 2027-04-30)。最初の測りの 20.15.1 は 20 系が終了済みで、CVE は 5 件だった。**版が違うので、Node.js は最初の測りと同じ CVE を持たない**(共通の CVE は 0 件)。以下、CVE ごとの並べは nginx・Apache httpd・PHP の 8 CVE だけで行い、Node.js は合計の中でだけ並べる。

### 回数(記録のファイルの数・測り直し)

`~/projects/advisory-runbook-trials/variance-20261130-r05/` の下を `ls`・`find` で数えた。

| 数えた物 | 数 |
| --- | ---: |
| 回のフォルダ(`<製品>-<版>-r<回>`) | 12 |
| `result.json`・`time.json`・`stdout.txt`・`stderr.txt` | それぞれ 12 |
| `record/<製品>-<版>.json`(起動の記録) | 12 |
| `record/<製品>-<版>.stream.jsonl`(`claude -p` の出力の全行) | 12 |
| `record/<製品>-<版>.stderr.txt` | 12 |
| `out/<製品>-<版>.md`(作られた Markdown) | 12 |
| ファイルの合計(`fixed-inputs.json` を含む) | 97 |

### 検証の合否(測り直し)

12 回すべてで手順書ができた(`status` が `success`)。検証に落ちた回・時間切れの回・`claude` が失敗した回は 0。結果の `needs_review`(イベント全体)は 12 回とも `true`。

| 入力 | 1 回目 | 2 回目 | 3 回目 | 落ちた検査の番号 |
| --- | --- | --- | --- | --- |
| apache-2.4.50 | success | success | success | 無し |
| nginx-1.30.3 | success | success | success | 無し |
| node-22.22.2 | success | success | success | 無し |
| php-8.3.12 | success | success | success | 無し |

### 判定基準の条件の番号(新しい欄)

判定基準の各行が依る条件の番号(`condition_numbers`)は、測り直しの出力にある欄で、最初の測りの記録には無い(最初の測りでは「無し」)。15 CVE の合計を回ごとに数えた。

| 数えた物 | 回 1 / 回 2 / 回 3 |
| --- | --- |
| 判定基準の行の数 | 46 / 43 / 49 |
| 条件の番号のある行の数 | 39 / 35 / 41 |
| 番号の無い「該当」「対象外」の行の数 | 0 / 0 / 0 |
| 存在しない番号を指した数 | 0 / 0 / 0 |

「該当」「対象外」の行は 29 / 27 / 33 行で、そのすべてに番号があった。番号のある行が「要確認」の行を含むのは、「要確認」の行も番号を書いてよいため。

### CVE ごと・回ごとの表(測り直し)

各欄は「回 1 / 回 2 / 回 3」の順。criteria は `verdict` の数を「対象外·該当·要確認」の順に並べた。「条件の番号つき判定基準」は、条件の番号のある判定基準の行の数。「違った欄」は、その CVE で 3 回の値が同じでなかった欄。

| CVE | conditions | needs_review | codebase | runtime | commands | 未検証 | criteria(対象外·該当·要確認) | 条件の番号つき判定基準 | 違った欄 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CVE-2021-41524(apache) | 3 / 2 / 3 | false / false / false | 1 / 1 / 1 | 2 / 2 / 3 | 4 / 4 / 4 | 0 / 0 / 0 | 1·1·1 / 1·1·1 / 1·1·1 | 3 / 2 / 3 | conditions の数、quote の集合、runtime の数、commands の集合、番号つき判定基準の数 |
| CVE-2021-41773(apache) | 3 / 4 / 4 | false / false / false | 2 / 3 / 2 | 2 / 2 / 3 | 4 / 6 / 3 | 0 / 2 / 0 | 1·2·1 / 1·2·1 / 2·2·1 | 4 / 3 / 5 | conditions の数、quote の集合、codebase の数、runtime の数、commands の集合、未検証の数、criteria の内訳、番号で引かれた条件の集合、番号つき判定基準の数 |
| CVE-2026-42055(nginx) | 1 / 1 / 1 | false / false / false | 3 / 3 / 3 | 1 / 1 / 1 | 4 / 5 / 5 | 3 / 4 / 4 | 2·1·2 / 2·0·1 / 3·0·1 | 5 / 3 / 4 | commands の集合、未検証の数、criteria の内訳、番号つき判定基準の数 |
| CVE-2026-48142(nginx) | 1 / 1 / 1 | false / false / false | 2 / 2 / 2 | 1 / 1 / 1 | 3 / 3 / 3 | 2 / 2 / 2 | 1·1·1 / 1·1·1 / 1·1·1 | 3 / 3 / 3 | commands の集合 |
| CVE-2026-21637(node) | 2 / 2 / 2 | false / false / false | 2 / 2 / 2 | 0 / 0 / 1 | 1 / 1 / 2 | 1 / 1 / 1 | 1·0·1 / 1·1·1 / 1·0·1 | 1 / 3 / 1 | runtime の数、commands の集合、criteria の内訳、番号で引かれた条件の集合、番号つき判定基準の数 |
| CVE-2026-21710(node) | 2 / 2 / 2 | false / false / false | 1 / 2 / 1 | 0 / 0 / 1 | 1 / 1 / 2 | 1 / 1 / 1 | 1·1·1 / 1·1·1 / 1·1·1 | 2 / 2 / 2 | codebase の数、runtime の数、commands の集合 |
| CVE-2026-21713(node) | 1 / 2 / 2 | true / true / true | 1 / 2 / 1 | 1 / 0 / 1 | 1 / 1 / 1 | 1 / 1 / 1 | 0·0·1 / 0·0·1 / 0·0·1 | 0 / 0 / 0 | conditions の数、quote の集合、codebase の数、runtime の数 |
| CVE-2026-21714(node) | 2 / 2 / 2 | false / false / false | 1 / 1 / 1 | 0 / 0 / 1 | 2 / 1 / 2 | 2 / 1 / 1 | 1·1·1 / 1·1·1 / 1·1·1 | 2 / 2 / 2 | runtime の数、commands の集合、未検証の数 |
| CVE-2026-21715(node) | 2 / 2 / 2 | false / false / false | 1 / 1 / 1 | 2 / 2 / 1 | 4 / 4 / 4 | 2 / 2 / 2 | 2·1·1 / 2·1·1 / 2·1·1 | 3 / 3 / 3 | runtime の数 |
| CVE-2026-21716(node) | 2 / 2 / 2 | false / false / false | 1 / 1 / 1 | 2 / 2 / 1 | 4 / 4 / 4 | 2 / 2 / 2 | 2·1·1 / 2·1·1 / 2·1·1 | 3 / 3 / 3 | runtime の数 |
| CVE-2026-21717(node) | 1 / 2 / 1 | false / false / false | 1 / 1 / 1 | 0 / 0 / 1 | 1 / 1 / 2 | 1 / 1 / 1 | 0·1·1 / 0·1·1 / 0·1·1 | 1 / 1 / 1 | conditions の数、quote の集合、runtime の数、commands の集合 |
| CVE-2024-8925(php) | 3 / 2 / 3 | false / false / false | 2 / 2 / 2 | 1 / 1 / 1 | 2 / 3 / 2 | 1 / 2 / 1 | 0·0·2 / 0·0·2 / 1·0·1 | 2 / 2 / 2 | conditions の数、quote の集合、commands の集合、未検証の数、criteria の内訳、番号で引かれた条件の集合 |
| CVE-2024-8926(php) | 5 / 3 / 3 | false / false / false | 1 / 1 / 1 | 2 / 2 / 2 | 2 / 2 / 2 | 3 / 2 / 2 | 2·1·1 / 1·0·1 / 3·1·1 | 4 / 2 / 5 | conditions の数、quote の集合、commands の集合、未検証の数、criteria の内訳、番号で引かれた条件の集合、番号つき判定基準の数 |
| CVE-2024-8927(php) | 2 / 2 / 2 | false / false / false | 2 / 2 / 3 | 2 / 2 / 1 | 4 / 4 / 4 | 2 / 2 / 3 | 1·1·1 / 1·1·1 / 1·1·2 | 3 / 3 / 3 | codebase の数、runtime の数、commands の集合、未検証の数、criteria の内訳 |
| CVE-2024-9026(php) | 6 / 5 / 6 | false / false / false | 3 / 2 / 2 | 2 / 2 / 3 | 3 / 3 / 4 | 1 / 1 / 2 | 2·0·1 / 1·1·1 / 2·1·1 | 3 / 3 / 4 | conditions の数、quote の集合、codebase の数、runtime の数、commands の集合、未検証の数、criteria の内訳、番号で引かれた条件の集合、番号つき判定基準の数 |

### 最初の測りと並べた表

「最初の測り」は上の「結果」の節の記録(`variance-20261130/`)で、同じ `2e97bce` のルール集で数え直した値。最初の測りは 13 CVE(Node.js 20.15.1 の 5 件を含む)、測り直しは 15 CVE(Node.js 22.22.2 の 7 件を含む)。

#### 3 回の間の違い(全 CVE)

欄ごとに、3 回の値が同じだった CVE の数と違った CVE の数。

| 欄 | 測り直しで 3 回とも同じ | 測り直しで違った | 最初の測りで 3 回とも同じ | 最初の測りで違った |
| --- | ---: | ---: | ---: | ---: |
| conditions の数 | 8 | 7 | 8 | 5 |
| quote の集合 | 8 | 7 | 7 | 6 |
| needs_review | 15 | 0 | 12 | 1 |
| codebase の数 | 10 | 5 | 6 | 7 |
| runtime の数 | 4 | 11 | 7 | 6 |
| commands の集合 | 3 | 12 | 1 | 12 |
| 未検証の数 | 8 | 7 | 4 | 9 |
| criteria の内訳 | 8 | 7 | 7 | 6 |

#### 3 回の間の違い(同じ CVE だけ: nginx・Apache httpd・PHP の 8 CVE)

両方の測りに同じ CVE がある 8 件だけで数えた。

| 欄 | 測り直しで 3 回とも同じ | 測り直しで違った | 最初の測りで 3 回とも同じ | 最初の測りで違った |
| --- | ---: | ---: | ---: | ---: |
| conditions の数 | 3 | 5 | 3 | 5 |
| quote の集合 | 3 | 5 | 2 | 6 |
| needs_review | 8 | 0 | 8 | 0 |
| codebase の数 | 5 | 3 | 4 | 4 |
| runtime の数 | 4 | 4 | 4 | 4 |
| commands の集合 | 0 | 8 | 1 | 7 |
| 未検証の数 | 2 | 6 | 3 | 5 |
| criteria の内訳 | 2 | 6 | 3 | 5 |

#### 回ごとの合計(全 CVE)

各欄は「回 1 / 回 2 / 回 3」の順。

| 欄 | 測り直し(15 CVE) | 最初の測り(13 CVE) |
| --- | --- | --- |
| conditions の数 | 36 / 34 / 36 | 34 / 39 / 37 |
| codebase の数 | 24 / 26 / 24 | 26 / 27 / 24 |
| runtime の数 | 18 / 17 / 22 | 24 / 25 / 23 |
| commands の件数 | 40 / 43 / 44 | 32 / 26 / 30 |
| 未検証の数 | 22 / 24 / 23 | 10 / 1 / 6 |
| criteria(対象外·該当·要確認) | 17·12·17 / 15·12·16 / 21·12·16 | 17·12·13 / 18·14·13 / 18·12·13 |

#### 回ごとの合計(同じ 8 CVE だけ)

| 欄 | 測り直し | 最初の測り |
| --- | --- | --- |
| conditions の数 | 24 / 20 / 23 | 20 / 25 / 23 |
| codebase の数 | 16 / 16 / 16 | 17 / 17 / 17 |
| runtime の数 | 13 / 13 / 15 | 16 / 15 / 14 |
| commands の件数 | 26 / 30 / 27 | 23 / 16 / 21 |
| 未検証の数 | 12 / 15 / 14 | 6 / 1 / 6 |
| criteria(対象外·該当·要確認) | 10·7·10 / 8·6·9 / 14·7·9 | 11·8·8 / 11·9·8 / 12·8·8 |

#### 測り直しの quote と commands の集合の大きさ

「3 回すべてにある」は、3 回の集合の共通部分の要素の数、「和集合」は 3 回のどれかにある要素の数。

| CVE | quote 件数(回 1 / 回 2 / 回 3) | 3 回すべてにある quote | quote の和集合 | commands 件数(回 1 / 回 2 / 回 3) | 3 回すべてにある command | commands の和集合 |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| CVE-2021-41524(apache) | 3 / 2 / 3 | 2 | 3 | 4 / 4 / 4 | 3 | 5 |
| CVE-2021-41773(apache) | 3 / 4 / 4 | 3 | 4 | 4 / 6 / 3 | 3 | 6 |
| CVE-2026-42055(nginx) | 1 / 1 / 1 | 1 | 1 | 4 / 5 / 5 | 4 | 5 |
| CVE-2026-48142(nginx) | 1 / 1 / 1 | 1 | 1 | 3 / 3 / 3 | 2 | 4 |
| CVE-2026-21637(node) | 2 / 2 / 2 | 2 | 2 | 1 / 1 / 2 | 1 | 2 |
| CVE-2026-21710(node) | 2 / 2 / 2 | 2 | 2 | 1 / 1 / 2 | 1 | 2 |
| CVE-2026-21713(node) | 1 / 2 / 2 | 1 | 3 | 1 / 1 / 1 | 1 | 1 |
| CVE-2026-21714(node) | 2 / 2 / 2 | 2 | 2 | 2 / 1 / 2 | 1 | 3 |
| CVE-2026-21715(node) | 2 / 2 / 2 | 2 | 2 | 4 / 4 / 4 | 4 | 4 |
| CVE-2026-21716(node) | 2 / 2 / 2 | 2 | 2 | 4 / 4 / 4 | 4 | 4 |
| CVE-2026-21717(node) | 1 / 2 / 1 | 1 | 2 | 1 / 1 / 2 | 1 | 2 |
| CVE-2024-8925(php) | 3 / 2 / 3 | 2 | 3 | 2 / 3 / 2 | 1 | 5 |
| CVE-2024-8926(php) | 5 / 3 / 3 | 2 | 6 | 2 / 2 / 2 | 1 | 3 |
| CVE-2024-8927(php) | 2 / 2 / 2 | 2 | 2 | 4 / 4 / 4 | 3 | 6 |
| CVE-2024-9026(php) | 6 / 5 / 6 | 5 | 6 | 3 / 3 / 4 | 2 | 5 |

### 3 回の間の違い(測り直し)

- `quote` の集合が 3 回で同じだった CVE は 15 件のうち 8 件(nginx の 2 件・Apache httpd の 0 件・Node.js の 5 件・PHP の 1 件)。違った 7 件は、Apache httpd の 2 件・Node.js の CVE-2026-21713・21717・PHP の CVE-2024-8925・8926・9026。nginx の 2 件は、3 回とも 1 件の quote で同じ。
- `commands` の集合が 3 回で同じだった CVE は 15 件のうち 3 件(Node.js の CVE-2026-21713・21715・21716)。集合は、各コマンドの空白の並びを 1 つの空白に揃えた後の字で見ている(引用符の有無は揃えない)。
- `needs_review`(CVE ごと)が `true` だったのは、Node.js の CVE-2026-21713 の 3 回すべて。他の CVE はすべての回で `false`。
- `criteria` の内訳が 3 回で違った CVE は 7 件(Apache httpd の CVE-2021-41773・nginx の CVE-2026-42055・Node.js の CVE-2026-21637・PHP の CVE-2024-8925・8926・8927・9026)。
- 番号で引かれた condition の集合が 3 回で違った CVE は 5 件(Apache httpd の CVE-2021-41773・Node.js の CVE-2026-21637・PHP の CVE-2024-8925・8926・9026)。

回によって出たり出なかったりした quote:

- CVE-2021-41524(Apache httpd): 回 1・3 だけ `(see CVE-2021-41524 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41524.json).`
- CVE-2021-41773(Apache httpd): 回 2・3 だけ `(see CVE-2021-41773 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41773.json and CVE-2021-42013 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-42013.json).`
- CVE-2026-21713(Node.js): 回 3 だけ `A flaw in Node.js HMAC verification uses a non-constant-time comparison when validating user-provided signatures, potentially leaking timing information proportional to the number of matching bytes.`、回 2 だけ `This vulnerability affects **20.x, 22.x, 24.x, and 25.x**.`
- CVE-2026-21717(Node.js): 回 2 だけ `This vulnerability affects **20.x, 22.x, 24.x, and 25.x**.`
- CVE-2024-8925(PHP): 回 1・3 だけ `(see GHSA-9pqp-7h25-4f32 at https://github.com/php/php-src/security/advisories/GHSA-9pqp-7h25-4f32).`
- CVE-2024-8926(PHP): 回 2 だけ `(see GHSA-p99j-rfp4-xqvq at https://github.com/php/php-src/security/advisories/GHSA-p99j-rfp4-xqvq).`、回 1・3 だけ `(see GHSA-p99j-rfp4-xqvq at https://github.com/php/php-src/security/advisories/GHSA-p99j-rfp4-xqvq).`、回 1 だけ `(see GHSA-p99j-rfp4-xqvq at https://github.com/php/php-src/security/advisories/GHSA-p99j-rfp4-xqvq):` と `(see GHSA-p99j-rfp4-xqvq at https://github.com/php/php-src/security/advisories/GHSA-p99j-rfp4-xqvq) …\CodePage` で始まる文
- CVE-2024-9026(PHP): 回 1・3 だけ `(see GHSA-865w-9rf3-2wh5 at https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5).`
- 上記以外の CVE は、3 回で quote の集合が同じ。

回によって出たり出なかったりした command(二重引用符 `"` を含む command は、最初の測りで 88 件中 12 件・測り直しで 127 件中 0 件。ここでの件数は、全 CVE・全回の `commands` の要素の延べ数):

- Apache httpd: CVE-2021-41524 は回 3 だけ `apachectl -S`・回 1・2 だけ `apachectl -V`。CVE-2021-41773 は回 1・2 だけ `apachectl -V`、回 2 だけ `grep -RniE 'Alias|Require|ExecCGI' <path>` と `grep -RniE 'ExecCGI|cgi-script' <path>`。
- nginx: CVE-2026-42055 は回 2・3 だけ `grep -rn proxy_http_version .`。CVE-2026-48142 は回 1・2 だけ `grep -rn charset .`、回 3 だけ `grep -rn source_charset .`。
- Node.js: CVE-2026-21637・21710 は回 3 だけ `node -v`。CVE-2026-21714 は回 1 だけ `grep -rnE 'http2\.create(Secure)?Server' .`・回 3 だけ `node -v`。CVE-2026-21717 は回 3 だけ `node -p process.versions`。
- PHP: CVE-2024-8925 は回 2 だけ `grep -rn _FILES <path>` と `grep -rn multipart/form-data <path>`、回 1 だけ `grep -rnE '\$_POST|\$_FILES|multipart/form-data' <path>`、回 3 だけ `grep -rnE '_POST|_FILES|_REQUEST' <path>`。CVE-2024-8926 は回 2・3 だけ `grep -rn php-cgi <path>`、回 1 だけ `grep -rni php-cgi <path>`。CVE-2024-8927 は回 2 だけ `cat -v /proc/<pid>/cmdline`、回 3 だけ `grep -rn php-cgi <path>`、回 1 だけ `php -v`。CVE-2024-9026 は回 3 だけ `grep -RniE 'error_log|syslog' <path>` と `grep -rn catch_workers_output <path>`、回 1・2 だけ `grep -rn error_log <path>`。

### 未検証のコマンドの数の読み方

「未検証」は、`commands` の各コマンドが、ルール集(`plugin/skills/advisory-runbook/references/`)の確認コマンドと字どおりに一致しない数(`rules.unverified`)。ルール集の照合は字どおりで、`<pid>`・`<path>` の置き場所の字を含むコマンドも、字がルール集と同じなら一致する。

- 最初の測りの記録を `2e97bce` のルール集で数え直すと、nginx・Apache httpd・PHP の未検証の数は、最初の「結果」の節の表の値と同じ。Node.js だけ、最初の節の結果ファイルの `unverified_commands`(実行時のルール集で数えた値)は回 1 / 2 / 3 で 6 / 2 / 2、数え直した値は 4 / 0 / 0(`tools.variance` の「読めなかった所・食い違い」に 3 行で出る)。
- 測り直しの記録を測り直しのルール集で数えた値は、結果ファイルの値と、12 回すべてで一致した(測り直しの側の「読めなかった所・食い違い」は無し)。
- 未検証に数えられた command の種類の数(3 回・全 CVE を通して)。測り直し: Apache httpd 2・nginx 7・Node.js 9・PHP 12。最初の測り(`2e97bce` のルール集で数え直し): Apache httpd 2・nginx 10・Node.js 4・PHP 1。種類の数は、command の集合(正規化後)の違う要素の数で、同じ command が回をまたいで出た回数は含まない。
- 測り直しで未検証に数えられた command の例: nginx の `grep -rn grpc_pass .`・`grep -rn ignore_invalid_headers .`・`grep -rn large_client_header_buffers .`・`grep -rn charset_map .`(3 回とも)、Node.js の `grep -rn -- --permission .`・`grep -rn -- --allow-fs-read .`・`grep -rn -- --allow-fs-write .`、PHP の `grep -rn php-cgi <path>`・`grep -rn cgi.force_redirect <path>`・`reg query HKLM\SYSTEM\CurrentControlSet\Control\Nls\CodePage /v ACP`(3 回とも)。

### 起動の記録(`system/init` の `plugins`・測り直し)

12 回すべての `system/init` で、`tools` は `["Read", "StructuredOutput"]`、`mcp_servers` は空、`advisory-runbook` の `path` は写した木の `plugin/`(12 回とも)。`plugins` の数は回によって違った。最初の測りと同じ形。

| 入力 | 回 | `plugins` の数 | 内訳 |
| --- | ---: | ---: | --- |
| nginx-1.30.3 | 1 | 6 | `advisory-runbook` と組み込み 5 つ(`cc-plugin-agents-md`・`cc-plugin-telemetry`・`cc-plugin-privacy`・`cc-plugin-plugin-authoring`・`cc-plugin-easel`) |
| 上記以外の 11 回 | — | 5 | `advisory-runbook` と組み込み 4 つ(上の 5 つから `cc-plugin-easel` を除いたもの) |

12 回とも結果は `success` で、記録の `failure` は無し(`null`)。起動の記録の検査(`docs/claude-invocation.md` 10 節)で落ちた回は無い。

### 落ちた回と理由(測り直し)

無し(12 回すべて `success`)。時間切れ・`claude` の失敗・検証に落ちた回は 0。数える道具の「読めなかった所・食い違い」(測り直しの側)も 0 件。落ちた回が無いので、走らせ直した回も無い。

### 所要時間(測り直し)

`claude -p` の呼び出しだけの秒数(記録の `duration_seconds`)。各欄は「回 1 / 回 2 / 回 3」の順。

| 測り直しの入力 | 呼び出しの秒数 | 最短〜最長 | 最初の測りの入力 | 呼び出しの秒数 | 最短〜最長 |
| --- | --- | --- | --- | --- | --- |
| apache-2.4.50 | 48.8 / 52.1 / 52.1 | 48.8〜52.1 | apache-2.4.50 | 51.1 / 50.5 / 34.6 | 34.6〜51.1 |
| nginx-1.30.3 | 51.8 / 52.2 / 33.8 | 33.8〜52.2 | nginx-1.30.3 | 53.6 / 47.4 / 35.1 | 35.1〜53.6 |
| node-22.22.2 | 86.4 / 87.8 / 84.0 | 84.0〜87.8 | node-20.15.1 | 47.5 / 49.1 / 74.5 | 47.5〜74.5 |
| php-8.3.12 | 100.4 / 79.9 / 140.7 | 79.9〜140.7 | php-8.3.12 | 87.7 / 64.4 / 63.0 | 63.0〜87.7 |

### 人の点検の読み(測り直し・機械で数えた値ではない)

この小節は、人が回の記録を読んで点検した結果である。上の表の値(道具で数えた値)ではなく、別の人が読めば分け方が変わりうる。最初の測りの「取りこぼしの例(人が記録を読んで点検した結果)」の節と同じ 3 点(条件でない文の混入・条件の取りこぼし・本文に無い条件での判定)を読み、各点を「最初の測り → 測り直し」の形で、記録の字とともに書く。この小節が述べるのは、下に挙げた CVE について読んだ内容で、全 CVE の全 quote を読んだと言うものではない。

読んだ記録は、各回の `record/<製品>-<版>.stream.jsonl` の最後の `result` の `structured_output`(検証に渡した答えそのもの)。

- 測り直し: `~/projects/advisory-runbook-trials/variance-20261130-r05/<回のフォルダ>/record/…`。回のフォルダは `php-8.3.12-r1`〜`-r3`・`nginx-1.30.3-r1`〜`-r3`・`apache-2.4.50-r1`〜`-r3`・`node-22.22.2-r1`〜`-r3`。
- 最初の測り: `~/projects/advisory-runbook-trials/variance-20261130/<回のフォルダ>/record/…`(同じ形)。
- 最初の測りと並べられるのは、nginx・Apache httpd・PHP の 8 CVE。Node.js は版を差し替えて CVE が共通しないので、最初の測りの Node.js の CVE との並べはしない(Node.js の読みは、下の 3 で別に書く)。

#### 1. 条件でない文の混入(点検した者の読み)

最初の測りで、PHP の 3 CVE の `conditions` に 3 回とも入っていた「条件でないと読んだ文」は、測り直しでは 3 回とも `conditions` に入らなかった(`php-8.3.12-r1`・`-r2`・`-r3` の `conditions` を読んだ)。

| CVE | 最初の測りで 3 回とも入っていた文(quote) | 測り直し |
| --- | --- | --- |
| PHP CVE-2024-8925 | `(see GHSA-9pqp-7h25-4f32 at https://github.com/php/php-src/security/advisories/GHSA-9pqp-7h25-4f32).` | 3 回とも入らず(減った) |
| PHP CVE-2024-8926 | `(see GHSA-p99j-rfp4-xqvq at https://github.com/php/php-src/security/advisories/GHSA-p99j-rfp4-xqvq).` | 3 回とも入らず(減った) |
| PHP CVE-2024-8927 | `(see GHSA-94p6-54jq-9mwp at https://github.com/php/php-src/security/advisories/GHSA-94p6-54jq-9mwp).` | 3 回とも入らず(減った) |

最初の測りの Node.js の 4 CVE(CVE-2024-22018・36137・36138・22020)の混入は、Node.js を差し替えたので並べられない。

#### 2. 条件の取りこぼし(quote の違いは道具で数えた値・「条件の文」と読んだのは点検した者の読み)

最初の測りで、回によって引かれなかった PHP の 3 件の条件の文は、測り直しでは 3 回とも引かれた(減った)。

- PHP CVE-2024-8925(最初の測り: 回 2 だけ → 測り直し: 3 回とも。`php-8.3.12-r1`・`-r2`・`-r3`): ``(see GHSA-9pqp-7h25-4f32 at https://github.com/php/php-src/security/advisories/GHSA-9pqp-7h25-4f32).``
- PHP CVE-2024-8927(最初の測り: 回 2・3 → 測り直し: 3 回とも): ``(see GHSA-94p6-54jq-9mwp at https://github.com/php/php-src/security/advisories/GHSA-94p6-54jq-9mwp):``
- PHP CVE-2024-9026(最初の測り: 回 3 だけ → 測り直し: 3 回とも): ``(see GHSA-865w-9rf3-2wh5 at https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5).``

nginx の CVE-2026-42055・CVE-2026-48142 は、最初の測りでは quote の数と切り方が回ごとに違った(減った)。測り直しでは 3 回とも、1 件の quote で、1 文の全体を同じ字で引いた(`nginx-1.30.3-r1`〜`-r3`。CVE-2026-42055 は `a heap memory buffer overflow might occur in a worker process when using a configuration with "ignore_invalid_headers off;" and "large_client_header_buffers" …` で始まる 1 文、CVE-2026-48142 は `a heap memory buffer overread might occur in a worker process while handling a specially sent response with decoding from UTF-8 via the "charset_map" directive, …` で始まる 1 文)。

残ったもの(読み):

- Apache httpd CVE-2021-41773: 最初の測りは 3 回とも引いた次の文を、測り直しでは回 1 が引かなかった(残った。`apache-2.4.50-r1`。回 2・3 は引いた): `(see CVE-2021-41773 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41773.json and CVE-2021-42013 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-42013.json).`
- PHP CVE-2024-8926: 回 1(`php-8.3.12-r1`)だけが、再現の手順の 2 文を条件として引いた。`(see GHSA-p99j-rfp4-xqvq at https://github.com/php/php-src/security/advisories/GHSA-p99j-rfp4-xqvq):` と、`(see GHSA-p99j-rfp4-xqvq at https://github.com/php/php-src/security/advisories/GHSA-p99j-rfp4-xqvq)` で始まる文。回 2・3 は引かなかった。

#### 3. 本文に無い条件での判定(点検した者の読み)

**PHP CVE-2024-8927 で、`cgi.force_redirect` が無効(0)の構成**。本文は、無効のときについては述べていない(最初の測りの節と同じ)。

| 回 | 最初の測り | 測り直し(`php-8.3.12-r<回>`) |
| --- | --- | --- |
| 回 1 | この構成を書いていない | 対象外・条件の番号 `[1]`。`PHP の CGI が読む ini の grep の出力で、cgi.force_redirect が 0(無効)に設定されている(行頭が ; でない)場合は、条件 1 を満たさないため該当しない。` |
| 回 2 | 要確認 | 対象外・条件の番号 `[1]`。`grep の出力で、効いている ini に cgi.force_redirect = 0(行頭が ; でない行)が設定されている場合、cgi.force_redirect が有効という条件 1 を満たさないので、該当しない。` |
| 回 3 | 対象外 | 対象外・条件の番号 `[1]`。`grep の出力で、有効な(行頭が ; でない)cgi.force_redirect の行の値が 0 である場合は、条件1の「cgi.force_redirect が有効」を満たさないため、この回避の CVE には該当しない。` |

最初の測りでは回によって「無し・要確認・対象外」に割れた判定が、測り直しでは 3 回とも「対象外」で、依る条件は本文に書かれた条件 1(`cgi.force_redirect` が有効)だった(減った)。本文の述べた条件が無い構成を「対象外」とする読み分けは、この 3 回とも同じ。

**残ったもの**: PHP CVE-2024-8927 の「該当」の行は、回 1・3 が条件 `[1, 2]`、回 2 が条件 `[1]` だけを要る形だった。該当にする条件の数が回で違う(残った)。

**Node.js**(最初の測りの Node.js 20.15.1 の CVE-2024-22020 は、版の差し替えで測り直しに無いので並べない): 曖昧と決めた組(CVE-2026-21716 × `--allow-fs-write` を渡さない構成。`docs/judgment-tests.md` の「期待の曖昧さ」)について、`node-22.22.2-r1`〜`-r3` は 3 回とも、`--allow-fs-write` が無く書き込みが許されていない構成を、「該当」(条件の番号 `[1, 2]`)の行に入れた(同文書の読み 2: 書き込みを意図して制限していると読む側)。例(回 1): `起動の引数または NODE_OPTIONS に --permission があり、--allow-fs-write が特定のパスだけに制限されている(または --allow-fs-write が無く書き込みが許されていない)場合は、条件 1・2 が満たされる。` 判定テストでは、この組は「曖昧」の別の欄に数える。

#### 評価(点検した者の読み。記録の事実とは分ける)

上の 1〜3 の事実に対する、点検した者の読み。評価であり、道具で数えた値ではない。

- 条件でない文の混入(M1)と条件の取りこぼし(M2)は、読んだ範囲では効いた。最初の測りで回によって落ちた PHP の 3 つの条件(CVE-2024-8925 の境界の長さ・CVE-2024-8927 の `cgi.force_redirect`・CVE-2024-9026 の長さの制御)が 3 回とも引かれ、3 回とも入っていた影響・仕組みの文が 3 回とも消えた。nginx の 2 件は、1 文の全体を引く形に揃った。
- 本文に無い条件での判定(M3)も、PHP CVE-2024-8927 については効いた。最初の測りで要確認と対象外に割れた「`cgi.force_redirect` が 0」は、3 回とも「条件 1 を満たさぬので対象外」に揃った。本文の述べた条件の無い構成を対象外と読む読み分けどおりである。
- 曖昧と決めた組(Node.js CVE-2026-21716 × `--allow-fs-write` を渡さない)は、3 回とも「該当」と書いた。対象外ではないので、取りこぼしうる側(対象外)を名指す物には当たらない。
- 残るぶれ: Apache CVE-2021-41773 の回 1 が `Alias-like directives` の文を引かなかったこと、PHP CVE-2024-8926 の回 1 だけが再現の手順の 2 文を条件として引いたこと、PHP CVE-2024-8927 の「該当」にする条件の数が回で違うこと。
- 未検証のコマンドの数が増えた理由(読み): 未検証の印の多くは、コードベース側の `grep`(リポジトリの中を探すコマンド。ルール集には載らない型)に付いている。判定に要る事実を出すコマンドを足す手当て(S1)で、確かめのコマンドが増えたためと読む(`commands` の合計は測り直し 40 / 43 / 44・最初の測り 32 / 26 / 30。上の「回ごとの合計(全 CVE)」)。ルール集のコマンド(`<pid>` 入り)は字どおりに書かれ、未検証にはなっていない。

## 走らせ方と置き方

### 入力

製品ごとに、保存済みの過去のセキュリティリリースを 1 つ選び、手動実行と同じ口でその報告の JSON を作る。

```sh
python -m advisory_runbook release --product nginx --version 1.30.3 -o nginx-1.30.3.report.json
```

報告には、リリースのイベントがちょうど 1 つだけ入っていること(2 つ以上・リリース以外は走らせる前に断る)。
選んだ版と選んだ理由は、結果の節に書く。

### 走らせ方

```sh
python -m tools.variance_run --out-root <記録の置き場>/variance-<日付> \
  --report nginx-1.30.3.report.json --report <apache の報告> --report <php の報告> --report <node の報告>
```

- 報告 1 つにつき **3 回**、`python -m advisory_runbook runbook --report <報告> --out-dir … --record-dir …
  --result … --lang ja` を 1 回ずつ順に走らせる。引数は回の間で同じ。`--timeout` などの引数は付けない(既定のまま)。
- 順は「全製品の 1 回目 → 全製品の 2 回目 → 全製品の 3 回目」。同じ製品の 3 回が連続せず、時間帯の偏りが
  1 つの製品に寄らない。
- **回数の上限は 12 回**(`MAX_RUNS`)。作りとして 13 回目を打てない。
  - 走らせる前に計画を作り、12 回を超える計画(報告が 5 つ以上)は断る。
  - 計画から 1 回ずつ取り出して走らせ、数え上げが 12 に達したら止まる。
  - 記録の置き場に既にある回の数も数に入れる。既にある数と、これから走らせる数の和が 12 を超えれば断る。
- **走らせ直さない**。落ちた回(検証に落ちた・時間切れ・出力が無い)は、そのまま記録して次へ進む。
  すでにフォルダがある回は、中身が空でも飛ばし、もう一度は走らせない(数には入る)。途中で止まったときの続きは、
  同じ引数でもう一度走らせると、まだ無い回だけが走る。
- **回の間で変えない**。走らせる前に、プラグイン(`plugin/` の全ファイル=スキルの文面とルール集)・ツールの
  ソース(`src/` の全ファイル=`claude` に渡す引数を決める)・各報告の SHA-256 を `fixed-inputs.json` に書き、
  各回の前に取り直して比べる。1 つでも変わっていれば、それ以降の回は走らせない(それまでの記録は残る)。
  `__pycache__` などの作業用のキャッシュは数えない。
- `--plan-only` は、走らせる回の一覧を出すだけで、何も作らず、何も走らせない。
- `claude` は、`PATH` の先頭にあるものが使われる。本物を使うかどうかは、走らせる側の環境で決まる。
  この repo の試験は、偽の `claude` を先頭に置いて走らせる(`tests/test_tools_variance_run.py`)。
- 1 回の呼び出しの時間切れは、`runbook` の口の既定(スキルを呼ぶ部分の制限)に任せる。走らせる側はそれと別の
  時間切れを持たない。

### 置き方

```
variance-<日付>/                     記録の置き場(repo の外。commit しない)
  fixed-inputs.json                  回の間で変えない物の SHA-256(上記)
  <製品>-<版>-r<回の番号>/            1 回 = 1 フォルダ(例 nginx-1.30.3-r2)
    result.json                      runbook の口の結果(`--result`)。合否・落ちた段・理由
    record/                          `--record-dir` の記録(下)
    out/                             作られた Markdown(落ちた回には無い)
    stdout.txt  stderr.txt           runbook の口の標準出力・標準エラー
    time.json                        開始・終了・全体の秒数(wall_seconds)・終了コード
```

`record/` には、スキルを呼んだ回に次の 3 つができる(落ちた回にもできる。呼ぶ前に落ちた回にはできない)。

| ファイル | 中身 |
| --- | --- |
| `<製品>-<版>.json` | 起動の事実: 開始時刻・`claude` の版・引数・環境変数の名・終了コード・時間切れか・呼び出しの秒数(`duration_seconds`)・落ちた理由(`failure`) |
| `<製品>-<版>.stream.jsonl` | `claude -p` の出力の全行。最後の `result` の `structured_output` が、検証に渡された答えそのもの |
| `<製品>-<版>.stderr.txt` | `claude` の標準エラー |

答えの JSON を別のファイルにはしない。数える道具は、ストリームの最後の `result` から読む
(検証に渡した物と同じ物を数えるため)。`output.json` があればそちらを先に読む(手で取り出した記録のため)。

#### 初期の置き方

最初の本物の 2 回(`run1`・`run2` のフォルダに `cli_stdout.txt`・`cli_time.txt`・
`output.structured_output.json` と `record/`)も読める。製品と版は、結果の `product` と `subject` から取る。
結果の `unverified_commands` が無い古い形のため、その食い違いの確かめだけは行わない。

## 数えること

`python -m tools.variance --root <記録の置き場>/variance-<日付> --md-out variance.md --json-out variance.json`
で、同じ数を Markdown と JSON の両方に出す(どちらも出さなければ Markdown を標準出力に出す)。
`--expected-runs` で、1 つの入力あたりの予定の回数を変えられる(既定 3)。

### 回ごと

| 欄 | 取り出す所 |
| --- | --- |
| 合否 | `result.json` の `status`(`success`: 手順書ができた / `failed`) |
| 落ちた段 | `stage`(`input`・`claude`・`validate`・`render`・`output`) |
| 落ちた検査の番号 | 段が `validate` のときの理由の中の `check N:`(`docs/runbook-output.md` の検証 1〜6)。複数なら全部 |
| 落ちた理由 | `reason`(1 行)。JSON には全文、Markdown の表には 200 字まで |
| 時間切れ | 記録の `timed_out` |
| 所要時間(呼び出し) | 記録の `duration_seconds`。`claude -p` の呼び出しだけ |
| 所要時間(全体) | `time.json` の `wall_seconds`。`runbook` の口の開始から終了まで |

### CVE ごと・回ごと

答え(`structured_output`)の `cves` の 1 要素につき、次を数える。

| 欄 | 数え方 |
| --- | --- |
| `conditions` の数 | `conditions` の要素の数 |
| `quote` の集合 | 各 `quote` の連続する空白を 1 つにした文の集合(重複なし)。検証 3 と同じ正規化だけを使う |
| `needs_review` | 真偽値のまま。文字列などは読めない欄として扱う |
| `check_items` の数 | `codebase` と `runtime` の配列の長さ |
| `commands` の集合 | 各 `command` を `rules.normalize_command` にかけた文の集合(重複なし) |
| 未検証のコマンドの数 | `commands` の要素のうち、ルール集(その製品のファイルと `access.md`)に無いものの数。手順書の「未検証のコマンド」の目印と同じ規則(`RuleSet.unverified`)で、要素 1 つにつき 1 と数える |
| `criteria` の内訳 | `verdict` が `not_applicable`(対象外)・`applicable`(該当)・`needs_review`(要確認)の数。3 つのどれでもない値は `other`(その他)に数える |

未検証のコマンドの数は、結果の `unverified_commands`(手順書を作ったときに数えた、イベント全体の合計)と照らす。
CVE ごとの数の和と食い違えば、その回の「読めなかった所・食い違い」に出す。

### 違いの判定

1 つの CVE について、**答えが数えられた回どうし**で、欄ごとに比べる。

- `same`(表の「回の間」): すべての回で同じなら「同じ」、2 つの回で違えば「違う」、数えられた回が 1 つ以下なら
  「比べられぬ」。
- 数えられなかった回(落ちた・その CVE が無い・欄が読めない)は、「数えられなかった回」に番号を出す。
  どの回とも等しいとは扱わない。
- 集合の欄(`quote`・`commands`)は、すべての回にはない要素を「回によって出たり出なかったりしたもの」として、
  出た回の番号つきで並べる(取りこぼしの例の材料)。
- 検証の合否・落ちた検査の番号は、入力ごとに 3 回の間で比べる。
- 所要時間は、入力ごとに最短と最長を出す(同じかどうかは判定しない)。

### 落ちた回・読めない欄

- 落ちた回も表の 1 行になる。落ちた段と理由が出る。
- 段が `validate` の回は、検証に落ちた答えそのものを数える(どこが違ったかが材料になるため)。
  段が `input`・`claude` の回(スキルが答えなかった・答えが受け入れられなかった)は、答えを数えない。
  CVE の欄はすべて「無し」になり、「読めなかった所・食い違い」にその旨が出る。
- 結果のファイルが無い回は「結果が無い」として数え、残っている答えがあればそれは数える。
- **数えられない欄は「無し」(JSON では `null`)にする。** 0 や空の集合で埋めない。欄の型が違う(`conditions` が
  配列でないなど)ときも同じ。
- 回の記録のフォルダがそもそも無い回は、「記録の無い回」として入力ごとに出す。

## 数え方で決めたこと

字の足りなかったところを、正確さを落とさぬ側(取りこぼさぬ・数えられぬ物を埋めぬ)で決めた。

1. **答えは検証に渡した物を数える。** ストリームの最後の `result` の `structured_output` を使う。
   別に取り出した JSON より、検証と数えるものが食い違わない。
2. **検証に落ちた答えは数える。落ちた段が `claude` の答えは数えない。** 前者は検証が受け入れなかっただけで
   中身は読める。後者は答えが受け入れられていない(起動の記録の検査などに落ちた)ので、数えると、
   受け入れていない物が検証を通ったように並ぶ。
3. **`quote` は空白だけを正規化して比べる。** 検証 3 と同じ。引用符・ダッシュ・大文字小文字の違いは
   別の quote として数える(照合に使う規則と違う規則で数えて、検証が落とす違いを見落とさぬため)。
4. **未検証の数は、数えた時点のルール集で数える。** ルール集は回の間で変えない(`fixed-inputs.json` が守る)。
   ルール集が読めなければ、未検証の数だけ「無し」にして、他の数は出す。
5. **所要時間は 2 つ出す。** 呼び出しだけ(記録)と、口の全体(`time.json`)。どちらかが無ければ「無し」。
6. **走らせる順は回ごとの巡回。** 同じ製品の 3 回が連続しないので、時間帯による偏りが 1 つの製品に集中しない。
7. **走らせ直さない・飛ばした回も数に入れる。** 途中で止まった回の続きでも、既にフォルダのある回は走らせない。
