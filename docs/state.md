# 処理済みの記録と新着の検知(state)

`advisory-runbook check` が何を「処理済み」として覚え、何を「新着」として出すか、出力と終了コードの決め。実装は `src/advisory_runbook/{state,detect,run,events,cli}.py`。

## 1. 記録の場所と形式

- 既定の場所: リポジトリ内の `state/state.json`(`--state` で変えられる)。リポジトリにコミットして持つ(仕様の決定: 保存先はリポジトリ内の JSON)。
- 形式: JSON。キーの並びは常に昇順・インデント 2・末尾に改行(コミットの差分を小さくするため)。**内容が変わらぬ実行ではファイルを書き換えない**(更新時刻も触らぬ)。書くときは一時ファイルに書いて置き換える(途中で切れても壊れぬ)。
- 読むのは厳格: ファイルが**無い**ときだけ「空の記録=初回」とみなす。壊れている・版が違う・知らぬ欄があるときは**直さず**終了コード 3 で止まり、何も書かない(黙って作り直すと、公開済みの全件が「初回」になり本物の新着を呑むため)。

```json
{
  "schema_version": 1,
  "initialized_at": "2026-11-27T12:00:00Z",
  "products": {
    "nginx": {
      "initialized_at": "2026-11-27T12:00:00Z",
      "updated_at": "2026-11-28T12:00:00Z",
      "releases": {
        "1.30.8": { "first_seen_at": "...", "released_on": "2026-11-23" }
      },
      "advisories": {
        "CVE-2026-132779": {
          "first_seen_at": "...", "updated_at": "...",
          "content_hash": "<sha256 16進 64 字>",
          "severity": null,
          "cve_ids": ["CVE-2026-132779"],
          "affected_versions": ["1.21.4-1.31.9"],
          "fixed_versions": ["1.30.8", "1.31.10"],
          "no_fix_stated": false,
          "title": "...",
          "workaround_sha256": "<sha256 または null>",
          "evidence_text_sha256": "<sha256 または null>",
          "evidence_urls": ["https://..."],
          "review_reasons": []
        }
      }
    }
  }
}
```

- 先頭の `initialized_at` は**道具そのものの初回**(最初に `check` を実行した刻)。全製品が失敗した初回でも記録する(空の `products` と一緒に書く)。以後ずっと変えぬ。
- **製品ごと**に持つ。取得に失敗した製品は記録に**入れない**(既に記録のある製品は、失敗した回は記録を**一切変えない**)ので、次回もう一度取りに行く。製品が記録に無い場合の扱いは、道具の初回かどうかで分かれる(§2)。
- `releases`: 記録するのは**セキュリティ修正のあるリリースだけ**(キー=版)。修正なしのリリースを覚えぬので、後からセキュリティのタグが付いたリリース(PHP の `tags` の付け忘れの直し等)は新着に出る。
- `advisories`: 取得元がその時点で出している**全件**(キー=`advisory_id`)。サポート外の系列の物も記録する(後で系列が対象になっても「新規」と誤らぬため)。記録は**減らさぬ**(取得元から消えても残す)。
- `content_hash`: アドバイザリの内容のハッシュ(`Advisory.content_hash()`)。入れる欄=製品・`advisory_id`・CVE の並び・深刻度・影響の版・修正の版・題(`title`)・回避策の本文(`workaround`)・根拠の本文・根拠の URL・要確認の理由。**取得時刻など実行ごとに変わる値は入れぬ**ので、同じ内容は何度取っても同じ値。並びは正規化(CVE・修正の版・URL・理由は昇順)。入れる欄を足す・変えるときはハッシュの版(`"v"`)を上げる設計(その回は全件が「更新」に見えるので、足すときは記録の作り直しを伴う点に注意)。
- 根拠の本文・回避策の本文そのものは記録に**入れない**(`evidence_text_sha256`・`workaround_sha256` のみ)。何が変わったかの説明に要る小さな欄(深刻度・CVE・版・題)は値を持つ。

## 2. 新着の検知(`detect`)

製品ごとに「記録」と「今回の取得結果(`ProductSuccess`)」を比べる(純関数)。

