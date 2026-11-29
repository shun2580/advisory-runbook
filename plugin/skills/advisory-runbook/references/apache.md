# Apache httpd のルール集

「1. 準備」の Apache httpd の部分と、確認コマンドの一覧。対象は 2.4 系。
このファイルのコマンドは、公式ドキュメントで存在と意味を確かめたものだけである。確かめたのは公式の頁の本文で、コマンドは実行していない。
`apachectl -V`・`-M`・`-v`・`-S` は httpd.apache.org の 2.4 の公式ドキュメントで確かめた(確かめた日: 2026-11-27)。
`grep -Rni Include <path>` と `grep -RniE '</?(Directory|Location|Files|VirtualHost)|Require|Alias|Protocols' <path>` は、man7.org の grep(1) の頁で `grep` の旗の意味を、httpd.apache.org の 2.4 の各ディレクティブの頁で、探す語が実在することを確かめた(確かめた日時: 2026-11-30 08:02〜08:11 JST。頁の URL は末尾の `## sources`)。
このツールは利用者の環境に入らず、コマンドも実行しない。以下は、利用者が自分で確かめるための案内である。

効いている設定の指示子(`Require`・`Alias`・`Protocols` など)を出すために足したコマンドの扱い:

- 採った物
  - `grep -Rni Include <path>`: 設定のファイルから、別のファイルを読み込む行(`Include`・`IncludeOptional`)を、ファイル名と行番号つきで出す。`Include` は、設定のファイルの中から別の設定のファイルを読み込む指示子で、ファイル・ディレクトリ・ワイルドカードを指せる(core の `Include`・`IncludeOptional` の頁)。読み込まれるファイルの一覧を、公式の説明で確かめたコマンドは無いので、`Include` の行を読んで、指されたファイルを自分でたどる。
  - `grep -RniE '</?(Directory|Location|Files|VirtualHost)|Require|Alias|Protocols' <path>`: 設定のファイルから、ブロックの開きと閉じ(`<Directory ...>`・`</Directory>`・`<Location ...>`・`<Files ...>`・`<VirtualHost ...>` と、`<DirectoryMatch>` などの同じ語で始まるもの)と、`Require`(`<RequireAll>` などを含む)・`Alias`(`ScriptAlias`・`AliasMatch` などを含む)・`Protocols` の行を、ファイルの順に、ファイル名と行番号つきで出す。ブロックの開きと閉じが一緒に並ぶので、ある指示子がどのブロックの中にあるかを、行番号と並びから読める(前後の行を足す旗には頼らない)。探す語は、どれも httpd.apache.org の 2.4 の core・mod_authz_core・mod_alias の頁にある指示子である。
  - どちらも `grep` の旗は grep(1) の頁で確かめた(`-R` はディレクトリの中のシンボリックリンクもたどる・`-n` は行番号・`-i` は大文字小文字を区別しない・`-E` は拡張正規表現)。前提: `<path>` は、設定のファイル(`apachectl -V` の `HTTPD_ROOT` と `SERVER_CONFIG_FILE` から決まる物)か、その設定のディレクトリ。読み込まれるファイルが別の場所にあれば、それも `<path>` にして同じコマンドで読む。`.htaccess` の中の指示子は、このコマンドでは分からない。
