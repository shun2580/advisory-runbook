# 手順書を作る口の配線(`runbook`)

`check` / `release` の報告の JSON から、イベントごとに手順書の Markdown を作る口。実装は `src/advisory_runbook/{cli,runbook/pipeline,runbook/inputs}.py`。スキルを呼ぶ部品は `runbook/claude.py`、検証は `runbook/validate.py`、Markdown は `runbook/markdown.py`(リリース・新しい CVE)と `runbook/update.py`(更新)。

## 1. 口

```bash
python -m advisory_runbook runbook --report report.json --out-dir out/ \
    [--lang ja|en] [--timeout 秒] [--record-dir 路] [--plugin-dir 路] [--result|-o result.json]
```

| 引数 | 意味 |
| --- | --- |
| `--report` | `check` / `release` が出した JSON(`events.Report`)。**`Report` として読む**。形が違う・知らぬ欄がある・JSON でない・ファイルが無い、はすべて終了コード 5(何も作らぬ) |
| `--out-dir` | Markdown の置き場。無ければ作る(最初の 1 件を書くとき) |
| `--lang` | 既定 `ja`。`en` で、スキルへの指定(`input.json` の `language`)・スクリプトが作る文のすべてが英語になる。引用は原文のまま |
| `--timeout` | スキルを呼ぶ 1 回の上限(秒・0 より大きい数)。既定は `claude.DEFAULT_TIMEOUT_SECONDS`(900 秒) |
| `--record-dir` | 指すと、スキルを呼んだ回ごとの記録(日時・版・引数・終了コード・所要時間・stream-json の全行)を、`<製品>-<版>.json` などの名で保存する。失敗した回も保存される(保存は `claude.py`) |
| `--plugin-dir` | プラグインのルート。既定はこのリポジトリの `plugin/`。ルール集はその下の `skills/advisory-runbook/references/` から読む |
| `--result` / `-o` | 結果の JSON の出力先。既定は標準出力 |

`state/state.json` には**触れぬ**(読みも書きもしない。`--state` の引数も無い)。処理済みの記録の更新は、この口の仕事ではない(§6)。

## 2. 配線(どこから呼ばれるか)

`__main__.py` → `cli.main` → `cli._runbook`(報告を `events.Report` として読む → `rules.load_rules` でルール集を読む → `pipeline.run_runbook`)→ イベントごとに `pipeline._process`:

- `new_release` / `new_cve`:
  1. `inputs.prepare_input` … 一時の空フォルダに `input.json` と `evidence/<CVE id>.txt` を作る(§3)。
  2. `claude.run_claude` … そのフォルダの中でスキルを 1 回走らせる(プロンプトは `/advisory-runbook:advisory-runbook input.json`、`--json-schema` には `output.output_json_schema()`、プラグインは `--plugin-dir` の絶対路)。結果は `structured_output`(JSON のオブジェクト)。
  3. `validate.validate_for_input` … 検証 1〜6(`docs/runbook-output.md`)。**1 つでも落ちたらその手順書は作らず失敗**。
  4. `markdown.build_runbook` … 検証に通った出力・ルール集・報告の `ending_series` から手順書の全体を作る。
  5. `<out-dir>/<製品>-<版>.md` に書く。
- `advisory_update`: `update.build_update`(Claude を使わぬ。報告の `changes` だけ)→ `<out-dir>/<製品>-<アドバイザリ id>-update.md`。

スキルを呼ぶ部品と Markdown の部品は `pipeline.Components` で渡す(試験では偽のスキルに替える)。実物の組は `pipeline.default_components()`。

**1 つのイベントの失敗で、他を止めぬ**。失敗は結果に(段と理由 1 行)残し、次のイベントへ進む。再試行はしない(同じ入力でのぶれを隠さぬため)。一時のフォルダは、成功・失敗に関わらず後始末される。

## 3. スキルに渡す入力(`inputs.py`)

一時の空フォルダの中身は、**`input.json` と `evidence/<CVE id>.txt` だけ**(空でないフォルダには書かず失敗にする)。

```json
{"product": "nginx", "version": "1.30.8", "language": "ja",
 "cves": [{"cve_id": "CVE-2026-132779", "evidence_file": "evidence/CVE-2026-132779.txt",
           "urls": ["https://…"]}]}
```

