# スキルの出力 JSON の形と検証

手順書の「2. CVE ごとの確認」は、スキル(`claude -p`)が JSON で返す。この文書は、その JSON の形、
スクリプトが行う 6 つの検証、引用の照合に使う本文の形、「未検証のコマンド」の目印の規則を定める。
実装は `src/advisory_runbook/runbook/` の `output.py`(形)・`validate.py`(検証)・`rules.py`(目印)。

スキルに書かせるのは、この JSON の中身だけである。深刻度・影響バージョン・修正バージョンは公式の取得元の
データからスクリプトが入れる。スキルの出力に含まれていれば、失敗にする(検証 6)。

## 1. 出力の形

全体は `cves` の配列を 1 つ持つオブジェクト。1 つの CVE が配列の 1 要素。

```json
{
  "cves": [
    {
      "cve_id": "CVE-2026-100001",
      "conditions": [{ "quote": "公式の本文の原文のまま", "summary": "要約" }],
      "needs_review": false,
      "review_reason": null,
      "check_items": { "codebase": ["コードベース側の確認項目"], "runtime": ["サーバー・タスク内側の確認項目"] },
      "commands": [{ "command": "nginx -T", "purpose": "目的", "where": "runtime" }],
      "criteria": [{ "condition": "判定の条件", "verdict": "applicable", "condition_numbers": [1] }],
      "evidence_urls": ["https://example.com/advisory"]
    }
  ]
}
```

| 欄 | 型 | 規則 |
| --- | --- | --- |
| `cve_id` | 文字列 | `CVE-YYYY-NNNN…` の形(大文字・前後に空白なし) |
| `conditions` | `{quote, summary}` の配列 | `quote` は公式の本文の原文の引用、`summary` は要約。どちらも空白だけは不可 |
| `needs_review` | 真偽値 | 文字列や数値は不可(型を変換しない) |
| `review_reason` | 文字列または `null` | `needs_review` が真のときだけ理由を書く。偽のときは `null` |
| `check_items` | `{codebase, runtime}` | それぞれ文字列の配列(空でもよい)。`codebase` はリポジトリ内、`runtime` は動いている環境の中 |
| `commands` | `{command, purpose, where}` の配列 | `command` は **1 行**(改行を含めば失敗)。`where` は `"codebase"` か `"runtime"` |
| `criteria` | `{condition, verdict, condition_numbers}` の配列 | `verdict` は `"not_applicable"`・`"applicable"`・`"needs_review"` の 3 つだけ。`condition_numbers` は、その行が依る `conditions` の位置(1 始まり・整数の配列。欄は必須で、空の配列はよい)。中身の規則は検証 4 |
| `evidence_urls` | 文字列の配列 | 1 件以上 |

- どのオブジェクトも、**知らない欄を持てない**。必須の欄が無い、型が違う(文字列を数値にするような変換もしない)場合も失敗する。
- `where` と `verdict` は、手順書の言語に依らない固定の英語の語。読む人に見せる語(対象外・該当・要確認 など)への変換はスクリプトが行う。
- 緊急度・優先度を表す欄は無い。`verdict` は成立条件に結び付いた 3 つの判定だけである。
- `condition_numbers` は、判定基準の各行が**どの成立条件(同じ CVE の `conditions` の何番目)に依るか**を答えに書かせる欄。本文に無い条件で該当・対象外を作った行を、番号を挙げられぬことで見つけるために置く(§2 の検証 4)。番号は 1 始まりで、`conditions` の 1 つ目が 1 である。0・負・小数・文字列・真偽値は形の検証(検証 1)で落ちる。
- JSON 以外の文字(説明の文・コードフェンス)が前後にあれば、JSON として読めず失敗する。

## 2. 検証

スキルの出力の文字列と、スキルに渡した入力(1 つのイベント・CVE ごとの URL の一覧)を使い、次の 6 つを調べる。
**どれか 1 つでも満たさなければ、その手順書は作らず失敗**にする。失敗は「どの検証か」と「理由 1 行」を返す。

| # | 検証 | 失敗の例 |
| --- | --- | --- |
| 1 | 形が合う(必須の欄がある・型が合う・知らない欄が無い・JSON として読める) | 欄の欠け、`verdict` が 3 つ以外、JSON でない |
| 2 | 入力の CVE が**すべて**あり、入力に無い CVE が無く、同じ CVE が 2 つ無い | CVE が 1 つ欠ける、入力に無い CVE |
| 3 | 各 `quote` が、**その CVE の**公式の本文の中に文字どおりある | 1 文字違い、別の CVE の本文からの引用 |
| 4 | `needs_review` が偽なら `conditions` が 1 つ以上、真なら `review_reason` がある(偽のときに理由があるのも矛盾として失敗)。あわせて、判定基準が実在する条件に依る(下の「判定基準と成立条件の結び付き」) | 偽で `conditions` が空、番号の無い該当の行、存在しない番号、条件が無いのに該当と書いた |
| 5 | 各 CVE の `evidence_urls` の各 URL が、**その CVE に**渡した URL のどれかと**完全に**同じ | 渡していない URL、別の CVE に渡した URL、末尾の `/` の違い |
| 6 | 深刻度・影響バージョン・修正バージョンの欄が無い | `severity` を含む |