- 採らなかった物
  - `apachectl -t -D DUMP_INCLUDES`: 次の公式の頁の本文に `DUMP_INCLUDES` の語が無く、存在と意味を確かめられなかった(確かめた頁: programs/httpd.html・programs/apachectl.html・configuring.html・invoking.html・stopping.html・new_features_2_4.html・mod/core.html・mod/mod_info.html・vhosts/examples.html・howto/htaccess.html。いずれも https://httpd.apache.org/docs/2.4/ の下)。
  - `apachectl -t -D DUMP_CONFIG`: 公式の頁(mod/mod_info.html)は `-DDUMP_CONFIG` を、`httpd -DDUMP_CONFIG -k start`(サーバーの起動)の形で説明し、mod_info の読み込みが要る。`-t` と組み合わせる形は、公式の頁に無い。起動を伴う形は読むだけではないので採らない。
  - `apachectl -t -D DUMP_VHOSTS`・`apachectl -t -D DUMP_MODULES`: programs/httpd.html に `-t` と組み合わせる形が載っているが、出す事実は `-S`・`-M` と同じなので、足さない。

コマンドの書き方(製品をまたぐ決め。理由は、同じ確認が回ごとに別の字で書かれ、一覧との照合で「未検証」になったり、読む人が別のコマンドと見たりするのを防ぐため):

- 版とビルド時の指定(設定のファイルの場所の手がかり)の確かめは、大文字の `apachectl -V` を使う。小文字の `apachectl -v` は版だけを表示するので、`-V` の代わりに使わない(版だけを知りたいときに限る)。
- 設定やコードの中身を探す `grep` は、旗を `-rn`・`-RniE` のように 1 つにまとめ、並びは `r`(または `R`)・`n`・`i`・`E` の順にする。パターンの次に探す場所を置く。パターンが英数字・`_`・`.`・`/`・`-` だけなら引用符で囲まない。それ以外の字(`|`・`<`・`/`・`(`・空白・`*` など)を含むなら、単一引用符 `'...'` で囲む(二重引用符は使わない)。`-` で始まるパターンは、その前に `--` を置く。
- Apache httpd の基本の確かめは `apachectl -V`・`apachectl -M`・`apachectl -S`・`apachectl -v` で、この字のまま使う。

## commands

```sh
apachectl -V
apachectl -M
apachectl -v
apachectl -S
grep -Rni Include <path>
grep -RniE '</?(Directory|Location|Files|VirtualHost)|Require|Alias|Protocols' <path>
```

## prepare.ja

### Apache httpd の設定ファイルの場所の特定

以下は、あなたが自分の環境で設定ファイルの場所を調べるための案内です。コマンドは、Apache httpd が動いている環境(コンテナの中、またはサーバー)に入って実行します。環境への入り方は上の「環境への入り方」を参照してください。

`apachectl` は、公式の説明では、受け取った引数をそのまま `httpd` に渡して動かせます(`apachectl` の説明: <https://httpd.apache.org/docs/2.4/programs/apachectl.html>)。以下の引数の意味は `httpd` の説明(<https://httpd.apache.org/docs/2.4/programs/httpd.html>)によります。環境によっては `apachectl` の代わりに別の名前のコマンド(`httpd` など)が入っていることがあります。

1. httpd の版とビルド時の指定を確かめます。公式の説明では、`-V` は httpd の版とビルドのパラメーターを表示して終了します。

```sh
apachectl -V
```

2. 出力のうち、`HTTPD_ROOT` と `SERVER_CONFIG_FILE` の値を確かめます(公式のマニュアルの Windows 版の章が、この 2 つの名前の値を `-V` で確かめられると説明しています)。`HTTPD_ROOT` はビルド時に決められたサーバーのルート、`SERVER_CONFIG_FILE` はビルド時に決められた設定ファイルの場所です。`SERVER_CONFIG_FILE` が `/` で始まらないときは、`ServerRoot` からの相対の位置です(`-f` の公式の説明による。`-d` や設定ファイルで指定がなければ、`ServerRoot` はビルド時のサーバーのルート `HTTPD_ROOT` です)。たとえば `HTTPD_ROOT` が `/usr/local/apache2`、`SERVER_CONFIG_FILE` が `conf/httpd.conf` なら、設定ファイルは `/usr/local/apache2/conf/httpd.conf` です。

3. ただし、これらはビルド時の値です。起動時の引数 `-d serverroot`(ServerRoot の指定)や `-f config`(設定ファイルの指定)で上書きされていることがあり、設定ファイルの中の `ServerRoot` の指定でもサーバーのルートは変わります(公式の説明による)。httpd の起動のしかた(systemd のユニット、コンテナの起動コマンドなど)に `-d` や `-f` がないかも確かめてください。あれば、そちらが実際に使われる値です。

4. 実際に読み込まれているモジュールを確かめます。公式の説明では、`-M` は読み込まれている静的モジュールと共有モジュールの一覧を出力します。

```sh
apachectl -M
```

5. バーチャルホストの設定を確かめます。公式の説明では、`-S` は設定ファイルから解釈した設定を表示します(現在は、バーチャルホストの設定だけです)。

```sh
apachectl -S
```

6. httpd の実行ファイルの版だけを確かめるには、次を使います。公式の説明では、`-v` は httpd の版だけを表示して終了します。

```sh
apachectl -v
```

7. 設定のファイルが、別のファイルを読み込んでいないかを確かめます。目的は、効いている設定が、主の設定のファイルのほかにどのファイルにあるかを知ることです。公式の説明では、`Include` と `IncludeOptional` は、設定のファイルの中から別の設定のファイルを読み込む指示子です(<https://httpd.apache.org/docs/2.4/mod/core.html#include>)。`<path>` に、2 で決めた設定のファイル(または、そのディレクトリ)を入れます。出力は、ファイル名と行番号つきで、`Include` を含む行が並びます。指されたファイル(ワイルドカードやディレクトリのこともあります)があれば、それも `<path>` にして、7 と 8 を同じように打ちます。`-R` は、ディレクトリの中のシンボリックリンクもたどります(`grep(1)`: <https://man7.org/linux/man-pages/man1/grep.1.html>)。

```sh
grep -Rni Include <path>
```

8. 設定のファイルの中の、アクセスの制限・別名・HTTP のプロトコルの指定を、ブロックの文脈とともに確かめます。目的は、`Require`(アクセスの許可・拒否)・`Alias` 系(URL とファイルシステムの対応)・`Protocols`(使うプロトコル)のように、設定のファイルの指示子で決まる事実を出すことです。`<path>` は 7 と同じです。出力は、ファイルの順に、ブロックの開きと閉じ(`<Directory ...>`・`</Directory>`・`<Location ...>`・`<Files ...>`・`<VirtualHost ...>` など)と、`Require`・`Alias`・`Protocols` を含む行が、ファイル名と行番号つきで並びます。ある指示子が、どのブロックの中にあるかは、その行より前の、まだ閉じていない開きの行で分かります(開きと閉じの行の対応を、行番号の順にたどります)。`.htaccess` の中の指示子は出ません。

```sh
grep -RniE '</?(Directory|Location|Files|VirtualHost)|Require|Alias|Protocols' <path>
```

## prepare.en

### Locating the Apache httpd configuration file

The following is a guide for finding the configuration file in your own environment. Run the commands after getting into the environment where Apache httpd is running (inside the container, or on the server). For how to get in, see "How to get into the environment" above.

According to the official documentation, `apachectl` can pass the arguments it receives straight through to `httpd` (about `apachectl`: <https://httpd.apache.org/docs/2.4/programs/apachectl.html>). The meaning of the arguments below follows the `httpd` documentation (<https://httpd.apache.org/docs/2.4/programs/httpd.html>). Depending on the environment, a command with another name (such as `httpd`) may be installed instead of `apachectl`.

1. Check the httpd version and the build parameters. According to the official documentation, `-V` prints the httpd version and the build parameters, then exits.

```sh
apachectl -V
```

2. In the output, check the values of `HTTPD_ROOT` and `SERVER_CONFIG_FILE` (the Windows chapter of the official manual explains that the values with these two names can be checked with `-V`). `HTTPD_ROOT` is the server root fixed at build time, and `SERVER_CONFIG_FILE` is the location of the configuration file fixed at build time. When `SERVER_CONFIG_FILE` does not begin with `/`, it is relative to `ServerRoot`, as the official description of `-f` says (when neither `-d` nor the configuration file sets it, `ServerRoot` is the build-time server root, `HTTPD_ROOT`). For example, if `HTTPD_ROOT` is `/usr/local/apache2` and `SERVER_CONFIG_FILE` is `conf/httpd.conf`, the configuration file is `/usr/local/apache2/conf/httpd.conf`.

3. Note that these are build-time values. They can be overridden at start-up by the command-line parameters `-d serverroot` (the ServerRoot) and `-f config` (the configuration file), and the `ServerRoot` directive in the configuration file also changes the server root (per the official documentation). Also check how httpd was started (a systemd unit, the container's start command, and so on) for `-d` or `-f`. If they were given, those are the values actually used.

4. Check the modules that are actually loaded. According to the official documentation, `-M` dumps the list of loaded static and shared modules.

```sh
apachectl -M
```

5. Check the virtual host settings. According to the official documentation, `-S` shows the settings as parsed from the configuration file (currently only the virtual host settings).

```sh
apachectl -S
```

6. To check only the version of the httpd executable, use the following. According to the official documentation, `-v` prints only the httpd version, then exits.

```sh
apachectl -v
```

7. Check whether the configuration file reads other files. The purpose is to learn which files, besides the main configuration file, hold the configuration that is in effect. According to the official documentation, `Include` and `IncludeOptional` are directives that read other configuration files from within a configuration file (<https://httpd.apache.org/docs/2.4/mod/core.html#include>). Put in `<path>` the configuration file decided in 2 (or its directory). The output lists the lines that contain `Include`, with the file name and the line number. If a file is pointed to (it may be a wildcard or a directory), make it `<path>` too and run 7 and 8 the same way. `-R` also follows symbolic links inside a directory (`grep(1)`: <https://man7.org/linux/man-pages/man1/grep.1.html>).

```sh
grep -Rni Include <path>
```

8. Check, with the context of the blocks, the access restrictions, the aliases and the HTTP protocol settings in the configuration files. The purpose is to print the facts that the directives in the configuration files decide, such as `Require` (allow or deny access), the `Alias` family (the mapping from URLs to the file system) and `Protocols` (the protocols to use). `<path>` is the same as in 7. The output lists, in file order, the opening and closing lines of blocks (`<Directory ...>`, `</Directory>`, `<Location ...>`, `<Files ...>`, `<VirtualHost ...>` and so on) and the lines that contain `Require`, `Alias` or `Protocols`, with the file name and the line number. The block a directive is in is found from the nearest opening line before it that is not yet closed (follow the opening and closing lines in line-number order). Directives inside `.htaccess` are not printed.

```sh
grep -RniE '</?(Directory|Location|Files|VirtualHost)|Require|Alias|Protocols' <path>
```

## distro.ja

Apache httpd を OS(ディストリビューション)のパッケージで入れている場合は、バージョン番号を上げずに修正だけを取り込む(バックポート)ことがあります。その場合、`apachectl -v` の版が修正版より古くても、修正済みのことがあります。つまり、版の数字だけでは修正済みかどうかを判断できません。ディストリのセキュリティトラッカーで、該当する CVE の対応状況(修正済みのパッケージの版)を確かめてください。

- Debian(パッケージ名 `apache2`): <https://security-tracker.debian.org/tracker/source-package/apache2>
- Ubuntu: <https://ubuntu.com/security/cves>
- Red Hat: <https://access.redhat.com/security/security-updates/>
- Amazon Linux: <https://alas.aws.amazon.com/>

パッケージ名・版の表記はディストリごとに異なります。ここにない OS は、その OS の公式のセキュリティ情報を確かめてください。

## distro.en

If Apache httpd was installed from an OS (distribution) package, the distribution may take in only the fix without raising the version number (a backport). In that case the version printed by `apachectl -v` can be older than the fixed version and still be fixed. So the version number alone cannot tell you whether it is fixed. Check the distribution's security tracker for the status of the CVE (the fixed package version).

- Debian (package name `apache2`): <https://security-tracker.debian.org/tracker/source-package/apache2>
- Ubuntu: <https://ubuntu.com/security/cves>
- Red Hat: <https://access.redhat.com/security/security-updates/>
- Amazon Linux: <https://alas.aws.amazon.com/>

Package names and version formats differ between distributions. For an OS not listed here, check that OS's official security information.

## sources

- `apachectl -V`: https://httpd.apache.org/docs/2.4/programs/httpd.html
- `apachectl -M`: https://httpd.apache.org/docs/2.4/programs/httpd.html
- `apachectl -v`: https://httpd.apache.org/docs/2.4/programs/httpd.html
- `apachectl -S`: https://httpd.apache.org/docs/2.4/programs/httpd.html
- `grep -Rni Include <path>`: https://man7.org/linux/man-pages/man1/grep.1.html
- `grep -RniE '</?(Directory|Location|Files|VirtualHost)|Require|Alias|Protocols' <path>`: https://man7.org/linux/man-pages/man1/grep.1.html
