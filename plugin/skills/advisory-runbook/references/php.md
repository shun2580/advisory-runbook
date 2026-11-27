# PHP のルール集

手順書の「1. 準備」のうち、PHP に固有の部分(設定ファイルの場所の特定・版の確認)と、ディストリのパッケージの分岐。
このファイルのコマンドは、公式ドキュメント(php.net の manual)で存在と意味を確かめたものだけである(確かめた日: 2026-11-27)。
このツールは利用者の環境に入らず、コマンドも実行しない。以下は、利用者が自分で確かめるための案内である。
環境への入り方(ECS・EC2・Docker)は `access.md` にある。

## commands

```sh
php --ini
php -v
php -m
```

## prepare.ja

### PHP の設定ファイルの場所と版の確認

環境に入ったあと(入り方は上の「環境への入り方」)、次を確かめます。

1. 読み込まれている設定ファイル(php.ini)と、追加で読み込まれる .ini の場所を確かめます。`Loaded Configuration File` が主の設定ファイル、`Scan for additional .ini files in` が追加の .ini を探すディレクトリです(`php --ini` は設定ファイルの名前と、走査するディレクトリを表示します)。

   ```sh
   php --ini
   ```

2. PHP の版と、実行ファイルの種類(SAPI)を確かめます。`php -v` は、SAPI の名前と、PHP と Zend の版を表示します。

   ```sh
   php -v
   ```

3. 読み込まれている拡張モジュールを確かめます。`php -m` は、組み込みの(読み込まれている)PHP と Zend のモジュールを一覧にします。

   ```sh
   php -m
   ```

#### FPM で動かしているときは、FPM 側も確かめる

