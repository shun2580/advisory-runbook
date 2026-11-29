# PHP のルール集

手順書の「1. 準備」のうち、PHP に固有の部分(設定ファイルの場所の特定・版の確認)と、ディストリのパッケージの分岐。
このファイルのコマンドは、公式ドキュメントで存在と意味を確かめたものだけである。確かめたのは公式の頁の本文で、コマンドは実行していない。
`php --ini`・`php -v`・`php -m` は php.net の manual で確かめた(確かめた日: 2026-11-27)。
`cat -v /proc/<pid>/cmdline` と `grep -RniE ... <path>` は、man7.org の Linux man-pages と grep(1) の頁で確かめた(確かめた日時: 2026-11-30 08:02〜08:11 JST。頁の URL は末尾の `## sources`)。
このツールは利用者の環境に入らず、コマンドも実行しない。以下は、利用者が自分で確かめるための案内である。
環境への入り方(ECS・EC2・Docker)は `access.md` にある。

FPM のプールの設定(`catch_workers_output` など)を出すために足したコマンドの扱い:

- 採った物
  - `cat -v /proc/<pid>/cmdline`: 動いているプロセスの起動の引数を読む。`/proc/<pid>/cmdline` は「プロセスの完全なコマンドライン」を持つ読み取り専用のファイルで、引数は NUL で区切られる(proc_pid_cmdline(5))。`cat` の `-v` は表示できない文字を `^` の記法で見せるので、区切りの NUL は `^@` と見える(cat(1))。前提: Linux。`<pid>` は php-fpm の親プロセスの番号で、利用者が自分の環境で決める。このツールは決め方のコマンドを載せない(公式の頁で確かめていないため)。
  - `grep -RniE '^\[|include|catch_workers_output' <path>`: FPM の設定のファイル(`php-fpm.conf` とプールの設定)を読み、プールの見出し `[名前]`・`include` の行・`catch_workers_output` の行を、ファイル名と行番号つきで出す(grep(1))。どのプールの設定かは、直前の見出しで分かる。`include` の行は、読み込まれる別のファイルを探す手がかりである。`-R` は、ディレクトリの中のシンボリックリンクもたどる(`-r` はコマンドラインに書いたものしかたどらない。grep(1))。行頭が `;` の行は、php.ini と同じ書式ではコメントである(php.net の ini の書式の説明)。前提: `<path>` は FPM の設定のファイルまたはディレクトリ(場所は環境で異なる)。