- `evidence/<CVE id>.txt` は、収集した `evidence_text` を **1 字も変えずに**(UTF-8・改行の変換なし)書いた物。引用の照合の元と同じ字。
- `urls` は、その CVE を持つアドバイザリ(本文があるもの)の `evidence_urls`(`validate.claude_input` が本文と同じ 1 か所で決める)。出力の各 CVE の `evidence_urls` は、**その CVE の `urls` の部分集合**でなければ失敗(検証 5。別の CVE に渡した URL も失敗)。全 CVE の URL の和集合で照らす口は無い(`validate_for_input(claude_in, raw)` は URL の引数を取らぬ)。
- 深刻度・影響バージョン・修正バージョン・題・回避策・ルール集は**渡さぬ**(スクリプトが報告から冒頭に入れる)。
- CVE は ID の順(イベントの並びに依らず同じ)。
- 渡す物は `validate.claude_input` の数え方と**同じ 1 か所**で決める。本文が無い・CVE id が無いアドバイザリは渡さず、`skipped` に理由つきで載せる(結果の JSON と、手順書の「要確認」の節の両方)。
- 1 つの CVE を複数のアドバイザリが持つ(Node.js)ときは、その本文を `TEXT_SEPARATOR`(空行・`----`・空行)でつないだ 1 つのファイルにする。各本文は変えない。区切りをまたぐ引用はどの本文にも無いので、検証 3 が落とす(安全な側)。
- `new_cve` の `version` は、その CVE が後から付いた既存のリリースを `, ` でつないだ物。無ければ `unknown`。

渡せる CVE が 1 つも無い(どのアドバイザリも本文か CVE id を欠く)ときは、**スキルを呼ばず**、空の出力(`cves` が空)で Markdown を作る。冒頭の「要確認の事項」と、2 節の「渡せなかったアドバイザリ」が、読む人にそれを見せる。結果では `claude_called` が偽・`skipped` に一覧。

## 4. 結果の JSON

標準出力(または `--result`)に 1 つの JSON。報告の `events` と同じ順で、イベントごとに 1 件。

```json
{
  "schema_version": 1,
  "lang": "ja",
  "exit_code": 4,
  "results": [
    {"index": 0, "kind": "new_release", "product": "nginx",
     "event_key": "nginx:release:1.30.8", "subject": "1.30.8",
     "status": "failed", "markdown_path": null,
     "stage": "validate", "reason": "check 2: missing from the output: CVE-2026-132779",
     "claude_called": true, "skipped": [], "needs_review": false, "unverified_commands": 0},
    {"index": 1, "kind": "advisory_update", "product": "nginx",
     "event_key": "nginx:update:CVE-2026-132780", "subject": "CVE-2026-132780",
     "status": "success", "markdown_path": "out/nginx-CVE-2026-132780-update.md",
     "stage": null, "reason": null, "claude_called": false, "skipped": [],
     "needs_review": false, "unverified_commands": 0}
  ]
}
```

- `status` が `success` なら `markdown_path` がある(`stage`・`reason` は `null`)。`failed` なら `stage` と 1 行の `reason` があり、`markdown_path` は `null`。
- `stage`: `input`(入力の用意)・`claude`(スキルの呼び出し。時間切れ・0 以外の終了・記録の検査の外れなどの理由は `claude.py` が 1 行にする)・`validate`(検証 1〜6。`check N: …`)・`render`(Markdown の組み立て)・`output`(ファイルを書けぬ)。
- `event_key`: `<製品>:release:<版>`・`<製品>:cve:<アドバイザリ id>`・`<製品>:update:<アドバイザリ id>`。実行をまたいで同じで、報告のイベントと結果を結び付ける鍵。
- `needs_review`・`unverified_commands`: 手順書を作る時に分かる値(Markdown を読み返して当てることはしない)。成功したイベントだけが取りうる(失敗は `false`・`0`)。**どちらも必須**で、欄の無い結果は読めずに断る(欄の無い物を「要確認なし」と読まぬため)。Issue のラベル(`needs-review`・`unverified-command`)と通知がこの値を使う。
  - `needs_review` は、手順書が「要確認」の印を 1 か所でも出すとき真。`runbook/review.py` の `review_facts` が、冒頭の「要確認の事項」を決める `header.review_lines`(同じ 1 か所の判定)に、CVE ID の無い・修正版を読めず「修正なし」の明記も無いアドバイザリ、CVE が 1 つも無いイベント、渡せなかったアドバイザリ(`skipped`)、スキルが `needs_review` とした CVE・成立条件または判定基準が空の CVE・判定が `needs_review` の基準、を足して決める。更新の短い note(`advisory_update`)は、`review_note` がある・CVE ID が無い・要確認の理由が変わった、のとき真。試験が手順書の字(`要確認`・`needs review`)と照らし、印を足したのにここを直し忘れた変更を捕まえる。
  - `unverified_commands` は、手順書に出る確認コマンドのうちルール集に無い物(「未検証のコマンド」の印が付く物)の数。コマンドの項目 1 つにつき 1。
- **何を作ったかは、この結果の `markdown_path` で見る**(フォルダの一覧では見ない)。失敗したイベントの前回の Markdown が `out/` に残っていても、触らず、結果にも載せぬ。

## 5. 終了コード

| 値 | 意味 |
| --- | --- |
| 0 | 報告のすべてのイベントに Markdown ができた(イベントが 0 件も含む) |
| 4 | 1 つ以上のイベントが失敗した。**成功したものの Markdown は書いてある**。結果に失敗の段と理由が並ぶ |
| 5 | 報告・ルール集が読めぬ(何も作っていない) |
| 64 | 引数の誤り(`--lang` が `ja` `en` 以外・`--timeout` が 0 以下・必須の引数が無い) |

