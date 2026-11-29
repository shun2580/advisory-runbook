# 手順書のぶれの検証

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