| 場合 | 出すもの |
| --- | --- |
| 道具そのものの初回(記録が空で `initialized_at` も無い) | **何も出さない**。公開済みの分を記録するだけ(`products.<p>.initialized: true`) |
| 製品が記録に無いが、道具の初回は過去(その製品は前の回に取得できなかった) | 初回ではない。**道具の初回の日(UTC)以後に出たセキュリティリリース**を `new_release` に出す。日付の無いリリース(Node.js)は `review_note` 付きで出す。リリースが説明せぬアドバイザリは `review_note` 付きの `new_cve` で出す。全件を記録するので次回は出ない |
| セキュリティ修正のあるリリースで、記録に無い版 | `new_release`(リリースと、それが直す全アドバイザリを載せる) |
| 記録に無いアドバイザリで、`new_release` に含まれぬもの | `new_cve`(既に記録したリリースへ後から付いた CVE など。`release_versions` に結び付くリリース) |
| 記録にあるアドバイザリで、`content_hash` が変わったもの(`new_release` に含まれぬ) | `advisory_update`(`changes` に変わった欄=深刻度・影響の版・修正の版・CVE の追加・根拠の本文〔ダイジェスト〕・URL・要確認の理由) |

- 同じアドバイザリは**一度だけ**出る: 新しいリリースと一緒に来たアドバイザリは `new_release` の中に載り、別に `new_cve` / `advisory_update` を出さぬ。出した後は記録のハッシュが新しくなるので、次回は出ない。
- **修正のないリリースは出さぬ**(`has_security_fix: false` は記録もせず出さぬ)。
- **修正の版が空のアドバイザリは、理由で二つに分ける**(`Advisory.no_fix_stated`):
  - `no_fix_stated: true`(取得元が「修正版は無い」と明言した。nginx の `good="none"`・php-src の語 `None`): 動くべきリリースが無いので `new_cve` / `advisory_update` に**出さぬ**(記録は更新する)。
  - `no_fix_stated: false` で修正の版が空(**読めなかった**。Apache の timeline の文・`patched_versions` の null や揺れ): 「無い」ではなく「分からぬ」ゆえ、**出す**。`series` は空、`review_note` に理由、`advisory.review_reasons` に何が読めなかったかを載せる。内容が変わらぬ限り一度だけ。
- **サポート中の系列だけ出す**: 系列の状態は今回の取得結果の `series`(サポート表)と今日の日付(UTC)で決める。
  - `supported`(表にあり、今日が窓の中)・`unknown`(**表に行が無い**=落とさず出す。表の欠けで本物のセキュリティリリースを隠さぬため)は出す。
  - `ended`(終了日を過ぎた)・`not_started`(開始日前。Node.js の未リリースの系列)は**出さぬが記録はする**。
  - nginx・Apache httpd は終了日が公表されぬので `ends_on: null`=支援中・警告なし。
- **終了 90 日前の印**: 各イベントの `series`(`SeriesStatus`)に `days_until_end` と `ending_soon`(`0 <= 残り日数 <= 90`)を付ける。90 日ちょうどは印あり・91 日は無し・終了日当日は印あり。あわせて報告の `ending_series` に、イベントの有無に関わらず「サポート中で終了 90 日以内の系列」を毎回載せる。
- 日付の基準は実行時の UTC の日付。`--today YYYY-MM-DD` で上書きできる(試験・確認用。ヘルプには出ぬ)。

## 3. 出力(JSON の報告)と終了コード

標準出力(`-o` でファイル)に 1 つの JSON(`events.Report`)を出す。

```json
{
  "schema_version": 1, "mode": "check", "generated_at": "...", "today": "2026-11-27",
  "exit_code": 0, "state_written": true,
  "products": {
    "nginx": { "status": "ok", "initialized": false, "events": 1, "recorded_releases": 9, "recorded_advisories": 79 },
    "php":   { "status": "failed", "failure_stage": "parse", "failure_reason": "…" }
  },
  "events": [ { "kind": "new_release", "product": "nginx", "release": {…}, "advisories": [{…}], "series": {…} } ],
  "ending_series": [ { "product": "php", "series": "8.2", "ends_on": "2026-12-31", "days_until_end": 34 } ],
  "notes": []
}
```

- `events` の並びは決まっている: 製品(nginx・apache・php・node)→種類(`new_release`・`new_cve`・`advisory_update`)→リリースの版(昇順)/アドバイザリ ID。
- `failure_stage`: `fetch`(通信・HTTP)・`parse`(必須の欄が欠けた・形が違う)・`internal`(部品が無い・想定外の例外)・`not_found`(手動実行で指定のリリースが取得元に無い)。失敗の理由は 1 行(最大 1500 字)。

| 終了コード | 意味 |
| --- | --- |
| 0 | 実行は完了。新着の有無に関わらず 0(新着は `events` に出る)。 |
| 2 | **取得に失敗した製品が 1 つ以上ある**。他の製品は処理済み(記録の更新・イベント)で、報告にはそれらも載る。失敗した製品は記録しない。 |
| 3 | 記録のファイルが読めない・不正。何も書かず、報告も出さない(標準エラーに理由)。 |
| 64 | コマンドの使い方の誤り(argparse の既定の 2 は失敗と紛れるので 64 に付け替えている)。 |