- 採らなかった物
  - `php-fpm -t` と `php-fpm -tt`(設定を試して終了する・`-tt` は設定を表示して終了する): php.net の manual には載っていない。PHP のソースの man page(`php-fpm(8)`、https://github.com/php/php-src/blob/master/sapi/fpm/php-fpm.8.in)に載っているが、書き込みをしないとは書かれていない。同じリポジトリのソース(`sapi/fpm/fpm/fpm_conf.c`・`fpm_stdio.c`。2026-11-30 に読んだ master の版)は、設定の検査の途中で、`error_log` がファイルならそれを `O_CREAT` で開き、プールの `slowlog` も `O_CREAT` で開く。無ければファイルを作りうるので、「読むだけ」と確かめられず、採らない。`-tt` の出力には、プールの `env[...]` の値も含まれ、秘密の値が出うる。
  - 公式の頁で確かめられなかった、プロセスの一覧を出すコマンド(親プロセスの番号の決め方): 載せない。

コマンドの書き方(製品をまたぐ決め。理由は、同じ確認が回ごとに別の字で書かれ、一覧との照合で「未検証」になったり、読む人が別のコマンドと見たりするのを防ぐため):

- 設定の中身を探す `grep` は、旗を `-rn`・`-RniE` のように 1 つにまとめ、並びは `r`(または `R`)・`n`・`i`・`E` の順にする。パターンの次に探す場所を置く。
- パターンが英数字・`_`・`.`・`/`・`-` だけなら引用符で囲まない。それ以外の字(`|`・`^`・`[`・空白・`*` など)を含むなら、単一引用符 `'...'` で囲む(二重引用符は使わない)。`-` で始まるパターンは、その前に `--` を置く。
- PHP の基本の確かめは `php -v`(版と SAPI)・`php --ini`(設定ファイルの場所)・`php -m`(モジュール)で、この字のまま使う。

## commands

```sh
php --ini
php -v
php -m
cat -v /proc/<pid>/cmdline
grep -RniE '^\[|include|catch_workers_output' <path>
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

FPM に、自分が読んでいる設定を表示させる公式のコマンドは、読むだけと確かめられなかったため、ここには載せません。代わりに、次の 2 つで、FPM の設定のファイルを直接読みます。

1. FPM の親プロセスの起動の引数を確かめます。目的は、FPM が、設定のファイルの場所などを起動の引数で指定されていないかを知ることです。`/proc/<pid>/cmdline` は、プロセスの完全なコマンドラインを持つ読み取り専用のファイルで、引数は NUL で区切られています(`proc_pid_cmdline(5)`: <https://man7.org/linux/man-pages/man5/proc_pid_cmdline.5.html>)。`cat` の `-v` は、NUL を `^@` のように見せます。前提は、Linux であることと、`<pid>` に php-fpm の親プロセスの番号を、あなたが自分の環境で決めて入れることです(この手順書は、番号の決め方のコマンドを載せません)。

   ```sh
   cat -v /proc/<pid>/cmdline
   ```

2. FPM の設定のファイルを読み、プールごとの設定を確かめます。目的は、プールの `catch_workers_output`(ワーカーの標準出力と標準エラーを、主のエラーログへ転送するか。既定は no。php.net の説明による)のように、プールの設定で決まる事実を、判定に使うために出すことです。`<path>` に、FPM の設定のファイル(`php-fpm.conf`)か、プールの設定のあるディレクトリを入れます。出力は、ファイル名と行番号つきで、プールの見出し `[名前]`、`include` の行、`catch_workers_output` の行が、ファイルの順に並びます。ある設定がどのプールのものかは、その行より前の、いちばん近い `[名前]` の行で分かります。`include` の行があれば、そこで指されたファイルも同じコマンドで読みます。行頭が `;` の行は、php.ini と同じ書式ではコメントで、効いていません。`-R` は、ディレクトリの中のシンボリックリンクもたどります(`grep(1)`: <https://man7.org/linux/man-pages/man1/grep.1.html>)。出力に `catch_workers_output` の行が無いプールは、設定が書かれていないので、既定の値(no)になります(php.net の説明)。

   ```sh
   grep -RniE '^\[|include|catch_workers_output' <path>
   ```

このコマンドが出すのは、設定のファイルに書かれた値だけです。次の項目を、FPM の設定ファイルと起動の設定で確かめてください。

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

There is no official command that makes FPM show the configuration it reads and that is confirmed to be read-only, so none is listed here. Instead, the following two commands read the FPM configuration files directly.

1. Check the arguments the FPM master process was started with. The purpose is to learn whether FPM was told the location of its configuration file, or anything else, in its start-up arguments. `/proc/<pid>/cmdline` is a read-only file that holds the complete command line of the process, and its arguments are separated by NUL bytes (`proc_pid_cmdline(5)`: <https://man7.org/linux/man-pages/man5/proc_pid_cmdline.5.html>). The `-v` of `cat` shows a NUL as `^@`. The premises are that you are on Linux and that you decide, in your own environment, the number of the php-fpm master process to put in `<pid>` (this runbook lists no command for finding it).

   ```sh
   cat -v /proc/<pid>/cmdline
   ```

2. Read the FPM configuration files and check the settings of each pool. The purpose is to print a fact that the pool configuration decides, such as a pool's `catch_workers_output` (whether the worker's stdout and stderr are redirected into the main error log; the default is no, according to php.net), so that it can be used for the judgement. Put the FPM configuration file (`php-fpm.conf`) or the directory that holds the pool configuration files in `<path>`. The output has the file name and the line number, and lists the pool headings `[name]`, the `include` lines and the `catch_workers_output` lines in file order. The pool a setting belongs to is the nearest `[name]` line before it. If there is an `include` line, read the file it points to with the same command. A line that begins with `;` is a comment in the php.ini syntax and has no effect. `-R` also follows symbolic links inside a directory (`grep(1)`: <https://man7.org/linux/man-pages/man1/grep.1.html>). A pool that has no `catch_workers_output` line in the output has no value written, so it has the default (no) (according to php.net).

   ```sh
   grep -RniE '^\[|include|catch_workers_output' <path>
   ```

This command prints only the values written in the configuration files. Check the following in the FPM configuration files and in how FPM is started.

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
- `cat -v /proc/<pid>/cmdline`: https://man7.org/linux/man-pages/man5/proc_pid_cmdline.5.html
- `grep -RniE '^\[|include|catch_workers_output' <path>`: https://man7.org/linux/man-pages/man1/grep.1.html
