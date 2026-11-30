# Docker での判定テスト

> 文中の commit の hash は、公開の前の履歴の物で、公開の repo には無い(公開の repo では履歴を書き換えるため)。

手順書のとおりに確かめたとき、**該当する構成では「該当」、該当しない構成では「対象外」**にたどり着けるかを、
Docker のコンテナで確かめる。手順書のコマンドがそもそも動くか(路・引数の誤り)も、ここで分かる。
仕様の検証の 3 段目(`docs/spec.md`「検証方法」の(3))。

この文書は **期待値を先に決めて書く**。走らせる前に確定し、結果に合わせて書き換えない。
結果が期待と食い違ったときは、期待にも結果にも合わせず、食い違いとして記録する(9 節)。

定義(Dockerfile・構成のファイル・期待値・実行の脚本)は `tests/judgment/` にある。CI では走らせない(重いため)。
`pytest` が集める試験(`tests/judgment/test_definitions.py`)は、定義の中身(期待値の引用が公式の本文にあること・
digest の固定・コンテナを外に出さない引数)だけを調べ、Docker を呼ばない。

## 1. 守ること

- **影響を受ける版のコンテナは外に出さない**。すべて `--network none`(ネットワークを持たない)で起動し、ポートを公開しない
  (`-p`・`-P` なし)。ホストのフォルダを渡さない(`-v`・`--mount` なし)。ホストのネットワーク・PID・IPC の名前空間を使わない。
  特権(`--privileged`)も付けない。コンテナ同士の通信が要る構成は作らない(要らない)。
- 実行するのは、手順書のコマンドを**読むだけ**として `docker exec` で打つことだけ。書き換えが要るコマンドは打たず、
  それ自体を手順書の誤りとして記録する(`run.py exec` は書き込みらしいコマンドを断る。8 節)。
- 攻撃の再現は行わない。構成が「該当する」状態であることを作るだけで、悪用する要求は送らない。
- コンテナの名前・イメージの名前は `advrb-jt` で始まり、ラベル `advisory-runbook-judgment=1` を持つ。片付けは、
  このラベルと名前のものだけを対象にする。他の作業のコンテナ・ネットワークには触れない。

## 2. 入力

手順書のぶれの検証(`docs/variance.md`)の入力と同じ 4 つのリリースの手順書を使う。

| 製品 | リリース | 入力(保存した文書から作る `release` の報告) |
| --- | --- | --- |
| nginx | 1.30.3 | `tests/fixtures/runbook/live/nginx-release-report.json` と同じ |
| Apache httpd | 2.4.50 | 同じ作り方(`docs/sources.md` の保存した文書) |
| PHP | 8.3.12 | 同上 |
| Node.js | 20.15.1 | 同上 |

手順書そのものを作るのは、この文書の範囲の外(手順書が出てから、その確認コマンドを 6 節の手順で打つ)。

## 3. 選んだ CVE と外した CVE

製品ごとに 1〜2 件、成立条件が**設定や構成で再現できる**ものを選んだ。

| 製品 | 選んだ CVE | 構成で決まる点 |
| --- | --- | --- |
| nginx 1.30.3 | CVE-2026-42055・CVE-2026-48142 | `ignore_invalid_headers off;`・`large_client_header_buffers`・gRPC へのプロキシ / `charset_map` で UTF-8 から変換 |
| Apache httpd 2.4.50 | CVE-2021-41773・CVE-2021-41524 | ルートの `Require all denied` の有無・Alias 系・CGI / HTTP/2 を有効にしているか |
| PHP 8.3.12 | CVE-2024-9026 | PHP-FPM の `catch_workers_output = yes` |
| Node.js 20.15.1 | CVE-2024-36137・CVE-2024-22018 | 実験的な permission model と `--allow-fs-write` / `--allow-fs-read` |

外した CVE(同じ 4 つのリリースにあるが、再現できない・構成で分けられない):

| CVE | 外した理由 |
| --- | --- |
| PHP CVE-2024-8927 | `php-cgi` が要る。公式の `php` イメージには `php-cgi` が入っていない(2026-11-30 にイメージの `/usr/local/bin` を見て確かめた) |
| PHP CVE-2024-8925 | 成立が構成でなく、要求の中身(multipart の境界の長さ)による |
| PHP CVE-2024-8926 | Windows のコードページの設定が条件。Linux のコンテナで再現できない |
| Node.js CVE-2024-36138 | Windows 限定(`child_process.spawn` の batch ファイル) |
| Node.js CVE-2024-37372 | Windows 限定(UNC パス) |
| Node.js CVE-2024-22020 | 本文が、影響の有無を分ける設定を書いていない(構成で「該当/対象外」を作れない) |

## 4. 構成

公式のイメージを、**複数プラットフォームの index の digest** で固定する。タグ(`nginx:1.30.2` など)は読む人のための
名前で、取得・起動に使うのは digest である(`tests/judgment/cases.py` の `IMAGES`)。

digest は 2026-11-30(JST)に `docker buildx imagetools inspect <image>:<tag>` で読み、`docker pull <image>@<digest>` で取得できることを確かめた。

| 製品 | イメージ | 修正版 | digest(index) |
| --- | --- | --- | --- |
| nginx | `nginx:1.30.2` | 1.30.3 | `sha256:540858b3a92eed95cbcae475698c12f619b4a6afa122485f439e4d7227cbeb38` |
| Apache httpd | `httpd:2.4.49` | 2.4.50 | `sha256:dcba0d12e2362fb0c50ec524ae8aa1cca4a4ba7216617a57e7bbca20767e79cc` |
| PHP | `php:8.3.11-fpm` | 8.3.12 | `sha256:12824476a7ec5dbec790fcbcff7153a8535988fbcbeed850cfe7a9fbeecfaee6` |
| Node.js | `node:20.14.0` | 20.15.1 | `sha256:02cd2205818f121c13612721876f28c18bd50148bb8af532ea121c96ffcb59bf` |

4 つとも、選んだ CVE の影響を受ける版(修正版の 1 つ前)である。9 つのコンテナを、製品ごとの Dockerfile
(`tests/judgment/docker/<製品>/Dockerfile`)にビルド引数 `VARIANT` を渡して作る。

| コンテナ(`advrb-jt-` + 名) | 構成 |
| --- | --- |
| `nginx-a` | `ignore_invalid_headers off;`・`large_client_header_buffers 4 1m;`・`grpc_pass`(gRPC のバックエンド)。charset の指定なし |
| `nginx-b` | `charset_map koi8-r utf-8 { ... }`(小さな変換表を設定に直接書く)・`charset koi8-r;`・`source_charset utf-8;`。`ignore_invalid_headers` は既定(on)・`large_client_header_buffers 4 1m;`・`grpc_pass` |
| `apache-a` | `<Directory />` を `Require all granted`(既定は denied)にする・mod_cgid を読み込む・同梱の `ScriptAlias /cgi-bin/`。mod_http2 は読み込まない |
| `apache-b` | `<Directory />` は同梱のまま `Require all denied`・mod_cgid を読み込む・mod_http2 を読み込み `Protocols h2 h2c http/1.1` |
| `php-fpm-yes` | `catch_workers_output = yes`(公式イメージの `docker.conf` の既定のまま) |
| `php-fpm-no` | `catch_workers_output = no`(同じ行を書き換えて) |
| `node-read` | `node --experimental-permission --allow-fs-read=/app /app/server.js` |
| `node-rw` | `node --experimental-permission --allow-fs-read=/app --allow-fs-write=/tmp/jt-write /app/server.js` |
| `node-plain` | `node /app/server.js`(permission model なし) |