`php --ini` が表示するのは、そのコマンドを実行した PHP(CLI)の設定です。公式の説明では、`--ini` は CLI でだけ使えるオプションです。PHP-FPM(Web から呼ばれる側)は、CLI とは別の ini を読むことがあります。公式の説明(https://www.php.net/manual/en/configuration.file.php)によると、PHP は主の設定ファイルを次の順で探します。まず、SAPI が php.ini の場所を指定していれば(例: Apache の `PHPIniDir`、CGI と CLI の `-c`)それを使います。指定がなければ、次の場所を順に探す道を作ります。環境変数 `PHPRC`、(Windows では)レジストリの `IniFilePath`、今の作業ディレクトリ(CLI のように探さない SAPI を除く。FPM では探されることがあります)、PHP の実行ファイルか SAPI モジュールのあるディレクトリ、コンパイル時の `--with-config-file-path` で指定したディレクトリ(Windows では Windows のディレクトリ)。この道の中で、`php-SAPI.ini` を先に探し、なければ `php.ini` を探します。SAPI の名前は、`php_sapi_name()`(https://www.php.net/manual/en/function.php-sapi-name.php)で分かります。追加の .ini は、環境変数 `PHP_INI_SCAN_DIR`、なければコンパイル時の `--with-config-file-scan-dir` で指定したディレクトリから読みます。

FPM が読む設定を表示する公式のコマンドは、php.net の manual では確かめられなかったため、ここにはコマンドを載せません。次の項目を、FPM の設定ファイルと起動の設定で確かめてください。

- FPM の設定ファイル(`php-fpm.conf` と、プールの設定ファイル)の場所と、`include` で読み込まれるファイル。FPM の設定は php.ini と同じ書式で、場所は環境(ディストリのパッケージ・Docker のイメージ・自分でビルドしたもの)で異なります。
- プールの設定の中の PHP の設定(`php_value`・`php_flag`・`php_admin_value`・`php_admin_flag`)。`php_admin_value` と `php_admin_flag` で決めた値は、`ini_set()` で上書きできません。`disable_functions` は、php.ini の値を上書きせず、追記されます。
- Web サーバー側の設定から渡される PHP の設定(例: nginx の `fastcgi_param PHP_VALUE`・`fastcgi_param PHP_ADMIN_VALUE`)。
- FPM を起動するプロセスの環境変数 `PHPRC` と `PHP_INI_SCAN_DIR`、および、`php-fpm-fcgi.ini`(SAPI の名 `fpm-fcgi` のついた ini。SAPI の名は `php_sapi_name()` で分かります。https://www.php.net/manual/en/function.php-sapi-name.php)があるかどうか。

## prepare.en

### Where PHP reads its settings, and how to check the version

After you get into the environment (see "How to get into the environment" above), check the following.

1. Find the configuration file (php.ini) that is loaded and the location of the additional .ini files. `Loaded Configuration File` is the main configuration file, and `Scan for additional .ini files in` is the directory that is scanned for additional .ini files (`php --ini` shows the names of the configuration files and the directories that are scanned).

   ```sh
   php --ini
   ```

2. Check the PHP version and the kind of executable (SAPI). `php -v` shows the name of the SAPI and the versions of PHP and Zend.

   ```sh
   php -v
   ```

3. Check the extension modules that are loaded. `php -m` lists the built-in (and loaded) PHP and Zend modules.

   ```sh
   php -m
   ```

#### When PHP runs under FPM, check the FPM side too

What `php --ini` shows is the configuration of the PHP (CLI) that ran the command. According to the official description, `--ini` is an option that is available only in the CLI. PHP-FPM (the side that is called from the web) may read a different ini from the CLI. According to the official description (https://www.php.net/manual/en/configuration.file.php), PHP locates the main configuration file in this order. If the active SAPI provides a specific php.ini path override, that is used (for example `PHPIniDir` in Apache, or `-c` in CGI and CLI). Otherwise PHP builds a search path from these places: the environment variable `PHPRC`; (on Windows) the path set in the registry (`IniFilePath`); the current working directory (except for SAPIs that disable this, such as the CLI; FPM may look there); the directory of the PHP executable or SAPI module; and the directory given by the compile-time option `--with-config-file-path` (on Windows, the Windows directory). In that search path it looks for `php-SAPI.ini` first and then for `php.ini`. The SAPI name can be determined with `php_sapi_name()` (https://www.php.net/manual/en/function.php-sapi-name.php). Additional .ini files are read from the directory in the environment variable `PHP_INI_SCAN_DIR`, or, if it is not set, from the directory given by the compile-time option `--with-config-file-scan-dir`.

The php.net manual has no official command that shows the configuration FPM reads, so no command is listed here. Check the following in the FPM configuration files and in how FPM is started.

- The location of the FPM configuration files (`php-fpm.conf` and the pool configuration files) and the files read through `include`. FPM configuration uses the same syntax as php.ini, and the location differs by environment (distribution package, Docker image, or your own build).
- The PHP settings in the pool configuration (`php_value`, `php_flag`, `php_admin_value`, `php_admin_flag`). Values set with `php_admin_value` and `php_admin_flag` cannot be overridden with `ini_set()`. `disable_functions` does not overwrite the php.ini value; it is appended.
- PHP settings passed from the web server configuration (for example nginx `fastcgi_param PHP_VALUE` and `fastcgi_param PHP_ADMIN_VALUE`).
- The environment variables `PHPRC` and `PHP_INI_SCAN_DIR` of the process that starts FPM, and whether a `php-fpm-fcgi.ini` (an ini named after the SAPI name `fpm-fcgi`; the SAPI name can be determined with `php_sapi_name()`, see https://www.php.net/manual/en/function.php-sapi-name.php) exists.

## distro.ja

### ディストリのパッケージで PHP を入れている場合

apt などディストリのパッケージで入れた PHP は、バージョン番号を上げずに、修正だけを取り込む(バックポート)ことがあります。その場合、`php -v` の版が、アドバイザリの「修正バージョン」より古く見えても、修正は取り込み済みのことがあります。つまり、版の数字だけでは判断できません。

ディストリのパッケージで入れたものは、版の数字ではなく、ディストリのセキュリティトラッカーで、その CVE の状態を確かめてください。使っているディストリのリリース(例: Debian の bookworm、Ubuntu の 22.04)と、PHP のパッケージ(ソースパッケージ名はディストリや版で異なります。例: Debian の bookworm は `php8.2`)で引きます。トラッカーは、リリースごとに、パッケージの版と状態(修正済み・脆弱・影響なしなど)を示します。

- Debian: <https://security-tracker.debian.org/tracker/> (CVE 番号で引くときは `https://security-tracker.debian.org/tracker/<CVE-ID>`)
- Ubuntu: <https://ubuntu.com/security/cves> (CVE 番号で引くときは `https://ubuntu.com/security/<CVE-ID>`)
- Red Hat Enterprise Linux: <https://access.redhat.com/security/security-updates/cve> (CVE 番号で引くときは `https://access.redhat.com/security/cve/<CVE-ID>`)
- Amazon Linux: <https://alas.aws.amazon.com/> (CVE 番号で引くときは `https://alas.aws.amazon.com/cve/html/<CVE-ID>.html`)

上にないディストリは、そのディストリの公式のセキュリティ情報で確かめてください。php.net のソースから自分でビルドしたものは、ディストリのトラッカーの対象ではありません(版の数字で判断します)。

## distro.en

### When PHP is installed from a distribution package

PHP installed from a distribution package, such as with apt, may take in only the fix without raising the version number (a backport). In that case, the version shown by `php -v` may look older than the "fixed version" in the advisory even though the fix is already included. So the version number alone does not settle it.

For PHP installed from a distribution package, check the state of the CVE in the distribution's security tracker instead of the version number. Look it up with the release of your distribution (for example Debian bookworm, Ubuntu 22.04) and the PHP package (the source package name differs by distribution and version; for example Debian bookworm uses `php8.2`). The tracker shows, for each release, the package version and its state (fixed, vulnerable, not affected, and so on).

- Debian: <https://security-tracker.debian.org/tracker/> (to look up by CVE number, `https://security-tracker.debian.org/tracker/<CVE-ID>`)
- Ubuntu: <https://ubuntu.com/security/cves> (to look up by CVE number, `https://ubuntu.com/security/<CVE-ID>`)
- Red Hat Enterprise Linux: <https://access.redhat.com/security/security-updates/cve> (to look up by CVE number, `https://access.redhat.com/security/cve/<CVE-ID>`)
- Amazon Linux: <https://alas.aws.amazon.com/> (to look up by CVE number, `https://alas.aws.amazon.com/cve/html/<CVE-ID>.html`)

For a distribution not listed above, check the distribution's own official security information. A build you made yourself from the php.net source is not covered by a distribution's tracker (judge by the version number).

## sources

- `php --ini`: https://www.php.net/manual/en/features.commandline.options.php
- `php -v`: https://www.php.net/manual/en/features.commandline.options.php
- `php -m`: https://www.php.net/manual/en/features.commandline.options.php
