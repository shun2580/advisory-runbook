# Apache httpd のルール集

「1. 準備」の Apache httpd の部分と、確認コマンドの一覧。対象は 2.4 系。
このファイルのコマンドは、httpd.apache.org の 2.4 の公式ドキュメントで存在と意味を確かめたものだけである(確かめた日: 2026-11-27)。
このツールは利用者の環境に入らず、コマンドも実行しない。以下は、利用者が自分で確かめるための案内である。

## commands

```sh
apachectl -V
apachectl -M
apachectl -v
apachectl -S
```

## prepare.ja

### Apache httpd の設定ファイルの場所の特定

以下は、あなたが自分の環境で設定ファイルの場所を調べるための案内です。コマンドは、Apache httpd が動いている環境(コンテナの中、またはサーバー)に入って実行します。環境への入り方は上の「環境への入り方」を参照してください。

`apachectl` は、公式の説明では、受け取った引数をそのまま `httpd` に渡して動かせます(`apachectl` の説明: <https://httpd.apache.org/docs/2.4/docs/manual/programs/apachectl.html>)。以下の引数の意味は `httpd` の説明(<https://httpd.apache.org/docs/2.4/docs/manual/programs/httpd.html>)によります。環境によっては `apachectl` の代わりに別の名前のコマンド(`httpd` など)が入っていることがあります。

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

## prepare.en

### Locating the Apache httpd configuration file

The following is a guide for finding the configuration file in your own environment. Run the commands after getting into the environment where Apache httpd is running (inside the container, or on the server). For how to get in, see "How to get into the environment" above.

According to the official documentation, `apachectl` can pass the arguments it receives straight through to `httpd` (about `apachectl`: <https://httpd.apache.org/docs/2.4/docs/manual/programs/apachectl.html>). The meaning of the arguments below follows the `httpd` documentation (<https://httpd.apache.org/docs/2.4/docs/manual/programs/httpd.html>). Depending on the environment, a command with another name (such as `httpd`) may be installed instead of `apachectl`.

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

## distro.ja

Apache httpd を OS(ディストリビューション)のパッケージで入れている場合は、バージョン番号を上げずに修正だけを取り込む(バックポート)ことがあります。その場合、`apachectl -v` の版が修正版より古くても、修正済みのことがあります。つまり、版の数字だけでは修正済みかどうかを判断できません。ディストリのセキュリティトラッカーで、該当する CVE の対応状況(修正済みのパッケージの版)を確かめてください。

- Debian(パッケージ名 `apache2`): <https://security-tracker.debian.org/tracker/source-package/apache2>
- Ubuntu: <https://ubuntu.com/security/cves>
- Red Hat: <https://access.redhat.com/security/security-updates/>
- Amazon Linux: <https://alas.aws.amazon.com/>

パッケージ名・版の表記はディストリごとに異なります。ここにない OS は、その OS の公式のセキュリティ情報を確かめてください。

## distro.en

If Apache httpd was installed from an OS (distribution) package, the distribution may take in only the fix without raising the version number (a backport). In that case the version printed by `apachectl -v` can be older than the fixed version and still be fixed; conversely, the version number alone cannot tell you whether it is fixed. Check the distribution's security tracker for the status of the CVE (the fixed package version).

- Debian (package name `apache2`): <https://security-tracker.debian.org/tracker/source-package/apache2>
- Ubuntu: <https://ubuntu.com/security/cves>
- Red Hat: <https://access.redhat.com/security/security-updates/>
- Amazon Linux: <https://alas.aws.amazon.com/>

Package names and version formats differ between distributions. For an OS not listed here, check that OS's official security information.

## sources

- `apachectl -V`: https://httpd.apache.org/docs/2.4/docs/manual/programs/httpd.html
- `apachectl -M`: https://httpd.apache.org/docs/2.4/docs/manual/programs/httpd.html
- `apachectl -v`: https://httpd.apache.org/docs/2.4/docs/manual/programs/httpd.html
- `apachectl -S`: https://httpd.apache.org/docs/2.4/docs/manual/programs/httpd.html