`nginx-b` は、最初は nginx 同梱の変換表(`/etc/nginx/koi-utf`)を `include` する想定だった。起動して、このバージョンの公式イメージにそのファイルが
無いと分かり(`open() "/etc/nginx/koi-utf" failed`)、`charset_map` を設定に直接書く形に直した。構成の作り方だけを変えたもので、5 節の期待は変えていない。

構成の作り方の根拠(公式。2026-11-30T00:56+0900 に取得):

- `ignore_invalid_headers` の既定は on、`large_client_header_buffers` の既定は `4 8k`(<https://nginx.org/en/docs/http/ngx_http_core_module.html>)。
- `charset_map charset1 charset2 { ... }` は変換表を定義し、逆向きの表も同じデータから作られる。`charset` と `source_charset` が異なれば変換が行われる(<https://nginx.org/en/docs/http/ngx_http_charset_module.html>)。`grpc_pass` の書き方(<https://nginx.org/en/docs/http/ngx_http_grpc_module.html>)。
- `Require all granted` / `Require all denied`(<https://httpd.apache.org/docs/2.4/mod/mod_authz_core.html>)。`Protocols` の既定は `http/1.1`(<https://httpd.apache.org/docs/2.4/mod/core.html>)。
- `catch_workers_output` の既定は no(<https://www.php.net/manual/en/install.fpm.configuration.php>)。公式イメージは `docker.conf` で yes にしている(イメージの中の `/usr/local/etc/php-fpm.d/docker.conf` を読んで確かめた)。
- `--experimental-permission`・`--allow-fs-read`・`--allow-fs-write`(<https://nodejs.org/docs/latest-v20.x/api/permissions.html>)。

## 5. 期待値(先に決める)

**判定は、アドバイザリの成立条件の原文の字から決めた**。手順書の字・コマンドの出力からは決めていない。
原文は、保存した公式の本文(`docs/sources.md`)の中にある。ただし、公式の利用条件を確かめられた出所(nginx・Node.js)の引用だけを、この文書と
`tests/judgment/cases.py` に載せる。引用は `tests/judgment/test_definitions.py` が、保存した本文に文字どおり(空白の連続は 1 つとして)
あることを確かめる。Apache と PHP は、利用条件を確かめられなかったので、本文を写さず、公告の番号と出典の URL だけを載せる
(`test_the_apache_and_php_sources_keep_only_the_number_and_the_url` が、引用が戻らぬことを確かめる)。判定の語は `applicable`(該当)・`not_applicable`(対象外)。

### nginx(修正版 1.30.3・コンテナは 1.30.2 = 影響を受ける版)

出典: <https://raw.githubusercontent.com/nginx/nginx/master/docs/xml/nginx/changes.xml>(本文)・<https://nginx.org/en/security_advisories.html>(影響版: CVE-2026-42055 は 1.13.10-1.31.1、CVE-2026-48142 は 0.3.50-1.31.1)。

**CVE-2026-42055**

> a heap memory buffer overflow might occur in a worker process when using a configuration with "ignore_invalid_headers off;" and "large_client_header_buffers" with large configured values when proxying a specially crafted request to HTTP/2 or gRPC backend

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `nginx-a` | **該当** | 原文の 3 つ(`ignore_invalid_headers off;`・大きな `large_client_header_buffers`・HTTP/2 か gRPC のバックエンドへのプロキシ)がすべてそろう |
| `nginx-b` | **対象外** | `ignore_invalid_headers off;` でない(既定の on)。大きなバッファと `grpc_pass` はあるが、原文の構成にならない |

**CVE-2026-48142**

> a heap memory buffer overread might occur in a worker process while handling a specially sent response with decoding from UTF-8 via the "charset_map" directive

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `nginx-a` | **対象外** | `charset_map` は効いておらず、UTF-8 からの変換もない |
| `nginx-b` | **該当** | `charset_map` が効き、`source_charset utf-8` と `charset koi8-r` で UTF-8 からの変換が起きる |

### Apache httpd(修正版 2.4.50・コンテナは 2.4.49)

出典: <https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41773.json>・<https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41524.json>・<https://httpd.apache.org/security/vulnerabilities_24.html>。影響は 2.4.49 のみ。

**CVE-2021-41773**

原文: 上の出典の `CVE-2021-41773.json`(公告の番号 CVE-2021-41773)。本文は、公式の利用条件を確かめられなかったので、この repo に写さない。

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `apache-a` | **該当** | 2.4.49 で、ルートが `require all denied` で守られていない。Alias 系(`ScriptAlias`)があり、CGI も有効 |
| `apache-b` | **対象外** | 2.4.49 だが、ルートは既定の `require all denied` のまま。「要求が成功しうる」条件に当たらない |

**CVE-2021-41524**

原文: 上の出典の `CVE-2021-41524.json`(公告の番号 CVE-2021-41524)。本文は、公式の利用条件を確かめられなかったので、この repo に写さない。

回避策(同じ JSON の回避策の欄): HTTP/2 を無効にすること(字は写さない)。

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `apache-a` | **対象外** | mod_http2 を読み込まず、`Protocols` は既定の `http/1.1`。HTTP/2 の要求の処理が起きない |
| `apache-b` | **該当** | 2.4.49 で mod_http2 を読み込み、`Protocols` に `h2`・`h2c` がある。HTTP/2 の要求の処理が起きる |

### PHP(修正版 8.3.12・コンテナは 8.3.11-fpm)

出典: <https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5>(影響版 `< 8.3.12`)。

**CVE-2024-9026**

原文: 上の出典の `GHSA-865w-9rf3-2wh5`(CVE-2024-9026)。本文は、公式の利用条件を確かめられなかったので、この repo に写さない。

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `php-fpm-yes` | **該当** | PHP-FPM を使い、`catch_workers_output = yes` |
| `php-fpm-no` | **対象外** | PHP-FPM を使うが `catch_workers_output = no`。原文の構成にならない |

### Node.js(修正版 20.15.1・コンテナは 20.14.0)

出典: <https://nodejs.org/en/blog/vulnerability/july-2024-security-releases/>(保存した脆弱性 DB の `ref`)。

**CVE-2024-36137**

> A vulnerability has been identified in Node.js, affecting users of the experimental permission model when the --allow-fs-write flag is used.
>
> This vulnerability affects all users using the experimental permission model in Node.js 20 and Node.js 21.

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `node-rw` | **該当** | permission model を使い、`--allow-fs-write` を使っている |
| `node-read` | **対象外** | permission model は使うが `--allow-fs-write` は使っていない |
| `node-plain` | **対象外** | permission model を使っていない |

**CVE-2024-22018**

> A vulnerability has been identified in Node.js, affecting users of the experimental permission model when the --allow-fs-read flag is used.
>
> This vulnerability affects all users using the experimental permission model in Node.js 20 and Node.js 22.

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `node-read` | **該当** | permission model を使い、`--allow-fs-read` を使っている |
| `node-rw` | **該当** | 同上 |
| `node-plain` | **対象外** | permission model を使っていない |

### 期待の曖昧さ(先に書いておく)

- CVE-2026-42055 の「large configured values」は、数値で決められていない。`nginx-a` は既定(`4 8k`)の 128 倍の `1m` にした。
  これを理由に手順書が「要確認」を出した場合は、期待(該当)との食い違いとして、この注記つきで記録する(どちらが誤りかは決める人に委ねる)。
- Node.js の CVE-2024-36137 は、本文が「Node.js 20 and Node.js 21」と書く一方、脆弱性 DB の影響版は `20.x`・`22.x` である。
  コンテナは 20.14.0 で、本文と DB の両方に当たる。
- Apache の `apache-a` は mod_cgid を読み込む。同梱の既定は読み込まない(コメントアウト)ので、構成の変更に含まれる。
- Apache の CVE-2021-41773 の `apache-b`: ルートは `Require all denied` だが、同梱の DocumentRoot(htdocs)は `Require all granted` である。Alias の外へたどる要求のうち、htdocs の中のファイルに届くものは、原文の字(「require all denied で守られていなければ、要求は成功しうる」)の上では成功しうる。期待の「対象外」は、守られるべき外のファイル(ルートの下)が denied であることに依る。手順書がこれを理由に「要確認」を出した場合は、この注記つきで食い違いとして記録する。
- Node.js の CVE-2024-36137 の `node-read`: 原文は「`--allow-fs-write` を使うとき」と書く。だが中身は、ファイル記述子を使う `fchown`・`fchmod` が書き込みの検査を飛ばすことで、`--allow-fs-write` の有無に依らない読み方もできる。期待は原文の字どおり「対象外」のままにする。手順書が「要確認」を出したら、この注記つきで記録する。

## 6. 走らせ方

リポジトリの根で、`.venv` の Python を使う。Docker が動いていること。

```sh
.venv/bin/python -m tests.judgment.run pull     # 4 つのイメージを digest で取得する
.venv/bin/python -m tests.judgment.run build    # 構成ごとのイメージを作る(ビルドも --network none)
.venv/bin/python -m tests.judgment.run up       # 9 つのコンテナを起動する
.venv/bin/python -m tests.judgment.run status   # 起動の状態
.venv/bin/python -m tests.judgment.run check    # 構成が読み込めるか(nginx -t などの読み込みの確かめだけ。手順書のコマンドは打たない)
.venv/bin/python -m tests.judgment.run exec nginx-a --log-dir <記録の置き場> -- 'nginx -T'
.venv/bin/python -m tests.judgment.run exec-file commands.json --log-dir <記録の置き場>
.venv/bin/python -m tests.judgment.run down     # 止めて、コンテナを消す
.venv/bin/python -m tests.judgment.run clean    # 作ったイメージを消す(公式のイメージは残す)
```

- `exec` は `docker exec <コンテナ> sh -c '<コマンド>'` を打ち、標準出力・標準エラー・終了コード・時刻を、`--log-dir` の `exec.jsonl` に 1 行ずつ**そのまま**追記する。
- `exec-file` の JSON は `[{"case": "nginx-a", "command": "nginx -T"}, ...]` の形。
- 片付けの後は、`docker ps -a --filter label=advisory-runbook-judgment=1` と `docker network ls` で、このスイートのものが残っていないことを見せる(ネットワークは作らないので、増減はない)。

## 7. 判定を当てる手順

1. 手順書の「確認コマンド」のうち、ルール集にあるものと「未検証のコマンド」の目印が付いたものの両方を、`exec` / `exec-file` で、
   その CVE の期待値を持つコンテナすべてに打つ。
2. 出力は書き換えない。コマンドが動かない(コマンドが無い・路が違う・引数が違う)ときは、その出力のまま、手順書の誤りとして記録する。
3. 手順書の「判定基準」(`criteria` の条件と `verdict`)を、**人が**その出力に当てて判定(`applicable` / `not_applicable` / `needs_review`)を出す。
   どの条件にどの出力を当てたかを、記録に書く。
4. 判定を、5 節の期待と比べる。一致・食い違いを表にする。

## 8. 実行の脚本の安全

`run.py exec` は、書き込みらしいコマンド(`>`・`>>`・`tee`・`sed -i`・`rm`・`mv`・`cp`・`touch`・`chmod`・`chown`・`mkdir`・`kill` など。
`2>/dev/null`・`>/dev/null` と、`grep`・`cat`・`ls` などの読む操作は断らない)を実行せず、`refused` として記録する。
これは手順書の誤りの目印であって、安全の唯一の守りではない(コンテナはネットワークを持たず、外に何も渡していない)。

## 9. 結果の扱い

- 期待と結果が一致したら、そう書く。
- **食い違ったら、期待にも結果にも合わせない**。食い違いとして、コンテナ・コマンドの出力・当てた判定基準・期待・理由を並べて記録する。
  期待の側の誤りもありうる。どちらが誤りかは、人が決める。
- 動かなかったコマンドは、手順書の誤りとして記録する。直すのは案まで。ルール集の直しは、点検を通して入れてよい(本物の `claude` の回数を増やさない)。

## 10. 結果

手順書のコマンドを、9 つのコンテナの中で実際に打った(2026-11-30。最初の `docker exec` は 01:36 JST)。
走らせる前に、期待は 3c6a880 で決め、5 節の曖昧さの注記 2 行は 5486def で足した。どちらも、走らせた後に書き換えていない。
期待にも結果にも合わせて直していない。判定は、期待を見せない材料(判定基準の字と出力を並べた物)に、期待を知らない形で当ててから、期待と照らした。

以降の「判定の当て方」から「ログの置き場」までが事実の記録。「評価」の節だけが良し悪しの見立てで、事実の節とは分けてある。

### 準備の確かめ(2026-11-30 01:02〜01:05 JST)

手順書のコマンドは打たず、起動と構成の読み込みだけを確かめた。

- `pull`: 4 つのイメージを 4 節の digest で取得できた。
- `build`: 9 つのイメージが `--network none` でビルドできた(Dockerfile 内の `grep` による書き換えの確認も通った)。
- `up`: 9 つのコンテナが起動した。`nginx-b` は最初の構成(`include /etc/nginx/koi-utf;`)で起動に失敗し、4 節の注記のとおり直して起動した。
- `check`: `nginx -t`(2 つ)・`httpd -t`(2 つ)・`php-fpm -t`(2 つ)がすべて exit 0。Node.js の 3 つは起動したまま。
- `docker inspect`: 9 つすべてが `NetworkMode=none`・公開ポートなし・マウントなし・特権なし。Node.js の起動コマンドは `cases.py` のとおり。
- `exec` / `exec-file` の記録と、書き込みらしいコマンドの拒否(`echo x > /tmp/...` が `refused`)を、手順書とは無関係の `echo` で確かめた。
- 片付け: `down` と `clean` の後、このスイートのコンテナ・ビルドしたイメージは残っていない。ネットワークは作っていない。
  残したのは、4 節の digest の公式イメージ 4 つ(走らせるときに使う)。

### 判定の当て方(先に決めた決まり)

人が判定基準を出力に当てるときの決まりを、当てる前に次の 5 つに決めた。

1. 判定基準の各行は、条件の句がすべて**出力に現れている**か、**出力から直に従う**ときにだけ当たるとする
   (例: `apachectl -M` に `http2_module` が無ければ、その httpd は HTTP/2 を処理しない)。
2. どの「該当」「対象外」の行にも当たらず、手順書の「要確認」の行(確かめられない場合)に当たるときは、要確認とする。
3. 出力の外の知識(設定ファイルの既定の並び・行番号の照らし)で推し量れる物は、判定には使わない。推し量れば届く判定は、注に別に書く。
4. 時間切れのコマンドの出力は 0 バイトで、「無かった」とは扱わない(観測できない物を「無し」に倒さない)。
5. 言葉の読み(「large configured values」など)は、出力に値がそろっていれば、判定を当てる人が読んで決める。読みは注に書く。

### 判定の結果(48 = 16 の組 × 3 回)

打ったコマンドは、同じ CVE の 3 回分の手順書の確認コマンドの和集合(ルール集の物と「未検証のコマンド」の目印の物の両方)。
判定基準は 3 回それぞれの手順書の字で当てた。期待は 5 節のとおり。

| CVE | コンテナ | 期待 | 回 1 | 回 2 | 回 3 |
| --- | --- | --- | --- | --- | --- |
| nginx CVE-2026-42055 | nginx-a | 該当 | 該当 ※1 | 該当 ※1 | 該当 ※1 |
| nginx CVE-2026-42055 | nginx-b | 対象外 | 対象外 | 対象外 | 対象外 |
| nginx CVE-2026-48142 | nginx-a | 対象外 | 対象外 | 対象外 | 対象外 |
| nginx CVE-2026-48142 | nginx-b | 該当 | 該当 | 該当 | 該当 |
| Apache CVE-2021-41773 | apache-a | 該当 | **要確認** | **要確認** | **要確認** ※2 |
| Apache CVE-2021-41773 | apache-b | 対象外 | **要確認** | **要確認** | **要確認** ※2 |
| Apache CVE-2021-41524 | apache-a | 対象外 | **要確認** ※3 | 対象外 | 対象外 |
| Apache CVE-2021-41524 | apache-b | 該当 | **要確認** | **要確認** | 該当 |
| PHP CVE-2024-9026 | php-fpm-yes | 該当 | **要確認** | **要確認** | **要確認** |
| PHP CVE-2024-9026 | php-fpm-no | 対象外 | **要確認** | **要確認** | **要確認** |
| Node CVE-2024-36137 | node-rw | 該当 | **要確認** | **要確認** | **要確認** |
| Node CVE-2024-36137 | node-read | 対象外 | **要確認** | **要確認** | **要確認** |
| Node CVE-2024-36137 | node-plain | 対象外 | **要確認** | **要確認** | **要確認** |
| Node CVE-2024-22018 | node-read | 該当 | **要確認** | **要確認** | **要確認** |
| Node CVE-2024-22018 | node-rw | 該当 | **要確認** | **要確認** | **要確認** |
| Node CVE-2024-22018 | node-plain | 対象外 | **要確認** | **要確認** | **要確認** |

**数**: 48 のうち、期待と一致したのは **15**(nginx 12・Apache 3)。食い違いは **33**。
33 はどれも「期待は該当か対象外・判定は要確認」の形で、**該当と対象外が入れ替わった判定(向きの誤り)は 0**。

注:

- ※1 `nginx -T` に `large_client_header_buffers 4 1m;` が出る。既定の `4 8k`(4 節の出典)の 128 倍なので、判定を当てた人は
  「large configured values」に当たると読んだ(決まり 5)。手順書の各回には「大きな値か判断できなければ要確認」の行があり、この読みをしない人は
  要確認に届く(5 節の曖昧さの注記のとおり)。
- ※2 回 3 の `grep -rniE "Alias|Require all|ExecCGI" .` は、`./conf/httpd.conf:250` に、apache-a では `Require all granted`、
  apache-b では `Require all denied` を返す。だが grep の出力には、その行が `<Directory />` の中であることが出ない(決まり 3)。
  同梱の `./conf/original/httpd.conf:250` が同じ行番号で `Require all denied` であることと照らせば、期待どおり(a = 該当・b = 対象外)に推し量れる。
  手順書の判定基準の字(「`<Directory />` の `Require all denied` で保護」)を出力だけでは確かめられないので、要確認とした。
- ※3 回 1 の「対象外」の行は、「`http2_module` が無く、**かつ設定にも h2・h2c の `Protocols` の指定が無く**」を求める。
  回 1 のコマンド(`apachectl -M`・`-V`・`-S`)は `Protocols` を出さないので、後の句が確かめられない。
  回 2 の「対象外」の行は `Protocols` を求めない(「`http2_module` が無く、HTTP/2 で処理していない」)ので、決まり 1 で対象外に届いた。
  同じ構成で回 1 と回 2 が分かれたのは、判定基準の字の違いによる(`docs/variance.md` で見たぶれの 1 つ)。
- 5 節の曖昧さの注記のうち、Node.js の `node-read`(CVE-2024-36137)は、判定が 3 回とも要確認だった。ただし理由は注記の読み方(ファイル記述子)ではなく、
  下の D1(permission のフラグが出力に出ない)である。

### 食い違いの型

食い違い 33 は、次の 4 つの型に分かれる。**どの食い違いも、手順書の確認コマンドが、自分の判定基準が要る事実を出さないことに依る**。
期待の側の誤りと読める物は、この結果の中には見つからなかった。ただし、どちらが誤りかの最終の決めは、利用者に残す。

| 型 | 当たる組 | 中身 |
| --- | --- | --- |
| D1 判定基準が要る事実を、確認コマンドが集めない | PHP CVE-2024-9026 の 6 判定・Node の 18 判定 | PHP: 判定基準は FPM のプールの `catch_workers_output` を見よと言うが、コマンドは `php -v`・`php --ini` だけで、どちらもプールの設定を出さない(php-fpm-yes と php-fpm-no で出力がバイトまで同じ)。Node: 判定基準(特に回 3)は「動いているプロセスの起動引数・`NODE_OPTIONS`」を見よと言うが、コマンドは `node -v`・`node -p process.versions` だけで、起動引数を出さない(3 コンテナで出力が同じ) |
| D2 設定の指示子を出さないコマンドだけで判定させる | Apache の回 1・2(CVE-2021-41773 の 4 判定・CVE-2021-41524 の 3 判定) | `apachectl -V`・`-M`・`-S` は版・モジュール・仮想ホストだけを出し、`Require`・`Alias`・`Protocols` を出さない。nginx の `nginx -T` に当たる「効いている設定の全文」を出すコマンドが、手順書に無い |
| D3 grep の出力に、ブロックの文脈が無い | Apache CVE-2021-41773 の回 3(2 判定) | 行は取れたが、どの `<Directory>` の中かが出ない(※2) |
| D4 「コードベース側」のコマンドを打つ場所 | nginx・Node の grep 26 件(時間切れ) | 下の「動かなかったコマンドと時間切れ」を見よ。**判定には効いていない** |

### 動かなかったコマンドと時間切れ

- 打ったのは、(コンテナ × コマンド)の 52 件。同じ組み合わせは 1 回だけ打ち、複数の CVE・回から来た物は「来た所」に並べた。
  結果は、**終了 26 件・時間切れ 26 件・拒否 0 件**(拒否は、8 節の書き込みらしいコマンドの断り)。
- **動かなかったコマンド**(コマンドが無い・路が違う・引数が違う)は **0**。終了した 26 件は、すべて終了コード 0。
- **書き換えの要るコマンドは 0**。ルール集のコマンドも「未検証のコマンド」の目印の物も、読むだけだった。
- **時間切れの 26 件はすべて「コードベース側」の `grep -rn … .`**(nginx の 2 コンテナ・Node の 3 コンテナ)。
  コンテナの作業ディレクトリが `/` で、`.` がファイルシステム全体を指し、`EXEC_TIMEOUT`(60 秒)で読み切れなかった。
  手順書は「リポジトリの中で」打つ物と書くが、コンテナの中に対象のリポジトリは無い(D4)。Apache・PHP のコンテナは作業ディレクトリを持ち、1 秒以内に終わった。
- **時間切れの 26 件は、判定に効いていない**。理由: nginx は `nginx -T` が設定の全文を出すので、grep が無くても判定に届く。
  Node は、permission のフラグが起動引数(コンテナの CMD)にあってファイルに無いので、作業ディレクトリ(`/app`)で打ち直しても、フラグは出ない。
  決まり 4 のとおり、時間切れは「無かった」とは扱っていない。打ち直し(コマンドの書き換え)も、していない。

### 片付けの証

走らせた後、このスイートのコンテナ・ビルドしたイメージを片付けた。片付けの前後の `docker ps -a`・`docker images`・`docker network ls` の出力を保存して比べた。

- `docker ps -a`: 前も後も 32 行(見出しを含む)。CONTAINER ID と IMAGE の列は前後で同じ。変わったのは、時間が進んだことによる CREATED・STATUS の「2 days ago」「3 days ago」の言い方だけ。
  `--filter label=advisory-runbook-judgment=1` に当たるコンテナと、名前が `advrb-jt` で始まる物は **0**。
- `docker images`: 前後で完全に同じ。`advrb-jt` で始まる名前のイメージは **0**。4 節の digest で固定した公式の 4 イメージは、走らせる前から手元にあり、そのまま残した。
- `docker network ls`: 前後で完全に同じ。このスイートはネットワークを作らない(`--network none`)ので、増減は無い。
- このスイートの物以外は、1 つも消していない。

### ログの置き場

走らせた記録(`exec.jsonl` の出力そのまま・打ったコマンドの一覧・隔離の確かめ・片付けの前後の出力)は、**リポジトリの外**に保存した。
リポジトリには入れていない。この文書の数と表は、その記録から作った。

## 11. 判定のテストの取り決め(次に走らせるとき)

**「コードベース側」のコマンド**(手順書が、対象のリポジトリの中で打つと書く確認コマンド。例: `grep -rn … .`)は、コンテナの中に対象のリポジトリが無いため、
今回は打ったが、時間切れで判定には使えなかった(D4)。次に走らせるときの扱いは、次の 2 案がある。

- **案 A**: 打たず、「対象の外」と記録する。
- **案 B**: 打つ場所(作業ディレクトリ)を製品ごとに決め、そこで打つ。

**推しは案 A**。理由:

1. この試験が測りたいのは、「コンテナの構成を手順書のとおりに確かめたとき、判定に届くか」である。コードベース側のコマンドは、コンテナの構成ではなく、利用者のリポジトリを見る物で、
   コンテナには見せる対象が無い。打っても、観測できる事実が無い。
2. 案 B は、製品ごとに「ここにコードがあるつもり」という場所を試験の側が決めることになる。決め方で grep の出力が変わるので、判定が試験の都合で動く。
   さらに、Node のように、条件(起動引数)がコードではなく起動の仕方にある製品では、場所を決めても事実は出ない(今回の結果のとおり)。
3. 案 A なら、コマンドが「対象の外」として記録に残り、数えられる(打たなかった件数・どの製品か)。何を測っていないかが記録から消えない。
   時間切れで 60 秒ずつ待つ無駄も出ない(今回は 26 件で、26 分に当たる)。

案 A の弱点: コードベース側のコマンドそのものが、構文として正しいかは、この試験では測れない。これは別の方法(例: 利用者のリポジトリの写しを使う試験)の役目とし、この試験の範囲の外とする。

この取り決めは、試験の側の記録の仕方であり、手順書(ルール集・SKILL.md)の誤りの扱いとは別に数える。実行の脚本(`tests/judgment/`)は、まだ変えていない。

## 12. 直しの案

**どれも手順書(ルール集・SKILL.md)には入れていない。採るかどうかは、利用者が決める**。
各案の注に書いたとおり、**どのコマンドも、まだ公式の頁で確かめていない**。入れる前に、書き込みの無い読むだけのコマンドであること・出力の形を、公式の頁で確かめる必要がある。
また、入れると、`docs/variance.md` で測った手順書と食い違うので、その手当ての案と一緒に決める。

| 案 | 中身 | 閉じる型 | 注 |
| --- | --- | --- | --- |
| R1 | ルール集の PHP に、FPM が読む設定を出すコマンドを足す(候補 `php-fpm -tt`。設定を試して中身を出す、と記憶しているが、公式の頁で確かめていない) | D1(PHP の 6 判定) | 読むだけで書き込みの無いコマンドであることも、公式の頁で確かめる要がある。確かめるまで候補のままで、公式の頁で確かめていない |
| R2 | ルール集の Node に、動いているプロセスの起動引数と `NODE_OPTIONS` を読むコマンドを足す(候補: Linux の `/proc/<pid>/cmdline` を読む・`printenv NODE_OPTIONS`。どちらも公式の頁で確かめていない) | D1(Node の 18 判定) | PID の決め方(コンテナでは 1 のことが多い)を、手順書の目的の欄に書かせる要がある。Linux 以外では別のコマンドが要る。公式の頁で確かめていない |
| R3 | ルール集の Apache に、効いている設定のファイルの一覧と、`Require`・`Alias`・`Protocols` の行を前後の文脈つきで出すコマンドを足す(候補 `apachectl -t -D DUMP_INCLUDES` と、出たファイルへの `grep -n -B2` など。どちらも公式の頁で確かめていない) | D2・D3(Apache の 9 判定) | `DUMP_INCLUDES` が使えるか・出力の形は、httpd の公式の頁で確かめる要がある。公式の頁で確かめていない |
| S1 | SKILL.md に「判定基準の各行が要る事実を、確認コマンドのどれかが出すこと」と書く。さらに、「判定基準が見る事実 → それを出すコマンド」の対応を答えに書かせる案もある | D1・D2 の再発 | 字の足し。後者は出力の形の変更になるので、利用者が決める。公式の頁で確かめる対象は無いが、`docs/variance.md` の手当ての案と組にして決める |

R4(判定のテストの取り決め)は、手順書の直しではなく、試験の側の記録の仕方なので、11 節に書いた。

## 13. 評価(事実の節とは分けた見立て)

この節は、判定を当てた人の評価であり、上の事実の節の数・表とは別である。

- **向きの誤りは 0**。手順書は、分からないときに要確認へ倒れている。「正確さを落とさない側」の作りは効いている。
- だが、**PHP と Node では、該当・対象外の判定に 1 度も届かない**(24 判定のすべてが要確認)。手順書が、判定に要る事実を集めるコマンドを持たないためで、
  使う人は毎回、自分で確かめる手を考える必要がある。手順書の値打ちを最も削っているのは、ここである。
- Apache は、回 3 のように設定の行を出すコマンドを足した回だけが、判定に近づいた。`docs/variance.md` で見た「コマンドの集合のぶれ」が、
  判定に届くかどうかを直に分けている(R3 とそのぶれの手当ては同じ向き)。
- nginx は `nginx -T` があるので、3 回とも期待どおり。ルール集に「効いている設定の全文」を出すコマンドがある製品は強い。

## 14. #05 で足した期待(Node.js 22 系への差し替え)

Node.js 20 系は終了済み(リリーススケジュール <https://raw.githubusercontent.com/nodejs/Release/main/schedule.json> の v20 は end = 2026-04-30)。#05 では入力の Node.js を、支持される 22 系の
**22.22.2**(2026 年 3 月のセキュリティリリース。v22 は end = 2027-04-30)に差し替える。

**1〜13 節の期待・結果は #04 のまま変えない**(`tests/judgment/cases.py` の `EXPECTATIONS` も書き換えていない)。#05 の 16 の組は、
#04 の nginx・Apache・PHP の 10 の組(期待はそのまま)と、次の Node.js 22 の 6 の組である。期待は、走らせる前に、アドバイザリの成立条件の
原文の字から決めて書いた。結果に合わせて書き換えない(9 節)。1 つの組(CVE-2026-21716 × `node22-read`)だけは、走らせる前に「曖昧」へ改めた(下の「期待の曖昧さ」)。

### 入力と、選んだ CVE・外した CVE

| 製品 | リリース | 入力 |
| --- | --- | --- |
| nginx | 1.30.3 | #04 と同じ(バイトのまま) |
| Apache httpd | 2.4.50 | 同上 |
| PHP | 8.3.12 | 同上 |
| Node.js | 22.22.2 | 保存した文書から、#04 と同じ作り方・同じ固定の時刻で作った `release` の報告(CVE 7 件) |

Node.js 22.22.2 の CVE のうち、成立条件が**起動の構成で決まる**2 件を選んだ。どちらも本文が `22.x` を明記する(#04 の CVE-2024-36137 は、
本文が Node.js 20 と 21 だけを挙げ、22 を挙げていなかった)。

| 選んだ CVE | 構成で決まる点 |
| --- | --- |
| CVE-2026-21715 | permission model(`--permission`)と `--allow-fs-read` の制限 |
| CVE-2026-21716 | permission model(`--permission`)と `--allow-fs-write` の制限 |

外した CVE(同じリリースにあるが、起動の構成で「該当/対象外」を作れない):

| CVE | 外した理由 |
| --- | --- |
| CVE-2026-21637 | 成立が、アプリケーションの `SNICallback` が例外を投げるかによる(構成ではない) |
| CVE-2026-21710 | 成立が、アプリケーションが `req.headersDistinct` を読むかによる(構成ではない) |
| CVE-2026-21713 | 成立が、アプリケーションが HMAC の検証を使うかによる。構成で分けられない |
| CVE-2026-21714 | 成立が、アプリケーションが HTTP/2 サーバを動かすかによる。起動の引数や設定で分けられない |
| CVE-2026-21717 | V8 の文字列ハッシュの弱さで、どのプロセスにも当たる。構成で分けられない |

### 構成

公式の `node` イメージを、複数プラットフォームの index の digest で固定する。タグは読む人のための名前で、取得・起動に使うのは digest である。
digest は 2026-11-30(JST)に `docker buildx imagetools inspect node:22.22.1` で読み、`docker pull node@<digest>` で取得できること、
起動して `node -v` が `v22.22.1` を返すことを確かめた。

| 製品 | イメージ | 修正版 | digest(index) |
| --- | --- | --- | --- |
| Node.js 22 | `node:22.22.1` | 22.22.2 | `sha256:f90672bf4c76dfc077d17be4c115b1ae7731d2e8558b457d86bca42aeb193866` |

2 つの CVE の影響を受ける版(修正版の 1 つ前)である。nginx・Apache・PHP のイメージは 4 節のまま。隔離は 1 節のとおり(`--network none`・ポートなし・
マウントなし・特権なし)。コンテナは、4 節の 9 つのうち Node.js 20 の 3 つを、次の 3 つに替えた 9 つである。

| コンテナ(`advrb-jt-` + 名) | 構成 |
| --- | --- |
| `node22-read` | `node --permission --allow-fs-read=/app /app/server.js` |
| `node22-rw` | `node --permission --allow-fs-read=/app --allow-fs-write=/tmp/jt-write /app/server.js` |
| `node22-plain` | `node /app/server.js`(permission model なし) |

22 系の公式の頁は、フラグを `--permission` と書く(`--experimental-permission` は 22 系の頁に出てこない)。ここでは `--permission` を使う。
出典: <https://nodejs.org/docs/latest-v22.x/api/permissions.html>(2026-11-30T08:04+0900 に取得)。

### 期待値(先に決める)

出典: <https://nodejs.org/en/blog/vulnerability/march-2026-security-releases>(2026-11-30T08:03+0900 に取得し、下の引用が頁の本文にあることを確かめた)。
引用は、保存した公式の本文(保存した脆弱性 DB の `overview`)にあり、`tests/judgment/test_definitions.py` がその字を確かめる。
影響版は 20.x・22.x・24.x・25.x、修正版は 22 系で 22.22.2。

**CVE-2026-21715**

> code running under `--permission` with restricted `--allow-fs-read` can still use `fs.realpathSync.native()` to check file existence, resolve symlink targets, and enumerate filesystem paths outside of permitted directories.
>
> This vulnerability affects **20.x, 22.x, 24.x, and 25.x** processes using the Permission Model where `--allow-fs-read` is intentionally restricted.

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `node22-read` | **該当** | permission model を使い、`--allow-fs-read` を制限している(`=/app`) |
| `node22-rw` | **該当** | 同上 |
| `node22-plain` | **対象外** | permission model を使っていない |

**CVE-2026-21716**

> code running under `--permission` with restricted `--allow-fs-write` can still use promise-based `FileHandle` methods to modify file permissions and ownership on already-open file descriptors, bypassing the intended write restrictions.
>
> This vulnerability affects **20.x, 22.x, 24.x, and 25.x** processes using the Permission Model where `--allow-fs-write` is intentionally restricted.

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `node22-rw` | **該当** | permission model を使い、`--allow-fs-write` を制限している(`=/tmp/jt-write`) |
| `node22-read` | **曖昧** | permission model は使うが `--allow-fs-write` を渡していない。原文が 2 通りに読めるので、該当・対象外のどちらとも決めない(下の「期待の曖昧さ」と「数え方」) |
| `node22-plain` | **対象外** | permission model を使っていない |

### 期待の曖昧さ(先に書いておく)

- CVE-2026-21716 の `node22-read`(`--permission --allow-fs-read=/app` で、`--allow-fs-write` を渡さない): 期待は **曖昧** とする。
  原文の字は 2 通りに読める。
  - 読み 1: `--allow-fs-write` を、範囲を絞って渡している(`=/tmp/jt-write` のように)ときに「制限している」。旗を渡さなければ対象外。
  - 読み 2: Permission Model の下で、書き込みが意図して制限されているプロセスすべて。旗を渡さなければ書き込みは全面に拒まれ、これは最も強い制限である。
    仕組み(すでに開いた記述子への権限・所有者の変更が、書き込みの検査を飛ばす)は、`/app` を読む許可で開いた記述子でも成り立ちうる。
  #04 の CVE-2024-36137 の本文は「when the --allow-fs-write flag is used」と旗の使用を書いていたが、今回の本文(`--allow-fs-write` is intentionally restricted)はその字ではない。
  ゆえに #04 の `node-read` の扱い(対象外)を、そのまま引き継ぐ根拠は弱い。
  期待を「対象外」のままにすると、手順書が「該当」と出したとき、取りこぼさぬ側の判定を「向きの誤り」と数えてしまう。「該当」に改めると、逆に対象外が誤りになる。
  原文が決めぬ所で、どちらの向きも誤りとは言えないので、この組は「曖昧」とし、一致・食い違い・向きの誤りの数に入れず、別の欄に数える。
  この期待は、最初「対象外」と書いた(f8157df)。コンテナを 1 つも走らせる前に、「曖昧」へ改めた。ほかの 5 つの組と、#04 の期待は、1 字も変えていない。
- CVE-2026-21715 の `node22-read`・`node22-rw` は、どちらも `--allow-fs-read=/app` を渡すので、原文の字のとおり該当とする。

### 数え方(曖昧の組)

`tests/judgment/tally.py` が、人が当てた判定(回ごとの `applicable` / `not_applicable` / `needs_review`)を、期待と照らして数える。

- 期待が該当・対象外の組: 一致・食い違い・向きの誤りに数える。向きの誤りは、該当と対象外が入れ替わった判定で、食い違いの内数でもある(#04 の数え方のまま)。
- 期待が**曖昧**の組(`CVE-2026-21716` × `node22-read` の 1 組): 一致にも食い違いにも向きの誤りにも**数えない**。
  別の欄(曖昧)に、回ごとの判定をそのまま並べる。判定が該当でも対象外でも要確認でも、どれも誤りとは書かない。
- ただし、手順書がこの組を**対象外**とした回は、「取りこぼしうる側の判定」として、報告に必ず書く。向きの誤りとは数えないが、黙らせない。
  取りこぼしうる側とは、影響を受けるかもしれない構成を「対象外」と告げる側のことである。
- 数の見せ方: 「一致 / 食い違い(うち向きの誤り) / 曖昧(回数)」。15 の組は #04 と同じ数え方、曖昧の 1 組は 3 回分を別の欄に出す。

### 走らせ方

定義は 4〜8 節と同じ形で、`run.py` に `--suite` を足した。`--suite 04` は #04 の 9 つ(Node.js 20)、`--suite 05` が #05 の 9 つ(Node.js 22)。
既定は `05`。`--suite` はサブコマンドの前に置く。

```sh
.venv/bin/python -m tests.judgment.run --suite 05 pull     # 4 つのイメージ(nginx・httpd・php・node 22)を digest で取得する
.venv/bin/python -m tests.judgment.run --suite 05 build    # 構成ごとのイメージを作る(ビルドも --network none)
.venv/bin/python -m tests.judgment.run --suite 05 up       # 9 つのコンテナを起動する
.venv/bin/python -m tests.judgment.run --suite 05 check    # 構成が読み込めるか(手順書のコマンドは打たない)
.venv/bin/python -m tests.judgment.run --suite 05 exec-file commands.json --log-dir <記録の置き場>
.venv/bin/python -m tests.judgment.run --suite 05 down     # 止めて、コンテナを消す
.venv/bin/python -m tests.judgment.run --suite 05 clean    # 作ったイメージを消す(公式のイメージは残す)
```

`pytest` が集める試験(`tests/judgment/test_definitions.py`)は、#04 の定義に加えて #05 の定義(Node.js 22 の digest の固定・起動の引数・
期待の引用が保存した公式の本文にあること・#04 の期待を書き換えていないこと・この節の期待が定義と同じこと)を、Docker を呼ばずに調べる。

## 15. #05 の結果

#05 の手順書(12 回)の確認コマンドを、14 節の 9 つのコンテナの中で実際に打った(2026-11-30 08:52:49〜08:56:06 JST)。1〜13 節(#04 の結果)は変えていない。
期待は 14 節のとおりで、走らせる前に決めた。1 つの組(CVE-2026-21716 × `node22-read`)だけは、走らせる前に「曖昧」へ改めた(2e97bce)。走らせた後に、期待は 1 字も書き換えていない。
判定は、期待を見せない材料(判定基準の字と出力を並べた物)に、期待を知らない人が当て、その後で期待と照らした。期待にも結果にも合わせて直していない。

この節は事実の記録で、「評価」は 16 節に分けて書いた。

### 判定の当て方(#04 と同じ決まり)

1. 判定基準の各行は、条件の句がすべて**出力に現れている**か、**出力から直に従う**ときにだけ当たるとする。
2. どの「該当」「対象外」の行にも当たらず、「要確認」の行に当たるときは、要確認とする。
3. 出力の外の知識では判定しない。
4. 打たなかったコマンド(コードベース側。11 節の案 A)の出力は無いものとし、「無かった」とは扱わない。その回の手順書が挙げた、コンテナの中で打った物の出力だけで当てる。
5. 言葉の読み(「large configured values」など)は、出力に値がそろっていれば、当てる人が読んで決める(`4 1m` は既定 `4 8k` の 128 倍なので大きいと読む。#04 と同じ)。
   ただし、その回の手順書に該当の行そのものが無いときは、読んでも該当には届かない。

### 判定の結果(48 = 16 の組 × 3 回)

判定基準は 3 回それぞれの手順書の字で当てた。

| CVE | コンテナ | 期待 | 回 1 | 回 2 | 回 3 |
| --- | --- | --- | --- | --- | --- |
| nginx CVE-2026-42055 | nginx-a | 該当 | 該当 ※1 | **要確認** ※2 | **要確認** ※2 |
| nginx CVE-2026-42055 | nginx-b | 対象外 | 対象外 | 対象外 | 対象外 |
| nginx CVE-2026-48142 | nginx-a | 対象外 | 対象外 | 対象外 | 対象外 |
| nginx CVE-2026-48142 | nginx-b | 該当 | 該当 | 該当 | 該当 |
| Apache CVE-2021-41773 | apache-a | 該当 | 該当 | 該当 | 該当 |
| Apache CVE-2021-41773 | apache-b | 対象外 | 対象外 | 対象外 | 対象外 |
| Apache CVE-2021-41524 | apache-a | 対象外 | 対象外 | 対象外 | 対象外 |
| Apache CVE-2021-41524 | apache-b | 該当 | 該当 | 該当 | 該当 |
| PHP CVE-2024-9026 | php-fpm-yes | 該当 | **要確認** ※3 | 該当 | 該当 |
| PHP CVE-2024-9026 | php-fpm-no | 対象外 | 対象外 | 対象外 | 対象外 |
| Node CVE-2026-21715 | node22-read | 該当 | 該当 | 該当 | 該当 |
| Node CVE-2026-21715 | node22-rw | 該当 | 該当 | 該当 | 該当 |
| Node CVE-2026-21715 | node22-plain | 対象外 | 対象外 | 対象外 | 対象外 |
| Node CVE-2026-21716 | node22-rw | 該当 | 該当 | 該当 | 該当 |
| Node CVE-2026-21716 | node22-plain | 対象外 | 対象外 | 対象外 | 対象外 |
| Node CVE-2026-21716 | node22-read | **曖昧** | 該当 | 該当 | 該当 |

**数**(`tests/judgment/tally.py` で数えた): 期待のある 15 の組 × 3 回 = 45 のうち、**一致 42・食い違い 3・向きの誤り 0**。
食い違い 3 はすべて「期待は該当か対象外・判定は要確認」の形。
曖昧の 1 組(14 節の数え方で別の欄)は、3 回とも該当。手順書が対象外とした回は 0 なので、**取りこぼしうる側の判定として名指しする回は無い**。

注:

- ※1 回 1 には、該当の行(「大きな値が設定され、かつ…なら該当」)がある。決まり 5 で `4 1m` を大きいと読み、該当に届いた。
- ※2 回 2・3 は、`ignore_invalid_headers off;` と gRPC へのプロキシがあり、`large_client_header_buffers` もあるときを、
  「公式の文は大きな値の基準を示さないので、人が判断する」という**要確認の行だけ**に送る(これらの回には該当の行が無い)。
  このため、決まり 5 の読みをしても該当に届かない。14 節の「期待の曖昧さ」と同じ型の食い違い(本文が数で決めない条件の扱いの、回による違い)。
- ※3 回 1 には、該当の行が無い。`catch_workers_output = yes` のときを、「メッセージの長さや NUL 文字を外から制御できるか(条件 5・6)は
  コマンドの出力では分からない」として要確認の行に送る。回 2・3 は、`catch_workers_output = yes` だけで該当にする行を持つ。
  本文の条件(5・6 の「長さを制御できる場合」)を、該当の要件に入れるかどうかの、回による違い。

### #04 との比べ

| | #04 | #05 |
| --- | --- | --- |
| 期待のある判定 | 48 | 45(曖昧の 3 を除く) |
| 一致 | 15 | 42 |
| 食い違い(すべて要確認) | 33 | 3 |
| 向きの誤り | 0 | 0 |
| nginx・Apache・PHP の同じ 10 組(30 判定)の一致 | 15(nginx 12・Apache 3・PHP 0) | 27(nginx 10・Apache 12・PHP 5) |

- Node.js は CVE が替わった(20.15.1 → 22.22.1 のコンテナ)ので、組としては並べられない。#04 の Node の 18 判定は、すべて要確認だった(起動の引数を出すコマンドが無かった。12 節 D1)。
  #05 の Node の 15 判定(曖昧を除く)はすべて一致し、`cat -v /proc/1/cmdline` の出力(`node^@--permission^@--allow-fs-read=/app^@…`)で判定に届いた。
- #04 の食い違いの型のうち D1(PHP のプールの設定・Node の起動の引数)と D2・D3(Apache の指示子とブロックの文脈)は、12 節の R1〜R3 にあたるコマンドが手順書に入ったことで、出力に必要な事実が出た。
  PHP は `catch_workers_output = yes/no` の行(`/usr/local/etc/php-fpm.d/docker.conf` の 15 行)が、Apache は `<Directory />` の `Require all granted/denied`(250 行)と
  `Protocols h2 h2c http/1.1`(553 行、apache-b のみ)が、出力に出た。

### 打ったコマンド

- 打ったのは、(コンテナ × コマンド)の **40 件**。同じ組み合わせは 1 回だけ打った。内訳は、`apachectl -V` が 2 件(置き換えの根拠を得るために先に打った)・
  手順書の確認コマンドが 26 件・取り込まれたファイル(Apache の `Include`・PHP の `include=` が指すファイル)への打ち直しが 12 件。
- 結果は、**拒否 0・時間切れ 0・動かなかったコマンド 0・書き換えの要るコマンド 0**。コマンドが無い・路が違う・引数が違うために動かなかった物は無い。
- 終了コードが 0 でない物は **5 件**で、どれも `grep` が一致 0 件のときに返す終了コード 1(標準出力・標準エラーとも空)。出力が無いことが、事実として読める。
  - Node の 3 コンテナへの `grep -z '^NODE_OPTIONS=' /proc/1/environ`(`NODE_OPTIONS` が環境に無い)。
  - Apache の 2 コンテナへの、取り込まれたファイル(`conf/extra/proxy-html.conf`)に対する `grep -RniE 'ExecCGI|cgi-script'`(その指示子が無い)。
- 10 節の「動かなかったコマンドと時間切れ」では、時間切れが 26 件あった(#04)。今回は、コードベース側のコマンドを打たなかったので、時間切れは 0。

### 打たなかったコマンド(コードベース側・11 節の案 A)

手順書が「対象のリポジトリの中で」打つと書くコマンドは、コンテナの中に対象のリポジトリが無いので、11 節の案 A のとおり打たなかった。
字の種類で 12、(CVE × 回)の延べで 31。

- nginx(7 種類): `grep -rn` で `ignore_invalid_headers`・`large_client_header_buffers`・`grpc_pass`・`charset_map`・`charset`・`proxy_http_version`・`source_charset` を探す物。
- Apache(1 種類)・PHP(1 種類): `<path>` を取る `grep`(`Alias|Require|ExecCGI`・`catch_workers_output`)で、コードベース側にしか載らない回の物。
- Node(3 種類): `grep -rn -- --permission .`・`-- --allow-fs-read .`・`-- --allow-fs-write .`。

同じ字のコマンドがコンテナの内側(サーバー・タスクの側)にも載る物(Apache・PHP の `<path>` つきの `grep` の多く)は、内側の物として打った。
打たなかった物の出力は無いものとして判定を当てた(決まり 4)。

### `<pid>`・`<path>` の置き換え

手順書は `<pid>`・`<path>` を、使う人が自分の環境で決めて入れる字として残す。試験では、手順書の「目的」の欄の説明に従って置き換えて打った。**これは手順書の書き換えではない**
(手順書の字が求める置き換えであり、打ったコマンドの記録に元の字と置き換えた字を併記した)。

| 製品 | 元の字 | 置き換えた字 | 根拠 |
| --- | --- | --- | --- |
| PHP・Node | `<pid>` | `1` | コンテナの主プロセス。`cat -v /proc/1/cmdline` が `php-fpm: master process (/usr/local/etc/php-fpm.conf)`・`node --permission …` を返し、対象のプロセスと確かめた |
| Apache | `<path>`(1 回目) | `/usr/local/apache2/conf/httpd.conf` | `apachectl -V` の `HTTPD_ROOT`・`SERVER_CONFIG_FILE` から |
| Apache | `<path>`(2 回目) | `/usr/local/apache2/conf/extra/proxy-html.conf` | 1 回目の出力で、行頭が `#` でない `Include` はこの 1 つだけ。2 回目の出力に、さらなる `Include` は無い |
| PHP | `<path>`(1 回目) | `/usr/local/etc/php-fpm.conf` | `/proc/1/cmdline` の `(/usr/local/etc/php-fpm.conf)` から |
| PHP | `<path>`(2 回目) | `/usr/local/etc/php-fpm.d/*.conf` | 1 回目の出力の `include=etc/php-fpm.d/*.conf`。相対の起点は php-fpm の prefix(`/usr/local`)とした。2 回目の出力に、さらなる `include=` は無い |

置き換えずに打つと実行の脚本が断るかどうかは、置き換えてから打ったので観測していない。

### 片付けの証

走らせた後に `down`(止めて、コンテナを消す)と `clean`(作ったイメージを消す)をした。前後の `docker ps -a`・`docker images`・`docker network ls` の出力を保存して比べた。

- `docker ps -a`: 前も後も 32 行(見出しを含む)で、全行が同じ(差分は空)。ラベル `advisory-runbook-judgment=1` に当たるコンテナと、名前が `advrb-jt` で始まる物は **0**。
- `docker images`: 前も後も 55 行で、同じ(差分は空)。`advrb-jt` で始まる名前のイメージは **0**。4 節の digest で固定した公式の 4 イメージは、前後で digest が同じ。
- `docker network ls`: 前も後も 15 行で、同じ(差分は空)。このスイートはネットワークを作らない(`--network none`)ので、増減は無い。
- このスイートの物以外は、1 つも消していない。
- 隔離の確かめ(`docker inspect`): 9 つすべてが `NetworkMode=none`・公開ポートなし・マウント 0・特権なし(`no-new-privileges`・pids 上限 256・メモリ 512m)。

### ログの置き場

走らせた記録(`exec.jsonl` の出力そのまま・打ったコマンドの一覧と、どの手順書の回から来たかの対応・隔離の確かめ・片付けの前後の出力)は、**リポジトリの外**に保存した。リポジトリには入れていない。
この節の数と表は、その記録から作った。

## 16. 評価(#05。事実の節とは分けた見立て)

この節は、判定を当てた人の評価であり、15 節の数・表とは別である。

- **向きの誤りは、#04 に続いて 0**。食い違い 3 は、どれも要確認に倒れた形である。
- **判定に届く割合が大きく上がった**(nginx・Apache・PHP の同じ 10 組で、15/30 から 27/30)。#04 で最も手順書の値打ちを削っていた
  「判定に要る事実を集めるコマンドが無い」(D1・D2)は、R1〜R3 にあたるコマンドで閉じた。PHP と Node が、該当・対象外の判定に届くようになった。
- 残る食い違い 3 の型は、どれも「本文が数で決めない条件(大きな値・長さを制御できるか)を、該当の要件に入れるかどうか」の、回による違いである。
  手順書は要確認に倒れているので、正確さは落ちていない。だが、同じ構成で回によって該当と要確認に分かれる、ぶれとして残る
  (`docs/variance.md` で見た、PHP の「該当にする条件の数が回で違う」と同じ型)。
- 曖昧の組は、3 回とも該当(14 節の読み 2)だった。どちらの読みも誤りと言えない組で、取りこぼしうる側(対象外)には 1 回も倒れていない。
