# Node.js のルール集

手順書の「1. 準備」のうち、Node.js に固有の部分(版の確認)と、ディストリのパッケージの分岐。
このファイルのコマンドは、公式ドキュメント(nodejs.org の API 文書)で存在と意味を確かめたものだけである(確かめた日: 2026-11-27)。
このツールは利用者の環境に入らず、コマンドも実行しない。以下は、利用者が自分で確かめるための案内である。
環境への入り方(ECS・EC2・Docker)は `access.md` にある。

## commands

```sh
node -v
node -p process.versions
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
