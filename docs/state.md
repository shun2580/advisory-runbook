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

## 4. 実行の口

```
python -m advisory_runbook check [--product nginx|apache|php|node ...] [--state state/state.json]
                                 [--output report.json] [--no-write-state]
python -m advisory_runbook release --product php --version 8.4.28 [--output report.json]
```

- `check`: 既定は 4 製品すべて。`--product` は繰り返せる。`--no-write-state` は検知だけで記録を触らぬ。既定では、取得に成功した製品の記録を実行の最後に更新する。
- `release`(手動実行): 指定の製品・版のリリースを、**記録に関わらず** `new_release` として出す。記録は触らぬ(`state_written: false`)。サポート外の系列でも出す(名指しされたため。状態は `series` に出て、`notes` に書く)。取得元に無い版は**失敗(終了コード 2・`not_found`)**で、空の成功にはしない。セキュリティ修正の無い版はイベント無し・`notes` に書いて 0。

## 5. 配線(どこから呼ばれるか)と、次(#02・#03)に残る判断

- `__main__.py` → `cli.main` → `run.run_check` / `run.run_release` → `run.collect_one`(製品ごと `sources/<product>.py` の `fetch`→`parse`。1 製品の失敗は他を止めぬ)→ `detect.detect`(製品ごと)→ `state.save_state`。
- **記録の更新の時点**: 今の `check` は、検知した直後(Issue 作成などの後続処理より前)に記録を更新する。仕様の処理の流れ(9. 最後に記録を更新)に合わせるには、#02・#03 で「検知(`--no-write-state`)→ 手順書・Issue → 成功したものだけ記録」の分け方にする要がある。後続が失敗したのに記録だけ進むと、そのリリースを取りこぼす。この関数の分け方(`detect` は純・`save_state` は別)はそのためのもの。**判断は #03 の設計で**(ここでは決めぬ)。
- 手動実行は記録を触らぬので、取りこぼしの補完に使っても二重通知の状態にならぬ。

## 6. 決めたこと(決めた者=implementer。どれも「取りこぼさぬ側」に倒した)

- 道具の初回の刻を記録の先頭(`initialized_at`)に持つ。理由: 最初の回に取得できなかった製品が後で成功した時に、その製品の「初回」として黙って記録すると、失敗の間に出たセキュリティリリースを知らせぬまま呑むため。
- 道具の初回の後に初めて成功した製品は、道具の初回の日(UTC)以後のリリースを出す。理由: 失敗していた間の分を拾うため。**同じ日は出す側**(リリースの時刻は分からず、初回より前に出た分を一件余分に出すことはあっても、落とすことは無い)。
- 日付の無いリリース・日付の無いアドバイザリは、道具の初回の後に初めて成功した製品では**要確認として出す**。理由: 新しいかどうか判らぬ物を黙って記録だけにすると取りこぼすため。
- 修正の版を**読めなかった**アドバイザリは、`review_note` 付きで出す。理由: 読み損ねた修正を「修正なし」と同じ扱いにすると、直せる脆弱性を知らせぬまま呑むため。
- 取得元が「修正版は無い」と明言した物だけを、出さずに記録する。理由: 動くべきリリースが無く、仕様が出さぬとしているため。部品は明言した時だけ `no_fix_stated=true` を渡す(迷う物は `false` のままにし、理由を付ける)。
- `no_fix_stated`・題・回避策の変化は `advisory_update` の `changes` に出る。ハッシュの版(`"v"`)は 3 に上げた(欄を足したため。記録の作り直しは、まだ記録が無いので要らぬ)。
- 取得元の題(`title`)と回避策の本文(`workaround`)を `Advisory` に持つ。題は取得元に在れば部品が必ず運び、無い取得元だけ `None`(その部品の説明に書く)。回避策は取得元が書いている時だけ。どちらもハッシュに入れる。理由: 公式の本文を捨てず、題や回避策の変更も取りこぼさず更新として出すため。
