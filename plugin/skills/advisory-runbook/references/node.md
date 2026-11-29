# Node.js のルール集

手順書の「1. 準備」のうち、Node.js に固有の部分(版の確認)と、ディストリのパッケージの分岐。
このファイルのコマンドは、公式ドキュメントで存在と意味を確かめたものだけである。確かめたのは公式の頁の本文で、コマンドは実行していない。
`node -v`・`node -p process.versions` は nodejs.org の API 文書で確かめた(確かめた日: 2026-11-27)。
`node -p process.platform` は nodejs.org の API 文書(`-p` は CLI の頁、`process.platform` は process の頁)で、`cat -v /proc/<pid>/cmdline`・`grep -z '^NODE_OPTIONS=' /proc/<pid>/environ`・`printenv NODE_OPTIONS` は man7.org の Linux man-pages(proc_pid_cmdline(5)・proc_pid_environ(5)・grep(1)・cat(1)・printenv(1))で確かめた(確かめた日時: 2026-11-30 08:02〜08:11 JST。頁の URL は末尾の `## sources`)。
このツールは利用者の環境に入らず、コマンドも実行しない。以下は、利用者が自分で確かめるための案内である。
環境への入り方(ECS・EC2・Docker)は `access.md` にある。

動いている Node.js のプロセスの起動の引数と `NODE_OPTIONS` を出すために足したコマンドの扱い:

- `node -p process.execArgv` は採らない。これは、今打った別の `node` の起動の引数を出す(nodejs.org の `process.execArgv` の説明は「その Node.js のプロセスが起動したときに渡された」引数)ので、動いているアプリの引数にならない。
- 採った物
  - `cat -v /proc/<pid>/cmdline`: 動いているプロセスの起動の引数(`--experimental-permission`・`--allow-fs-read` など、Node.js の旗を含む)を読む。`/proc/<pid>/cmdline` は「プロセスの完全なコマンドライン」を持つ読み取り専用のファイルで、引数は NUL で区切られる(proc_pid_cmdline(5))。`cat` の `-v` は、NUL を `^@` のように見せる(cat(1))。前提: Linux。`<pid>` は、動いている `node` のプロセスの番号で、利用者が自分の環境で決める(このツールは決め方のコマンドを載せない。公式の頁で確かめていないため)。
  - `grep -z '^NODE_OPTIONS=' /proc/<pid>/environ`: 動いているプロセスの、起動した時点の環境変数のうち `NODE_OPTIONS` の行だけを出す。`/proc/<pid>/environ` は、プロセスが `execve(2)` で起動したときの環境を持ち、その後にプロセスが環境を変えても反映されない(proc_pid_environ(5))。項目は NUL で区切られており、`-z` は入出力を NUL で終わる行として扱う(grep(1))ので、一致した 1 項目だけが出る。ほかの環境変数(秘密の値を含みうる)は出さない。出力は NUL で終わるので、行末に改行は付かない。何も出なければ、起動した時点の環境に `NODE_OPTIONS` が無い。このファイルを読む許可は、`ptrace` のアクセスの検査に従う(proc_pid_environ(5))。前提: Linux。`<pid>` は上と同じ。
  - `printenv NODE_OPTIONS`: コマンドを打った shell の環境の `NODE_OPTIONS` の値を出す(printenv(1))。動いているアプリの環境ではなく、今の shell の環境であることに注意する。
  - `node -p process.platform`: その `node` が、どの OS 向けにコンパイルされたかを出す(`win32` かどうかなど。nodejs.org の `process.platform` の説明)。`-p` は、渡した式を評価して結果を表示する。
- `NODE_OPTIONS` は、nodejs.org の説明では、空白で区切った Node.js の旗の並びで、コマンドラインの旗より前に解釈される(コマンドラインの旗がそれを上書きする、または重なる)。したがって、起動の引数と `NODE_OPTIONS` の両方を見ないと、旗が効いているかは判断できない。

コマンドの書き方(製品をまたぐ決め。理由は、同じ確認が回ごとに別の字で書かれ、一覧との照合で「未検証」になったり、読む人が別のコマンドと見たりするのを防ぐため):