`commit-state` の終了コードは §7 に別に書く(6・7。上の値とも、`runbook` の 4・5 とも紛れぬ)。

## 4. 実行の口

```
python -m advisory_runbook check [--product nginx|apache|php|node ...] [--state state/state.json]
                                 [--output report.json] [--no-write-state [--pending-state pending.json]]
python -m advisory_runbook commit-state --state state/state.json --pending pending.json \
                                 --report report.json --result result.json --publish publish.json [-o summary.json]
python -m advisory_runbook release --product php --version 8.4.28 [--output report.json]
```

- `check`: 既定は 4 製品すべて。`--product` は繰り返せる。`--no-write-state` は検知だけで記録を触らぬ。既定では、取得に成功した製品の記録を実行の最後に更新する。`--pending-state` は `--no-write-state` と組み、更新後の記録の全体を別のファイルに書く(§7。記録そのものと同じ path は使えぬ)。
- `commit-state`: 手順書と Issue が済んだあとに、成功したイベントの記録だけを `--state` に反映する(§7)。
- `release`(手動実行): 指定の製品・版のリリースを、**記録に関わらず** `new_release` として出す。記録は触らぬ(`state_written: false`)。サポート外の系列でも出す(名指しされたため。状態は `series` に出て、`notes` に書く)。取得元に無い版は**失敗(終了コード 2・`not_found`)**で、空の成功にはしない。セキュリティ修正の無い版はイベント無し・`notes` に書いて 0。

## 5. 配線(どこから呼ばれるか)と、次(#02・#03)に残る判断

- `__main__.py` → `cli.main` → `run.run_check` / `run.run_release` → `run.collect_one`(製品ごと `sources/<product>.py` の `fetch`→`parse`。1 製品の失敗は他を止めぬ)→ `detect.detect`(製品ごと)→ `state.save_state`。
- **記録の更新の時点**: 定期実行は記録を検知の直後には書かず、手順書と Issue のあとに成功したイベントの分だけ進める。規則と、`run_check` から `commit-state` までの流れは §7。
- 手動実行は記録を触らぬので、取りこぼしの補完に使っても二重通知の状態にならぬ。

## 6. 決めたこと(決めた者=implementer。どれも「取りこぼさぬ側」に倒した)

- 道具の初回の刻を記録の先頭(`initialized_at`)に持つ。理由: 最初の回に取得できなかった製品が後で成功した時に、その製品の「初回」として黙って記録すると、失敗の間に出たセキュリティリリースを知らせぬまま呑むため。
- 道具の初回の後に初めて成功した製品は、道具の初回の日(UTC)以後のリリースを出す。理由: 失敗していた間の分を拾うため。**同じ日は出す側**(リリースの時刻は分からず、初回より前に出た分を一件余分に出すことはあっても、落とすことは無い)。
- 日付の無いリリース・日付の無いアドバイザリは、道具の初回の後に初めて成功した製品では**要確認として出す**。理由: 新しいかどうか判らぬ物を黙って記録だけにすると取りこぼすため。
- 修正の版を**読めなかった**アドバイザリは、`review_note` 付きで出す。理由: 読み損ねた修正を「修正なし」と同じ扱いにすると、直せる脆弱性を知らせぬまま呑むため。
- 取得元が「修正版は無い」と明言した物だけを、出さずに記録する。理由: 動くべきリリースが無く、仕様が出さぬとしているため。部品は明言した時だけ `no_fix_stated=true` を渡す(迷う物は `false` のままにし、理由を付ける)。
- `no_fix_stated`・題・回避策の変化は `advisory_update` の `changes` に出る。ハッシュの版(`"v"`)は 3 に上げた(欄を足したため。記録の作り直しは、まだ記録が無いので要らぬ)。
- 取得元の題(`title`)と回避策の本文(`workaround`)を `Advisory` に持つ。題は取得元に在れば部品が必ず運び、無い取得元だけ `None`(その部品の説明に書く)。回避策は取得元が書いている時だけ。どちらもハッシュに入れる。理由: 公式の本文を捨てず、題や回避策の変更も取りこぼさず更新として出すため。

## 7. 記録の更新の時点(`--pending-state` と `commit-state`)

