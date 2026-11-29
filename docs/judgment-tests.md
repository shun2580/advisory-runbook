# Docker での判定テスト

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
原文は、保存した公式の本文(`docs/sources.md`)の中にある。引用は `tests/judgment/test_definitions.py` が、保存した本文に
文字どおり(空白の連続は 1 つとして)あることを確かめる。判定の語は `applicable`(該当)・`not_applicable`(対象外)。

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

> (see CVE-2021-41773 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41773.json).

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `apache-a` | **該当** | 2.4.49 で、ルートが `require all denied` で守られていない。Alias 系(`ScriptAlias`)があり、CGI も有効 |
| `apache-b` | **対象外** | 2.4.49 だが、ルートは既定の `require all denied` のまま。「要求が成功しうる」条件に当たらない |

**CVE-2021-41524**

> (see CVE-2021-41524 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41524.json).

回避策(同じ JSON の回避策の欄): 「Disable the HTTP/2 protocol.」

| コンテナ | 期待 | 理由 |
| --- | --- | --- |
| `apache-a` | **対象外** | mod_http2 を読み込まず、`Protocols` は既定の `http/1.1`。HTTP/2 の要求の処理が起きない |
| `apache-b` | **該当** | 2.4.49 で mod_http2 を読み込み、`Protocols` に `h2`・`h2c` がある。HTTP/2 の要求の処理が起きる |

### PHP(修正版 8.3.12・コンテナは 8.3.11-fpm)

出典: <https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5>(影響版 `< 8.3.12`)。

**CVE-2024-9026**

> (see GHSA-865w-9rf3-2wh5 at https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5).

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

手順書のコマンドは、まだ打っていない(定義の準備まで)。走らせた後に、この節へ書き足す。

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
