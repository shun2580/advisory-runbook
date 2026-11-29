# nginx のルール集

「1. 準備」の nginx の部分と、確認コマンドの一覧。
このファイルのコマンドは、nginx.org の公式ドキュメントで存在と意味を確かめたものだけである(確かめた日: 2026-11-27)。
このツールは利用者の環境に入らず、コマンドも実行しない。以下は、利用者が自分で確かめるための案内である。

コマンドの書き方(製品をまたぐ決め。理由は、同じ確認が回ごとに別の字で書かれ、一覧との照合で「未検証」になったり、読む人が別のコマンドと見たりするのを防ぐため):

- 版とビルド時の指定(設定のファイルの場所の手がかり)の確かめは、大文字の `nginx -V` を使う。小文字の `nginx -v` は版だけを表示するので、`-V` の代わりに使わない(版だけを知りたいときに限る)。効いている設定の全体は `nginx -T`。
- 設定やコードの中身を探す `grep` は、旗を `-rn`・`-RniE` のように 1 つにまとめ、並びは `r`(または `R`)・`n`・`i`・`E` の順にする。パターンの次に探す場所を置く。パターンが英数字・`_`・`.`・`/`・`-` だけなら引用符で囲まない(`grep -rn grpc_pass .`)。それ以外の字(`|`・`^`・空白・`*` など)を含むなら、単一引用符 `'...'` で囲む(二重引用符は使わない)。`-` で始まるパターンは、その前に `--` を置く。
- nginx の基本の確かめは `nginx -V`・`nginx -T`・`nginx -v` で、この字のまま使う。

## commands

```sh
nginx -V
nginx -T
nginx -v
```

## prepare.ja

### nginx の設定ファイルの場所の特定

以下は、あなたが自分の環境で設定ファイルの場所を調べるための案内です。コマンドは、nginx が動いている環境(コンテナの中、またはサーバー)に入って実行します。環境への入り方は上の「環境への入り方」を参照してください。

1. nginx の版とビルド時の指定を確かめます。公式の説明では、`-V` は nginx の版・コンパイラの版・configure の引数(ビルド時の指定)を表示します。

```sh
nginx -V
```

2. 出力に含まれる configure の引数(ビルド時の指定)の中の `--conf-path=` の値が、ビルド時に決められた設定ファイル(`nginx.conf`)の場所です。`--conf-path` を指定していないビルドでは、公式の説明では `prefix/conf/nginx.conf` になり、`prefix` は `--prefix=` の値(指定がなければ `/usr/local/nginx`)です。`--conf-path` と `--prefix` の公式の説明: <https://nginx.org/en/docs/configure.html>

3. ただし、nginx は起動時の引数 `-c file` で別の設定ファイルを指定して起動できます(公式の説明による)。`-c` や `-p`(prefix の指定)で起動されているかどうかは、nginx の起動のしかた(systemd のユニット、コンテナの起動コマンドなど)で確かめてください。起動時に指定されていれば、そちらが実際に読まれている設定ファイルです。

4. 実際に読み込まれる設定の全体を確かめます。公式の説明では、`-T` は設定ファイルの構文を検査し(参照するファイルを開こうとします)、そのうえで設定ファイルを標準出力に出力します(1.9.2 以降)。出力にはパスワードや鍵のパスなどが含まれることがあるため、出力を共有する前に内容を確かめてください。

```sh
nginx -T
```

5. nginx の実行ファイルの版だけを確かめるには、次を使います。公式の説明では、`-v` は nginx の版だけを表示します。

```sh
nginx -v
```

公式の説明(コマンドライン引数): <https://nginx.org/en/docs/switches.html>

## prepare.en

### Locating the nginx configuration file

The following is a guide for finding the configuration file in your own environment. Run the commands after getting into the environment where nginx is running (inside the container, or on the server). For how to get in, see "How to get into the environment" above.

1. Check the nginx version and the build-time options. According to the official documentation, `-V` prints the nginx version, the compiler version, and the configure parameters (the options given at build time).

```sh
nginx -V
```

2. The value of `--conf-path=` among the configure parameters in the output is the location of the configuration file (`nginx.conf`) fixed at build time. For a build that does not set `--conf-path`, the official documentation says the file is `prefix/conf/nginx.conf`, where `prefix` is the value of `--prefix=` (`/usr/local/nginx` when it is not given). Official description of `--conf-path` and `--prefix`: <https://nginx.org/en/docs/configure.html>

3. Note that nginx can be started with a different configuration file through the command-line parameter `-c file` (per the official documentation). Check how nginx was started (a systemd unit, the container's start command, and so on) to see whether `-c` or `-p` (the prefix) was given. If it was given at start-up, that is the configuration file actually being read.

4. Check the whole configuration that is actually loaded. According to the official documentation, `-T` tests the syntax of the configuration file (it tries to open the files the configuration refers to) and then dumps the configuration files to standard output (since 1.9.2). The output can contain sensitive values such as passwords and key paths, so review it before sharing it.

```sh
nginx -T
```

5. To check only the version of the nginx executable, use the following. According to the official documentation, `-v` prints only the nginx version.

```sh
nginx -v
```

Official description (command-line parameters): <https://nginx.org/en/docs/switches.html>

## distro.ja

nginx を OS(ディストリビューション)のパッケージで入れている場合は、バージョン番号を上げずに修正だけを取り込む(バックポート)ことがあります。その場合、`nginx -v` の版が修正版より古くても、修正済みのことがあります。つまり、版の数字だけでは修正済みかどうかを判断できません。ディストリのセキュリティトラッカーで、該当する CVE の対応状況(修正済みのパッケージの版)を確かめてください。

- Debian: <https://security-tracker.debian.org/tracker/source-package/nginx>
- Ubuntu: <https://ubuntu.com/security/cves>
- Red Hat: <https://access.redhat.com/security/security-updates/>
- Amazon Linux: <https://alas.aws.amazon.com/>

パッケージ名・版の表記はディストリごとに異なります。ここにない OS は、その OS の公式のセキュリティ情報を確かめてください。

## distro.en

If nginx was installed from an OS (distribution) package, the distribution may take in only the fix without raising the version number (a backport). In that case the version printed by `nginx -v` can be older than the fixed version and still be fixed. So the version number alone cannot tell you whether it is fixed. Check the distribution's security tracker for the status of the CVE (the fixed package version).

- Debian: <https://security-tracker.debian.org/tracker/source-package/nginx>
- Ubuntu: <https://ubuntu.com/security/cves>
- Red Hat: <https://access.redhat.com/security/security-updates/>
- Amazon Linux: <https://alas.aws.amazon.com/>

Package names and version formats differ between distributions. For an OS not listed here, check that OS's official security information.

## sources

- `nginx -V`: https://nginx.org/en/docs/switches.html
- `nginx -T`: https://nginx.org/en/docs/switches.html
- `nginx -v`: https://nginx.org/en/docs/switches.html