仕様の流れは「検知 → 手順書 → Issue → **最後に**記録を更新」。後続が失敗したのに記録だけが進むと、そのリリースを取りこぼす。そこで、検知の段は記録を**書かず**、更新後の記録を別のファイルに作り、最後に、成功したイベントの記録だけを本物の記録へ移す。

### 7.1 一続きの流れ(どの関数がどの記録を作るか)

```
check --no-write-state --pending-state pending.json -o report.json
   cli.main → run.run_check
      load_state(state.json)                      … 本物の記録を読む(無ければ空=道具の初回)
      collect → detect.detect(製品ごと)           … Detection.state=その製品の更新後の記録(純関数)
      State(initialized_at, products=…)           … 更新後の記録の全体
      save_state(pending.json, …)                 ★ pending.json = 更新後の記録の全体(state.json と同じ形)
      (道具の初回だけ)save_state(state.json, …)  ★ state.json を直接書く(イベントは 0 件)
   state.json は、道具の初回のほかは触らぬ。report.json = events.Report(イベントと、製品ごとの成否)

runbook --report report.json --out-dir out/ --result result.json
   result.json = 手順書の結果(イベントごとの success / failed と event_key)。記録には触れぬ

(Issue の段)publish.json = Issue の結果(`issues.model.PublishResult`。イベントごとの success / failed / not_attempted と action・event_key)

commit-state --state state.json --pending pending.json --report report.json
             --result result.json --publish publish.json
   cli.main → commit.commit_state_files
      load_state(state.json) / read_pending / read_report / read_result / read_publish
      commit.plan_commit(old, pending, report, result, publish)  … 純関数。進める記録を決める
      save_state(state.json, 新しい記録)                         ★ 変わったときだけ書く(原子的)
```

どの段も、ほかの段のファイルを書き換えぬ。`state.json` を書くのは `commit-state` と、道具の初回の `check` だけ。

### 7.2 `--pending-state`

- `pending.json` は `state.json` と同じ形(§1。`state.State`)で、**更新後の記録の全体**。取得に失敗した製品は、旧い記録のまま入っている(§1)。内容が変わらぬときは書き直さぬ(`save_state`)。
- `--pending-state` は `--no-write-state` と組む(組まぬと使い方の誤り=64)。`--state` と同じ path も 64。
- **道具の初回**(記録が無い): 検知の段が `state.json` を**直接**書く(イベントは 0 件で、後続で失敗する物が無いため)。`pending.json` にも同じ内容を書く。これで 1 回目で初回が終わり、2 回目は初回にならぬ(全製品が失敗した初回も、`initialized_at` と空の `products` を書くので同じ)。
- `--pending-state` 無しの `--no-write-state` は今までどおり、何も書かぬ(初回でも)。

### 7.3 `commit-state` の規則

記録の単位とイベントの対応: `new_release` = `releases[版]` と、そのリリースが直す各アドバイザリ `advisories[id]`。`new_cve`・`advisory_update` = `advisories[id]` の 1 件。