- 設定やコードの中身を探す `grep` は、旗を `-rn`・`-rniE` のように 1 つにまとめ、並びは `r`(または `R`)・`n`・`i`・`E` の順にする。パターンの次に探す場所を置く。
- パターンが英数字・`_`・`.`・`/`・`-` だけなら引用符で囲まない。それ以外の字(`|`・`^`・`(`・`=`・空白・`*` など)を含むなら、単一引用符 `'...'` で囲む(二重引用符は使わない)。`-` で始まるパターン(例: `--allow-fs-read`)は、その前に `--` を置き、引用符では囲まない(`grep -rn -- --allow-fs-read .`)。
- Node.js の基本の確かめは `node -v`(版)・`node -p process.versions`(同梱の依存物の版)・`node -p process.platform`(OS)で、この字のまま使う。

## commands

```sh
node -v
node -p process.versions
node -p process.platform
cat -v /proc/<pid>/cmdline
grep -z '^NODE_OPTIONS=' /proc/<pid>/environ
printenv NODE_OPTIONS
```

## prepare.ja

### Node.js の版の確認

環境に入ったあと(入り方は上の「環境への入り方」)、次を確かめます。Node.js は設定ファイルの場所を探す必要がなく、確かめるのは版です。

1. Node.js の版を確かめます。`node -v` は Node.js の版を表示します。

   ```sh
   node -v
   ```

2. Node.js と、同梱されている依存物の版を一覧で確かめます。`node -p` は、渡した式を評価して結果を表示します。`process.versions` は、Node.js と、その依存物の版の文字列を並べたオブジェクトです(`node` が Node.js の版、`v8` が V8 の版、`modules` が ABI の版)。

   ```sh
   node -p process.versions
   ```

3. Node.js がどの OS 向けか(`win32` かどうかなど)を確かめます。`process.platform` は、その Node.js のバイナリがコンパイルされた OS の名前を返します(`aix`・`darwin`・`freebsd`・`linux`・`openbsd`・`sunos`・`win32` など)。

   ```sh
   node -p process.platform
   ```

#### 動いているアプリが、どの旗で起動されているか