- 形(検証 1 と 6)が崩れていれば、中身を読めないので、他の検証はしない。形が合えば検証 2〜5 はすべて走り、落ちた検証をすべて返す(検証の番号の順・1 つの検証につき 1 件)。先頭の 1 件が、その手順書の失敗の理由になる。
- 検証 6 は、モデルが深刻度・影響バージョン・修正バージョン(`severity`・`affected_versions`・`fixed_versions` とその別名)の欄を持たないことで実現している。これらが出力にあれば「知らない欄」として形の検証で見つかり、検証 6 として報告する。
- 検証に落ちた出力を手で直して通すことはしない。

### 判定基準と成立条件の結び付き(検証 4 の後半)

判定基準の各行の `condition_numbers` を、その CVE の `conditions` の数 N と照らす。落ちた行は「CVE・何行目・理由」を 1 行にして返す(理由は検証 4 の理由に並ぶ)。

| 規則 | 落ちる例 |
| --- | --- |
| `verdict` が `applicable`・`not_applicable` の行は、番号を 1 つ以上持つ。**番号の無い行は落ちる** | `{"verdict": "applicable", "condition_numbers": []}` |
| どの行も、持つ番号がすべて 1〜N の中にある。**存在しない番号は、`needs_review` の行でも落ちる** | N が 1 なのに `[2]` |
| `conditions` が空(N が 0)なら、`needs_review` は真(上の検証 4 の規則)で、判定基準は `needs_review` の行だけである。**空の `conditions` で該当・対象外を書けば落ちる**(そのときは、番号の有無・存在は問わずこの 1 件だけを返す) | 空の `conditions` で `applicable` |

- **`needs_review` の行は、番号が空でもよい。** この行は「人が確かめる」と言う行で、指す条件が本文に無いこともある(条件が読み取れぬ・本文が構成を述べぬ、など)。番号を必須にすると、指す先の無い行に無理に番号を付けさせ、かえって見当違いの番号を生む。番号があれば、存在することだけは見る。
- 見るのは**番号の有無と実在だけ**で、番号が指す条件が行の中身に合うかは見ない(見当違いの番号は機械では捕まえられぬ。手順書の読み手が、番号の下の引用と照らす)。同じ番号が重なっても落とさず、見せるときは重ならぬように並べ直す。
- `needs_review` が真で `conditions` が 1 つ以上ある CVE の判定基準は、これまでどおり縛らぬ(該当・対象外の行は上の規則に従う)。
- 検証の番号は 1〜6 のままで、新しい番号は足さない(落ちた検証の番号を数える道具が `check 1`〜`check 6` を前提にしているため)。この規則に落ちた理由は、`check 4:` で始まる行の中に、`criterion N` を含む文として出る。

### 入力の CVE の数え方(検証 2)

イベントのアドバイザリのうち、スキルに**渡せる**ものだけが数に入る。渡せる条件は、公式の本文(`evidence_text`)があり、かつ CVE 番号が 1 つ以上あること(スキルの答えは CVE 番号ごとで、引用には本文が要るため)。

- 渡せないアドバイザリ(本文が無い・CVE 番号が無い)は、黙って捨てない。`claude_input(event).skipped` に理由(`no_text`・`no_cve_id`)つきで並ぶ。呼び出し側は、それを手順書に「要確認」として載せる。
- 1 つの CVE を複数のアドバイザリが持つ場合(Node.js)は、その CVE の本文はそれらすべての本文で、引用はどれか 1 つに見つかればよい。1 つのアドバイザリが複数の CVE を持つ場合は、その本文が各 CVE の本文になる。
- 渡せる CVE が 1 つも無いイベントは、スキルを呼ばない。呼ばれた場合の `{"cves": []}` は、渡した CVE が無いので通る(1 つでもあれば検証 2 で失敗)。

### URL の照合(検証 5)

CVE ごとに渡した URL は、その CVE を持つアドバイザリ(スキルに渡せたもの)の `evidence_urls` で、`ClaudeInput.urls`(CVE 番号 → URL の並び)に入る。本文と同じ 1 か所(`claude_input`)で決まり、`input.json` の各 CVE の `urls` と同じ物である。

- 各 CVE の `evidence_urls` は、その CVE の分の部分集合でなければならない。**別の CVE に渡した URL は、渡した物でも失敗**する(その CVE の根拠として別の CVE のページを引かせぬため)。理由は「渡していない URL」と「別の CVE にだけ渡した URL」を分けて 1 行に書く。
- 複数の CVE を持つ 1 つのアドバイザリの URL は、その各 CVE の分になる。1 つの CVE を持つ複数のアドバイザリ(Node.js)の URL は、そのすべてがその CVE の分になる。
- 本文が無く渡せなかったアドバイザリの URL は、どの CVE の分にもならない。
- 渡した URL の全体(平らな集合)で照らす口は**無い**。`validate_for_input(claude_in, raw)`・`validate_output(event, raw)` は URL の引数を取らず、縛りは `claude_in.urls` だけが持つ(`claude_input` が作る)。`ClaudeInput.urls` は必須の欄で、手で組んだ入力で `urls` に載らぬ CVE は、どの URL も引けない。