| 場合 | 記録 |
| --- | --- |
| イベントが**成功** = `publish` が `success` **かつ**(`result` が `success`、**または** `publish` の `action` が `already_exists` / `update_issue_exists` / `comment_exists`)。`advisory_update` は、コメントか更新の Issue が成功 | pending の値で進める |
| イベントが**失敗**(手順書の失敗・検証の失敗・Issue の失敗・上の成功に当たらぬ物) | **旧い記録のまま**。旧い記録が無ければ**入れぬ**。次回の `check` でもう一度出る(更新なら旧い `content_hash` が残るので、また更新として出る) |
| report のイベントのうち、`result` か `publish` に**行が無い**物 | 失敗として扱い、旧い記録のまま(その回に手順書や Issue の段に回されなかった物を、成功と見なさぬ)。全体は落とさぬ |
| **イベントにならなかった**記録(サポート外の系列・「修正版は無い」と明言された物・記録だけの物・道具の初回の全件) | pending の値で進める。同じ製品の別のイベントが失敗していても進める |
| `skipped`(本文か CVE id の無いアドバイザリ)のあるイベント | 手順書の「要確認」と Issue に出ているので、**成功として**進める(`skipped` があること自体は失敗ではない) |
| **取得に失敗した製品**(`report.products` が `failed`) | **pending から取らず**、旧い記録から写す。記録を一切変えぬ(#01 のとおり) |
| 通知(Slack・汎用 Webhook)の失敗 | 成否に**入れぬ**。Issue が本体で、Issue はできているため。`publish.json` の `notifications` は読まぬ |

- **`already_exists` 等で救う理由**: 印のある Issue(コメント)は、検証に通った手順書からしか作られぬ。印が見つかったイベントは、手順書と Issue が過去に両方成功している。だから、その回の手順書が無い・失敗でも(要人手のイベントで Claude を呼ばなかった回、Issue を作った後・記録を進める前に落ちた次の回で手順書がぶれて失敗した回)、記録は進めてよい。作った直後(`created`・`commented`・`update_issue_created`)の Issue は、手順書が成功したときだけ数える。
- **救ったあとに中身が変わっていたとき**: Issue を作った後・記録を進める前に落ち、次回までにアドバイザリの中身も変わると、記録は**今の中身**で進む(旧い内容は残らぬ)。そのままでは変化が更新として出ぬので、Issue の本文の先頭の `content` の印(作ったときのハッシュ)と今のハッシュを `issues/` の段で照らし、違えば更新のコメントを Issue に書いてから成功にする(`docs/issue.md` §4.1)。記録の規則はこの表のまま(`already_exists` は成功)。コメントが書けなければ Issue の段が失敗になり、記録は旧いまま次回もう一度出る。
- 同じ記録を複数のイベントが持つとき(同じアドバイザリが 2 つのリリースに載る等)は、**1 つでも失敗していれば**その記録は進めぬ(取りこぼさぬ側)。
- 製品ごとの `updated_at` は、その製品の記録が 1 つでも進んだときだけ pending の値にする。先頭の `initialized_at` は旧い記録のものを保つ。
- **まだ記録に無い製品**(道具の初回の後に初めて取得できた製品)は、その製品のイベントが 1 つでも失敗したら、**製品ごと記録に入れぬ**。次回も「初回の後の初めての読み」として同じイベントが同じ `review_note` つきで出る。部分的に入れると、失敗したイベントが `review_note` 無しで出てしまうため。成功済みのイベントも次回もう一度出るが、Issue は `event_key` で二重にならぬ。
- 変わったときだけ書き、書いたかを `state_written` で返す(変わらぬときはファイルに触れぬ)。書くのは一時ファイルから置き換える形(§1)。

### 7.4 入力の突き合わせ(合わぬときは**何も書かず**終了コード 6)

次のどれかなら、記録を書かずに失敗にする(別の回のファイルや壊れたファイルを混ぜぬため)。

- `report` が `check` の報告でない(`mode` が `release`)・読めぬ・形が違う。`result`・`publish`・`pending`・`state` が読めぬ・形が違う・知らぬ欄がある・版が違う。`result` は `runbook.pipeline.RunbookResult`、`publish` は `issues.model.PublishResult` のモデルで読む(写しは持たぬ)。
- `result` か `publish` に、`report` に**無い** `event_key` の行がある・同じ `event_key` が重なる・`kind`/`product` が `report` と合わぬ。(行が**足りぬ**のは失敗ではない。§7.3 のとおりそのイベントだけ旧いまま)
- `pending` が `report` から作られた物でない: イベントのリリース・アドバイザリが無い、`content_hash` が報告のアドバイザリと違う、取得に失敗した製品や報告に無い製品が旧い記録と違う。

### 7.5 `commit-state` の終了コードと出力

| 終了コード | 意味 |
| --- | --- |
| 0 | 済んだ(記録を書いた、または既にそのとおりだった)。失敗したイベントがあっても 0(それは出力の `held` に出る) |
| 6 | 入力が読めぬ・形が違う・互いに合わぬ(§7.4)。何も書いていない |
| 7 | 記録を書けなかった(旧い記録はそのまま) |
| 64 | 使い方の誤り |

6・7 は、`check` の 2・3、`runbook` の 4・5、共通の 64 と紛れぬ値。標準出力(`-o` でファイル)に、`state_written`・`advanced`(進めたイベントの `event_key`)・`held`(進めなかったイベントと 1 行の理由)の JSON を出す。進めなかったイベントは標準エラーにも 1 行ずつ出る。

### 7.6 決めたこと(字の足りなかった所。どれも「取りこぼさぬ」側に倒した)

- `publish.json` は `issues.model.PublishResult` で読む。通知の欄は読まぬ。
- 手順書が失敗でも、Issue の段が「既にあった」(§7.3)と答えたイベントは、成功として進める。
- 行の無いイベントは、全体を落とさず、そのイベントだけ旧いまま。報告に無いイベントの行は、別の回のファイルを混ぜた印として全体を落とす。
- 1 つでも失敗したイベントが持つ記録は進めぬ(§7.3)。記録の単位が重なるときも同じ。
- まだ記録に無い製品は、イベントが 1 つでも失敗したら製品ごと入れぬ(§7.3)。
- 関数としても公開: `commit.commit_state(old, pending, report, result, publish) -> State`(純関数)、`commit.plan_commit(...)`(進めたイベントと、進めなかった理由つき)、`commit.commit_state_files(...)`(ファイルを読んで書く。口の本体)。`check` は `run.run_check(..., write_state=False, pending_state_path=…)` で同じ事ができる。

## 8. 失敗の記録(`failures.json`)と失敗用 Issue

処理済みの記録(`state.json`)とは別に、「いま何が失敗しているか」を `failures.json` に持つ。置き場は記録のブランチで、`state.json` の隣。`state.json` の形はこの節で変えない。部品は `src/advisory_runbook/failures/`(`model.py` が記録と更新の規則、`issue.py` が失敗用 Issue)。いつ呼ぶか・終了コードは配線(定期実行の口)が決める。この節は部品の側の規則だけを書く。

### 8.1 読み書き

- `load_failures(path)`: ファイルが**無い**ときだけ空の記録を返す。読めない・JSON として壊れている・形が違う(必須の欄が無い・知らない欄がある・同じ失敗の項目が 2 つある・数が 0 以下)ときは `FailuresError`。黙って空にしない(空にすると、Claude を呼び続けるのを止めている数を忘れる)。`{}` は空の記録ではなく「形が違う」。
- `save_failures(path, failures) -> bool`: 一時ファイルに書いてから置き換える。書く字が今のファイルと同じなら**書かず** `False`。変わって書いたら `True`。字はキーを並べ、2 字の字下げ、末尾に改行(git の差分を小さくする)。

### 8.2 形

```json
{
  "schema_version": 1,
  "generation_failures": {"nginx:release:1.30.3": 3},
  "items": [
    {
      "kind": "runbook",
      "product": "nginx",
      "event_key": "nginx:release:1.30.3",
      "stage": "validate",
      "reason": "check 3: quote not found",
      "first_failed_at": "2026-11-27T12:00:00Z",
      "last_failed_at": "2026-11-28T00:00:00Z",
      "consecutive": 3,
      "renotified": false,
      "needs_human": true,
      "info": {
        "version": "1.30.3",
        "cves": ["CVE-2026-1"],
        "urls": ["https://example.invalid/adv/1"]
      }
    }
  ]
}
```

| 欄 | 意味 |
| --- | --- |
| `kind` | `fetch`(製品の取得)・`runbook`(手順書の生成と検証)・`issue`(Issue の作成)・`notify`(通知)・`auth`(認証のシークレットが無い) |
| `product` | `nginx`・`apache`・`php`・`node`、または `null`(`auth` など) |
| `event_key` | あれば。`fetch`・`auth` は `null` |
| `stage` | 失敗した段。`fetch` は取得元の段(`fetch`・`parse`)、`runbook` は手順書の段、`issue` は `issue`、`auth` は `claude`、`notify` は**送り先**(`slack`・`generic`) |
| `reason` | 理由 1 行。空白をたたんで 300 字で切る(全文は Actions のログ)。シークレットの値を入れない責任は作る側(各段) |
| `first_failed_at` / `last_failed_at` | 最初に失敗した時刻・今回(最後)の時刻。タイムゾーン付き |
| `consecutive` | 続けて観測された回数(最初は 1) |
| `renotified` | 24 時間の再通知を試みた(項目ごとに 1 度) |
| `needs_human` | 3 回続けて生成に失敗した `runbook` の項目 |
| `info` | 手順書の冒頭に当たる情報(版・CVE・根拠の URL)。`runbook` の項目で、人が手動で始めるために載せる |
| `generation_failures` | `event_key` ごとの「手順書を生成できなかった回の続けての数」(0 は持たない) |

同じ失敗かどうかは `(kind, product, event_key, 送り先)` で決める。送り先は `notify` だけが使う(Slack と汎用 Webhook は別々に失敗する)。ほかの種類は、段が変わっても同じ項目として数える(検証の段で落ちた物が、次は入力の段で落ちても、続けて失敗している)。`notify` の鍵は取り決めの `notify:<送り先>:<event_key>` に当たる。

### 8.3 更新の規則: `update_failures(prev, observation, now)`

`Observation`(今回の観測)と前回の記録から、新しい記録と「再通知すべき項目」を返す(`FailureUpdate.record`・`.renotify`)。

1. **観測に有る項目**は、最初の時刻・`renotified` を前回から引き継ぎ、ほかは今回の値。続けて観測された回数が 1 増える。
2. **観測に無い項目は直ったとして消す**。ただし次の 2 つは消さずに**そのまま**持ち越す(最後の時刻・回数も変えない)。
   - **今回取得に失敗した製品**(`Observation.fetch_failed`)の項目のうち、`fetch` と `auth` 以外。その製品はイベントを見られなかったので、直ったかどうかを知らない。
   - **`notify` の項目**で、その送り先が `Observation.notify_targets_ok`(今回送れた・または設定から外れた)に入っていないもの。通知は再試行しないので、次の回には観測されない。後の送信が成功するまで(同じ回の後の送信を含む)消さない。

   ただし持ち越した `notify` の項目は、次の外し方で同じ回のうちに外れることがある(上の 2 つとは別の話)。**同じ回の後の送信による外し**: 失敗用 Issue を書けた回に、その後に送る失敗用 Issue の通知・24 時間の再通知のうち、ある送り先へ送った物がすべて `sent` なら、`update_failures` の後で、その送り先の `notify` の項目(この回の物も持ち越した物も)を記録から外す(`scheduled.clear_delivered_notify_items`)。別の送り先・別の種類の項目は外さず、後の通知に `failed` が混じる送り先も外さない。`update_failures` の規則(この節の 1〜5)と `failures.json` の形は変わらない。終了コードは、記録に項目があるか、その回に落ちた通知があれば 8。決めと理由は `docs/notify.md` 8 節。
3. `auth` と `fetch` の項目は、観測されなければ消す(毎回その場で調べるため)。
4. 同じ失敗が 1 回の観測に 2 度入れば、後の物が勝つ。
5. 項目は種類(`auth`・`fetch`・`runbook`・`issue`・`notify`)・製品・`event_key`・段の順に並べる。

### 8.4 生成の続けての失敗と「要人手」

- 数に入れるのは、`Observed(kind="runbook", attempted=True)` の回だけ。**`attempted` は「結果が `failed` かつ `claude_called` が真」のときだけ真にする。** 認証のシークレットが無くて Claude を呼ばなかった回・要人手のため呼ばずに飛ばした回・入力を作れなかった回は `attempted=False`(項目は載せるが数は増えない)。そうしないと、認証の設定漏れが 3 回(18 時間)続いただけで、全イベントが要人手に落ちる。
- 数は `event_key` ごとに、**そのイベントが成功した時**(`Observation.generation_succeeded` に入った時。手順書と検証が通った、または印の Issue が見つかって記録が進む時)か `clear_generation_count(failures, event_key)` でだけ消える。「今回観測に無い」では消えない(取得に失敗した回に数を忘れて、数え直しにならない)。同じ `event_key` が失敗と成功の両方に入ると `ValueError`。
- 数が 3 になった `event_key` の `runbook` の項目は `needs_human` が真。`needs_human(failures, event_key)` は数が 3 以上で真。**呼ぶ側は、Claude を呼ぶ前に必ずこれを調べ、真なら呼ばない**(3 回続けて失敗 → 4 回目から呼ばない)。呼ばなかった回は `attempted=False` で項目を載せ続ける。
- 要人手の項目の文(失敗用 Issue): 「要人手。手動実行(release)で再試行してください。」と、`info` の製品・版・CVE・根拠の URL。
- `new_cve` の要人手は、手動実行(`release`)が作る Issue の `event_key`(`<製品>:release:<版>`)と同じ鍵にならない。そのため項目の文に、**人が Issue を作り、ラベル `advisory-runbook` を付け、本文に印 `<!-- advisory-runbook:event_key=<この項目の event_key> -->` を入れれば、次の定期実行がその Issue を見つけて項目を解く**旨を出す。版が `unknown` の `new_cve` は手動実行の `release` では解けないので、これが唯一の手段(取りこぼさぬ側)。
- 手動実行は記録のブランチに書かない。手動実行が作った Issue は、定期実行が Claude を呼ぶ前に印で見つけ、成功として数を消す(`clear_generation_count` または `generation_succeeded`)。

### 8.5 24 時間の再通知

`RENOTIFY_AFTER`(24 時間)を、項目の**最初の失敗**から数える。過ぎた項目で `renotified` が偽のものを、`FailureUpdate.renotify` に 1 度だけ入れる。**`renotified` は「試みた」時点で真にして記録する**(送れなければ、その失敗が `notify` の項目として載る。送れるまで毎回送り直すことはしない)。直って消えた項目が、後でまた失敗したら、新しい項目として 24 時間を数え直す。持ち越した項目も最初の時刻を引き継ぐので、取得の失敗の回で時計が戻らない。

### 8.6 観測の作り方

`Observation` は 1 回の実行の最後に、各段の結果から作る。

| 材料 | `Observed` | 備考 |
| --- | --- | --- |
| `report.products` の失敗(`ProductFailure`) | `kind="fetch"`・`stage` はその段・`product` | あわせて `fetch_failed` にその製品を入れる |
| `result.json` の `failed`(`EventResult`) | `kind="runbook"`・`stage`・`event_key`・`product`・`reason`・`info`・`attempted = (claude_called)` | 要人手で飛ばしたイベントは `attempted=False` |
| `publish.json` の `failed`(`stage: issue`) | `kind="issue"`・`stage="issue"`・`event_key`・`product`・`reason` | `not_attempted` は手順書の失敗で既に載っている |
| `publish.json` の `notifications` の `failed` | `kind="notify"`・`stage=<target>`・`event_key`・`reason` | 送れた送り先は `notify_targets_ok` に入れる(送り先が設定に無いときも) |
| 認証のシークレットが無い | `kind="auth"`・`stage="claude"`・`reason` | Claude を呼ばない。この回の `runbook` は `attempted=False` |
| 手順書と検証が通った・印の Issue が見つかった | `generation_succeeded` に `event_key` | |

### 8.7 失敗用 Issue: `sync_failure_issue(api, failures, now, lang)`

- ラベルは `advisory-runbook-failure`。**ラベルに加えて本文の見えない印 `<!-- advisory-runbook:failure-issue -->` を持つ Issue だけ**が対象。ラベルだけを人が付けた Issue には触れない。閉じた Issue は書き換えも開け直しもしない。
- 項目が 1 つ以上ある:
  - 開いている Issue が無ければ、ラベルを確かめて(無ければ作る)Issue を作る。`action="created"`。
  - 1 つあれば、本文を今の状態に**書き換える**(コメントは足さない。続く間は新しい通知を出さない)。字が同じなら書かず `unchanged`、書けば `updated`。本文には「本文の更新」の時刻があるので、時刻が進めば書き換わる。
  - **2 つ以上開いていたら、番号の小さい(古い)1 つを残して書き換え、ほかは「重複のため #N にまとめました」とコメントして閉じる**(`merged` に番号)。黙って捨てず、古い本文のまま開いた物も残さない。
- 項目が 0: 開いている物すべてに「回復した」とコメント(その印のコメントが最後に既にあれば足さない)して閉じる。`action="recovered"`。開いている物が無ければ `none`。
- 戻り値 `FailureIssueResult`: `action`・`number`・`url`・`merged`、および `created`(作った回だけ真・配線は作った時だけ `failure_issue` の通知を送る)・`closed`(回復して閉じた)。
- `GitHubError` は捕まえない(配線が「Issue の作成の失敗」として扱う)。
- 本文は `ja`/`en`。項目ごとに種類・製品・`event_key`・段・理由・最初と最後の失敗の時刻(UTC)・続けて失敗した回数・再通知の済み、要人手なら 8.4 の文と `info`。緊急度・優先度を判じる字は入れない。シークレットの値を入れない。
- 外から来る字(理由・`event_key`・CVE・版・URL)は**すべてコードスパンの中**に置く(URL は `<URL>`)。コードスパンの中では `@名前`・`#番号`・`owner/repo#番号` がメンション・リンクにならない。字が `issues` の部品の `neutralize` を通しても変わらぬことを試験で固めている。
- 本文は 60,000 字までに収める(GitHub の上限は 65,536 字)。収まらなければ後ろの項目を省き、「残り N 件は省きました。全件は記録のブランチの failures.json にあります」と書く。
- 通知の題: `failure_issue_notice_title(failures, lang)`(「処理の失敗が N 件あります」)と `renotify_notice_title(item, lang)`(種類・製品・`event_key` だけ。理由は載せない)。通知の部品はこれをエスケープして載せるだけ。

### 8.8 決めたこと(字の足りなかった所)

- 要人手の印は、3 回目の失敗を記録した時点で項目に付く(その次の回から Claude を呼ばない)。失敗用 Issue は人に早く知らせる側に倒した。
- 開いている失敗用 Issue が複数のときは、古い 1 つを残す(番号が小さい物が最初の失敗の経緯を持つため)。
- 再通知の済みは、送れたかではなく試みた時点で付ける。送れなければ `notify` の項目として載る(同じ項目の通知を毎回送り直して、送り先を叩き続けない)。
- `notify` の項目は、同じ送り先への送信が後で成功するまで消さない(次の回は再試行しないので、そうしないとすぐ「回復」になり、送り先の不具合が見えなくなる)。