`node -v` などは、いま打った別の `node` の情報です。動いているアプリが Node.js の旗(たとえば permission model の旗)で起動されているかは、そのプロセスの起動の引数と、環境変数 `NODE_OPTIONS` で決まります。公式の説明では、`NODE_OPTIONS` の旗はコマンドラインの旗より前に解釈され、コマンドラインの旗がそれを上書きするか、重なります(<https://nodejs.org/docs/latest/api/cli.html>)。起動の引数と `NODE_OPTIONS` の両方を確かめてください。以下の 3 つの前提は、Linux であることです。`<pid>` には、動いている `node` のプロセスの番号を、あなたが自分の環境で決めて入れます(この手順書は、番号の決め方のコマンドを載せません)。

1. 動いているプロセスの起動の引数を確かめます。目的は、そのプロセスが、確かめたい旗(例: `--experimental-permission`・`--allow-fs-read`・`--allow-fs-write`)で起動されているかを知ることです。`/proc/<pid>/cmdline` は、プロセスの完全なコマンドラインを持つ読み取り専用のファイルで、引数は NUL で区切られています(`proc_pid_cmdline(5)`: <https://man7.org/linux/man-pages/man5/proc_pid_cmdline.5.html>)。`cat` の `-v` は、NUL を `^@` のように見せます。

   ```sh
   cat -v /proc/<pid>/cmdline
   ```

2. 動いているプロセスが起動した時点の環境変数のうち、`NODE_OPTIONS` だけを確かめます。目的は、旗が起動の引数ではなく `NODE_OPTIONS` で渡されていないかを知ることです。`/proc/<pid>/environ` は、プロセスが起動したときの環境を持ち、その後にプロセスが環境を変えても反映されません(`proc_pid_environ(5)`: <https://man7.org/linux/man-pages/man5/proc_pid_environ.5.html>)。項目は NUL で区切られており、`grep` の `-z` は入出力を NUL で終わる行として扱うので(`grep(1)`: <https://man7.org/linux/man-pages/man1/grep.1.html>)、`NODE_OPTIONS` の 1 項目だけが出ます。ほかの環境変数は出ません。出力は NUL で終わるので、行末に改行は付きません。何も出なければ、起動した時点の環境に `NODE_OPTIONS` はありません。このファイルを読めるかどうかは、プロセスを調べる許可に従います(同じユーザーか、権限のあるユーザーで打ちます)。

   ```sh
   grep -z '^NODE_OPTIONS=' /proc/<pid>/environ
   ```

3. いま入っている shell の環境の `NODE_OPTIONS` を確かめます。`printenv` は、指定した環境変数の値を表示します(`printenv(1)`: <https://man7.org/linux/man-pages/man1/printenv.1.html>)。これは、あなたが打った shell の環境で、動いているアプリの環境ではありません。アプリの環境は 2 で確かめます。

   ```sh
   printenv NODE_OPTIONS
   ```

## prepare.en

### Check the Node.js version

After you get into the environment (see "How to get into the environment" above), check the following. For Node.js you do not need to look for configuration files; what you check is the version.

1. Check the version of Node.js. `node -v` prints the version of Node.js.

   ```sh
   node -v
   ```

2. List the versions of Node.js and the dependencies bundled with it. `node -p` evaluates the expression it is given and prints the result. `process.versions` is an object that lists the version strings of Node.js and its dependencies (`node` is the Node.js version, `v8` the V8 version, `modules` the ABI version).

   ```sh
   node -p process.versions
   ```

3. Check which OS this Node.js is for (for example whether it is `win32`). `process.platform` returns the name of the operating system the Node.js binary was compiled for (`aix`, `darwin`, `freebsd`, `linux`, `openbsd`, `sunos`, `win32` and so on).

   ```sh
   node -p process.platform
   ```

#### With which flags the running application was started

`node -v` and the like give information about the other `node` you have just run. Whether the running application was started with a Node.js flag (for example a permission model flag) is decided by the arguments that process was started with and by the environment variable `NODE_OPTIONS`. According to the official description, the flags in `NODE_OPTIONS` are interpreted before the command-line flags, and the command-line flags override them or add to them (<https://nodejs.org/docs/latest/api/cli.html>). Check both the start-up arguments and `NODE_OPTIONS`. The premise of the following three is that you are on Linux. Put in `<pid>` the number of the running `node` process, which you decide in your own environment (this runbook lists no command for finding it).

1. Check the arguments the running process was started with. The purpose is to learn whether the process was started with the flag you want to check (for example `--experimental-permission`, `--allow-fs-read`, `--allow-fs-write`). `/proc/<pid>/cmdline` is a read-only file that holds the complete command line of the process, and its arguments are separated by NUL bytes (`proc_pid_cmdline(5)`: <https://man7.org/linux/man-pages/man5/proc_pid_cmdline.5.html>). The `-v` of `cat` shows a NUL as `^@`.

   ```sh
   cat -v /proc/<pid>/cmdline
   ```

2. Check only `NODE_OPTIONS` among the environment variables the running process had when it started. The purpose is to learn whether a flag was passed through `NODE_OPTIONS` instead of the start-up arguments. `/proc/<pid>/environ` holds the environment the process was started with, and later changes the process makes to its environment are not reflected (`proc_pid_environ(5)`: <https://man7.org/linux/man-pages/man5/proc_pid_environ.5.html>). The entries are separated by NUL bytes, and the `-z` of `grep` treats input and output as lines ended by a NUL byte (`grep(1)`: <https://man7.org/linux/man-pages/man1/grep.1.html>), so only the one entry `NODE_OPTIONS` is printed. No other environment variable is printed. The output ends with a NUL byte, so no newline follows it. If nothing is printed, `NODE_OPTIONS` was not in the environment the process started with. Whether you can read this file depends on the permission to inspect the process (run the command as the same user or as a user with enough privilege).

   ```sh
   grep -z '^NODE_OPTIONS=' /proc/<pid>/environ
   ```

3. Check `NODE_OPTIONS` in the environment of the shell you are in now. `printenv` prints the value of the environment variable you name (`printenv(1)`: <https://man7.org/linux/man-pages/man1/printenv.1.html>). This is the environment of the shell you ran it in, not that of the running application. Check the application's environment with 2.

   ```sh
   printenv NODE_OPTIONS
   ```

## distro.ja

### ディストリのパッケージで Node.js を入れている場合

Node.js は、nodejs.org の公式の配布物(<https://nodejs.org/en/download>)や Docker の公式イメージ(<https://hub.docker.com/_/node>)で入れることもあり、その場合は `node -v` の版を、アドバイザリの「修正バージョン」と比べます。一方、apt などディストリのパッケージで入れた Node.js は、バージョン番号を上げずに、修正だけを取り込む(バックポート)ことがあります。その場合、`node -v` の版が「修正バージョン」より古く見えても、修正は取り込み済みのことがあり、版の数字だけでは判断できません。

ディストリのパッケージで入れたものは、版の数字ではなく、ディストリのセキュリティトラッカーで、その CVE の状態を確かめてください。使っているディストリのリリース(例: Debian の bookworm、Ubuntu の 22.04)と、Node.js のパッケージ(例: Debian のソースパッケージ名は `nodejs`)で引きます。トラッカーは、リリースごとに、パッケージの版と状態(修正済み・脆弱・影響なしなど)を示します。

- Debian: <https://security-tracker.debian.org/tracker/> (CVE 番号で引くときは `https://security-tracker.debian.org/tracker/<CVE-ID>`)
- Ubuntu: <https://ubuntu.com/security/cves> (CVE 番号で引くときは `https://ubuntu.com/security/<CVE-ID>`)
- Red Hat Enterprise Linux: <https://access.redhat.com/security/security-updates/cve> (CVE 番号で引くときは `https://access.redhat.com/security/cve/<CVE-ID>`)
- Amazon Linux: <https://alas.aws.amazon.com/> (CVE 番号で引くときは `https://alas.aws.amazon.com/cve/html/<CVE-ID>.html`)

上にないディストリは、そのディストリの公式のセキュリティ情報で確かめてください。

## distro.en

### When Node.js is installed from a distribution package

Node.js can also be installed from the official distribution at nodejs.org (<https://nodejs.org/en/download>) or from the official Docker image (<https://hub.docker.com/_/node>). In that case, compare the version from `node -v` with the "fixed version" in the advisory. On the other hand, Node.js installed from a distribution package, such as with apt, may take in only the fix without raising the version number (a backport). In that case, the version shown by `node -v` may look older than the "fixed version" even though the fix is already included, and the version number alone does not settle it.

For Node.js installed from a distribution package, check the state of the CVE in the distribution's security tracker instead of the version number. Look it up with the release of your distribution (for example Debian bookworm, Ubuntu 22.04) and the Node.js package (for example the Debian source package name is `nodejs`). The tracker shows, for each release, the package version and its state (fixed, vulnerable, not affected, and so on).

- Debian: <https://security-tracker.debian.org/tracker/> (to look up by CVE number, `https://security-tracker.debian.org/tracker/<CVE-ID>`)
- Ubuntu: <https://ubuntu.com/security/cves> (to look up by CVE number, `https://ubuntu.com/security/<CVE-ID>`)
- Red Hat Enterprise Linux: <https://access.redhat.com/security/security-updates/cve> (to look up by CVE number, `https://access.redhat.com/security/cve/<CVE-ID>`)
- Amazon Linux: <https://alas.aws.amazon.com/> (to look up by CVE number, `https://alas.aws.amazon.com/cve/html/<CVE-ID>.html`)

For a distribution not listed above, check the distribution's own official security information.

## sources

- `node -v`: https://nodejs.org/docs/latest/api/cli.html
- `node -p process.versions`: https://nodejs.org/docs/latest/api/process.html
- `node -p process.platform`: https://nodejs.org/docs/latest/api/process.html
- `cat -v /proc/<pid>/cmdline`: https://man7.org/linux/man-pages/man5/proc_pid_cmdline.5.html
- `grep -z '^NODE_OPTIONS=' /proc/<pid>/environ`: https://man7.org/linux/man-pages/man5/proc_pid_environ.5.html
- `printenv NODE_OPTIONS`: https://man7.org/linux/man-pages/man1/printenv.1.html