### 引用の照合(検証 3)

**照合の相手は、取得元が持つ本文の「デコード済みの形」**である。取得元(`sources/*.py`)が持つ `Advisory.evidence_text` をそのまま使う。

- nginx: `changes.xml` を XML として読んだ後の文字。`&lt;` は `<`、`&mdash;` は `—`、`&amp;` は `&` になっている。`<br/>` は改行になった後、連続する空白が 1 つの空白にまとめられている。
- Apache・PHP(GHSA)・Node.js: JSON の文字列を読んだ後の文字。PHP は `\r\n` を `\n` にした以外は原文のまま。

したがって、スキルは「デコード済みの本文」を渡され、その中の文字を引用する。`&lt;` のような実体参照を含む引用は本文に無いので、失敗する。

照合の前に、引用と本文の**両方に**してよいのは、空白の正規化だけ。

- 連続する空白(スペース・タブ・改行・その他の Unicode の空白文字)を 1 つのスペースにする。
- これ以外はしない。大文字小文字の同一視、引用符・ダッシュ・記号の置き換え、前後の空白の除去、Unicode の正規化はしない。引用が空白で始まる・終わる場合は、その空白も本文に必要である。
- 引用は、本文の一部であれば足りる(文の途中からでも、改行をまたいでもよい)。

## 3. 「未検証のコマンド」の目印

目印は失敗にしない。`commands` の各コマンドを、ルール集の「確かめたコマンドの一覧」と照合し、無いものに「未検証のコマンド」の目印を付ける(付けるのは手順書を作るスクリプト。スキルは付けない)。

- 照合の相手: その製品のルール集ファイルの `## commands` と、`access.md` の `## commands` の和集合(`RuleSet.known_commands`)。
- 照合の規則: コマンドの前後の空白を除き、連続する空白を 1 つにした上での**完全一致だけ**(`rules.normalize_command`)。先頭の語の一致・前方一致・大文字小文字の無視では通さない。確かめていないコマンドが、確かめたものに見えることを避けるため。
  - 例: 一覧に `nginx -v` があっても、`nginx -v; id`・`nginx -V`・`nginx` は未検証。
  - 値を入れる所は一覧では `<cluster>` のような `<小文字の名>` で書く。スキルが値を入れた形(`my-cluster`)は一覧と一致しないので未検証になる。値を埋めずに `<cluster>` のまま書けば一致する。
  - 空白の正規化は引用符の中にも及ぶ(引用符の中の 2 個の空白は 1 個と同じに扱う)。
- 一覧の読み方と形は `docs/rules-format.md`。

## 4. 実装の入口

| 入口 | 役目 |
| --- | --- |
| `validate.claude_input(event)` | スキルに渡す本文と URL を CVE 番号ごとにまとめる。渡せないアドバイザリを `skipped` に返す |
| `validate.validate_output(event, raw)` | 検証 1〜6。`Valid(output)` か `Invalid(failures)` を返す |
| `validate.validate_for_input(claude_input, raw)` | 上と同じ。`claude_input` を作り済みのとき用 |
| `rules.load_rules(dir)` | ルール集を読む。形が崩れていれば `RulesError` |
| `RuleSet.unverified(product, commands)` | 一覧に無いコマンドを返す(目印を付ける対象) |

## 5. スキルに渡す JSON Schema(`--json-schema`)

`output.output_json_schema()` が、`RunbookOutput` のモデルから 1 つの文字列(詰めた JSON・鍵は昇順)を作る。モデルから作るので、欄名・固定語・必須の欄がモデルとずれることは無い。

- どのオブジェクトにも `"additionalProperties": false`(モデルが知らぬ欄を許さぬのと同じ)と、`required`(全欄)が付く。`where`・`verdict` は `enum`。`condition_numbers` は `type: array`・`items: {type: integer, minimum: 1}`(何番まで在るかは Schema に出ぬので、実在は検証 4 だけが見る)。`needs_review` は `boolean`、`review_reason` は文字列か `null`、`evidence_urls` は 1 件以上(`minItems: 1`)、空白だけの文字列は不可(`minLength: 1`・`pattern: \S`)。
- 深刻度・影響バージョン・修正バージョンの欄は Schema にも無い。
- `$ref` は展開してあり(`$defs` なし)、説明文(`title`・`description`)は付けない。
- Schema は答えの形を絞るだけで、**検証(§2)の代わりにはならない**。スクリプトは Schema が効いたことを信じず、返ってきた物をすべて検証する。`cve_id` の形(`CVE-YYYY-NNNN…`)・`command` が 1 行であること・引用の照合など、Schema に出ぬ規則は検証だけが見る。