`check` / `release` の 2(製品の取得の失敗)・3(記録が読めぬ)・64 と紛れぬ値にした(64 だけは同じ意味で共通)。

## 6. 次(#03)に残る判断: 処理済みの記録の更新の時点をどう分けるか

> **決まった**: 上の (a)(`check` が更新後の記録を別のファイルに書き、最後に `commit-state` がイベントごとに進める)を採った。流れと規則は `docs/state.md` §7。以下は、決める前に材料として書いた記述で、そのまま残す。

仕様の流れは「検知 → 手順書 → Issue → **最後に**記録を更新」。今の `check` は検知の直後に記録を更新する(`docs/state.md` §5)ので、後続が失敗しても記録だけが進む。分け方を決める材料:

1. **検知だけ**: `check --no-write-state -o report.json`(記録は変わらぬ)。
2. **手順書**: `runbook --report report.json --out-dir out/ --result result.json`。イベントごとの成否が `result.json` の `status`・`event_key` に出る。
3. **Issue など**(#03)。これも成否がイベントごとに出る。
4. **記録**: 3 まで成功したイベントだけを記録に反映する。

材料として分かったこと:

- **`--no-write-state` の `check` は、更新後の記録を捨てる**。報告(`Report`)に載るのはイベントとその Advisory・Release と、製品ごとの記録の件数だけで、更新後の記録そのものは載らぬ。4 の段で記録を作るには、(a)`run_check` が更新後の記録を別に返す・書く(例: 保留の記録のファイル)か、(b)報告のイベントから記録を作り直す(`state.release_record` / `state.advisory_record` はイベントの Advisory・Release だけで作れる)か、(c)4 の段でもう一度取得して検知する(1 と 4 の間に取得元が変わりうるので、2・3 で扱った物と違う集合になりうる)のどれかを選ぶ要がある。(b)は、更新の `first_seen_at` を旧い記録から引き継ぐ要があり、かつ**イベントにならなかった記録**(サポート外の系列のアドバイザリ・修正なしと明記された物・道具の初回に記録だけした全件)を作れぬ。
- **記録の単位とイベントの対応**: `new_release` は `releases[版]` と、そのリリースの `advisories` の各記録。`new_cve` と `advisory_update` は `advisories[アドバイザリ id]` の 1 件。失敗したイベントの記録は**進めず**(旧い記録があれば旧いまま、無ければ入れぬ)、次回の検知でもう一度出る。更新が失敗したアドバイザリは、旧い `content_hash` が残るので次回も更新として出る。
- **道具の初回**(記録が無い):イベントは出ず、全製品の記録だけを書く。分けた流れでも、1 の段が記録を書かぬと「初回」が終わらず、毎回初回になる。初回だけは検知の段で記録を書く(または 4 の段で、イベントが 0 件のときに全件を書く)と決める要がある。
- **Issue の二重作成**: 3 の後・4 の前にジョブが落ちると、次回は同じイベントをもう一度出し、Issue が二重になる。`event_key`(または `<製品>-<版>`)を Issue 側の鍵にして、作る前に探す形にすれば、4 の失敗に耐える。
- **結果の `markdown_path` が `null` のイベント**は、記録を進めぬ印にそのまま使える。`success` でも `skipped` があるイベント(本文か CVE id の無いアドバイザリを含む)は、手順書の「要確認」に出ているので記録を進めてよいが、その扱い(進める・進めぬ)は決める要がある。
- 手動実行(`release`)は記録を触らぬので、4 の段へ渡さぬ限り、二重通知の状態にならぬ。

## 7. 決めたこと(字の足りなかった所。どれも「正確さを落とさぬ」側に倒した)

- 渡せる CVE が無いイベントは、失敗にせず、スキルを呼ばぬ空の出力で Markdown を作る。理由: 冒頭の表と「要確認」が出る手順書を落とすと、本物のリリースを読む人に知らせぬまま呑むため。渡せなかったアドバイザリは、結果と手順書の両方に載せる。
- 1 つの CVE の本文が複数あるときは、変えずに区切ってつなぐ(§3)。複数のファイルや欄にすると、スキルへの取り決め(`evidence_file` は 1 つ)を変えるため。
- 生成の日時は、**実行の時刻**(`now`・UTC・秒まで)を手順書の末尾の 1 か所に置く。同じ報告・同じスキルの出力・同じ `now` からは同じ Markdown になる(報告の `generated_at` は使わぬ。報告の作成と手順書の生成は別の時点)。
- `new_cve` と `advisory_update` のファイル名は、版が単一でないので、アドバイザリ id を使う(`<製品>-<id>.md`・`<製品>-<id>-update.md`)。名に使えぬ字は `_` に替え、同じ名が重なれば `-2`・`-3` を付ける(上書きしない)。
- ルール集・プラグインが読めぬときは、1 件ずつ失敗にせず、何も作らず終了コード 5。どのイベントも作れぬため。
- スキルへの `--json-schema` は、`output.output_json_schema()` を毎回渡す(`claude.py` の既定には頼らぬ)。
