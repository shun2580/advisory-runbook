# ルール集のファイルの形

ルール集は、手順書の「1. 準備」と「確かめたコマンドの一覧」の元である。人が読む Markdown であり、
スクリプト(`src/advisory_runbook/runbook/rules.py`)が**機械的に**読む。形が崩れていれば、読み込みが
`RulesError` で失敗する(手順書は作られない)。

## 置き場とファイル

`plugin/skills/advisory-runbook/references/` の下に次のファイルを置く(置き場は変わることがある。
`load_rules(directory)` に渡すフォルダで決まる)。

| ファイル | 内容 |
| --- | --- |
| `nginx.md`・`apache.md`・`php.md`・`node.md` | 製品ごとの準備・コマンド・ディストリの分岐 |
| `access.md` | 環境への入り方(ECS・EC2・Docker の 3 通り)。4 製品で同じ文なので 1 つにまとめ、製品のものと合わせて使う |

## 見出し(## の 2 段目)

`##` の見出しは、次の名前を字のとおり、この順に置く。**他の `##` は置かない**(大文字小文字も違えない)。
`#` の題と、各節の中の `###` 以下は自由。最初の `##` より前の文章は読まれない。

| 製品ごとのファイル | `access.md` |
| --- | --- |
| `## commands` | `## commands` |
| `## prepare.ja` | `## prepare.ja` |
| `## prepare.en` | `## prepare.en` |
| `## distro.ja` | (置かない) |
| `## distro.en` | (置かない) |
| `## sources` | `## sources` |

コードブロックの中の `##` は見出しではない。

### commands

確かめたコマンドの一覧。

- `sh` のコードブロック(```` ```sh ````)が**ちょうど 1 つ**。`bash` など別の言語名は不可。ブロックの外の説明の文は書いてよい。
- 1 行に 1 コマンド。空行・注釈(`#` で始まる行)・行末の `\`(複数行にまたがる書き方)は不可。同じコマンド(空白の違いを除いて)が 2 回あるのも不可。1 つ以上は要る。
- 値を入れる所は `<cluster>` のように `<小文字の名>` で書く。
- 入れてよいのは、**公式ドキュメントで存在と意味を確かめた、読むだけ(設定や状態を変えない)コマンド**だけ。

### prepare.ja・prepare.en

手順書の「1. 準備」に、そのまま写す Markdown(日本語・英語)。空であってはならない。

### distro.ja・distro.en

ディストリのパッケージの分岐の 1 段(日本語・英語)。製品ごとのファイルだけに置く。空であってはならない。

### sources

`commands` の各コマンドに 1 行ずつ、公式の URL を付ける。

```
- `<コマンド>`: <公式の URL>
```

- `commands` と**1 対 1**(URL の無いコマンドも、一覧に無いコマンドも不可)。同じコマンドを 2 回書くのも不可。
- URL は `http://` か `https://` で始める。空行以外にこの形でない行は置けない。

## コマンドの扱いの規則

- `prepare.*` と `distro.*` の中の**シェルのコードブロック**(言語名が `sh`・`bash`・`shell`・`zsh`・`console`、または言語名なし)に書いたコマンドは、同じファイルの `commands` にも**必ず**ある。無ければ読み込みが失敗する。確かめていないコマンドが、目印なしで手順書に写るのを防ぐため。
  - 設定ファイルなどの例は、言語名を付けた別の種類のブロック(`nginx`・`text` など)に書く。これらは検査されない。
  - 本文の途中の `` `docker ps` `` のような**インラインのコード**は検査されない(コマンドか、ファイル名か、見分けられないため)。コマンドを示すときは、シェルのコードブロックに書く。
- `prepare.ja` と `prepare.en`、`distro.ja` と `distro.en` は、それぞれ**同じコマンドの集まり**を示す(順は問わない)。
- 照合は、前後の空白を除き連続する空白を 1 つにした上での完全一致。ブロックの中の空行と `#` の行は読み飛ばす。

## スキルの出力との照合

スキルが出したコマンドは、その製品のファイルの `commands` と `access.md` の `commands` の和集合と照合される。
無いコマンドは「未検証のコマンド」の目印が付く。規則は `docs/runbook-output.md` の 3。

## 例(最小)

````markdown
# nginx

## commands

```sh
nginx -v
```

## prepare.ja

設定ファイルの場所を調べます。

```sh
nginx -v
```

## prepare.en

Find where the configuration is.

```sh
nginx -v
```

## distro.ja

パッケージの修正は、ディストリのセキュリティトラッカーで確かめます。

## distro.en

Check the distribution's security tracker for package fixes.

## sources

- `nginx -v`: https://nginx.org/en/docs/switches.html
````

試験用の小さなルール集は `tests/fixtures/rules_ok/` にある。
