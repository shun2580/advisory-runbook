# 手順書の Markdown の作り方

手順書は 3 つの部分から成る(仕様の「手順書の構成」)。このファイルは、スクリプトが機械的に作る部分の作り方を書く。`## 0. 冒頭` の節から始め、以降の節は、それを作る部品が同じファイルに続きを足す。

## 0. 冒頭(`src/advisory_runbook/runbook/header.py`)

```python
build_header(event: NewRelease | NewCve, ending_series: Sequence[EndingSeries], lang: "ja" | "en" = "ja") -> str
```

- 入力は `check` / `release` の報告(`events.Report`、`docs/state.md` §3)の `events` の 1 つ、報告の `ending_series`、言語。`advisory_update` は手順書の対象ではない(別の短い Markdown になる)ので受け付けない。
- 出力は `## 0. 冒頭`(英語は `## 0. Overview`)で始まり、末尾に改行 1 つの Markdown 文字列。節の見出しは `###`。**言語モデルは使わない**。
- 同じ入力からは同じ字になる。実行の時刻・乱数は読まない。出る日付は、報告の値(公開日・サポート終了日)だけ。生成の日時は、全体の組み立ての側で 1 か所に置く。
- 緊急度・優先度を判定する文は入れない(仕様の「判定」)。深刻度は取得元の語をそのまま出す。
- 取得元の文字(版の式・CVE の理由など)は外部の文章として扱う。表の中身はコードスパンに入れ(`|` は `\|`、バッククォートを含むときは囲みを長くする)、文の中の文字は Markdown の記号をエスケープする。

### 節の並びと、何の欄から出すか

| 節 | 中身 | 出どころ |
| --- | --- | --- |
| 免責 | 固定文言(引用ブロック。見出しのすぐ下) | 仕様の「免責の表示」の文を字のとおり(`DISCLAIMER_JA`)。英語は `DISCLAIMER_EN` |
| 対象のリリース | 製品名・リリースの版・公開日・系列とサポート期間 | `NewRelease`: `release.version`・`release.released_on`・`series`(`SeriesStatus`)。`NewCve`: `release_versions`(CVE が後から付いた既存のリリース)・`series`(修正が出た系列) |
| CVE の一覧 | 表: アドバイザリ ID・CVE・深刻度・影響バージョン・修正バージョン | `advisories`(`NewRelease`)または `advisory`(`NewCve`)の `advisory_id`・`cve_ids`・`severity`・`affected_versions`・`fixed_versions`(並びは報告のまま) |
| 要確認の事項 | 収集の段が「要確認」とした理由の再掲 | `review_note`・`release.review_reasons`・各 `advisory.review_reasons`。**無ければ節ごと出さない** |
| サポート終了が近い系列 | 系列ごとに 1 行。仕様の警告文 | 下記 |
| 修正が出ている系列(nginx) | 「修正が出ているのはこの2系列のみ」 | 下記。nginx のときだけ |

### 値が無いときの書き方(空にも推測にもしない)

| 欄 | 無いとき |
| --- | --- |
| `released_on` が `None` | `不明(取得元に日付がない)` |
| `severity` が `None` | `不明(取得元が示していない)`(nginx は常にこれ。語の読み替えはしない) |
| `cve_ids` が空 | `CVE 未割当(要確認)` |
| `fixed_versions` が空 | `no_fix_stated` が真: `修正版なし(取得元が明記)`。偽: `要確認(修正版を取得元から読み取れなかった)` |
| `NewCve.release_versions` が空 | `不明(結び付くリリースを取得元から読み取れなかった)` |
| `NewCve.series` が空 | `系列: 要確認(修正版を取得元から読み取れなかった)` |
| `ends_on` が `None`(`supported`) | `サポート終了日は公表なし`(nginx・Apache httpd) |
| サポート表に行が無い(`unknown`) | `サポート期間は不明(取得元のサポート表に行がない)` |
| `ended` / `not_started`(手動実行で名指しされた版) | `サポート終了済み(終了日 …)` / `サポート開始前`。下の 90 日前の警告文は付けない |

### サポート終了が近い系列の警告

- 対象の系列は、**そのイベントが関わる系列**(`NewRelease` は `series` の 1 つ、`NewCve` は `series` の全部)。報告の `ending_series` にある別の系列は、そのイベントの系列でなければ出さない(例: PHP 8.4.28 の手順書に 8.2 の警告は出ず、8.2.36 の手順書に出る)。
- 次のどちらかなら警告する: そのイベントの `SeriesStatus.ending_soon` が真、または `ending_series` に同じ製品・同じ系列がある。残り日数は `SeriesStatus.days_until_end`(無ければ `ending_series` の値)。窓は `events.END_WARNING_DAYS`(90 日・ちょうど 90 日は出す・91 日は出さない・終了日当日は出す)。
- 文は仕様のとおり: 「この系列のサポート終了まで残り◯日。修正版への更新とあわせて、新しい系列への移行を検討してください」(`ENDING_WARNING_JA` の `{days}`)。どの系列かを行頭に添える(`**PHP `8.2`**(終了日 2026-12-31): …`)。
- 終了日を公表しない製品(nginx・Apache httpd)は `ends_on` が無いので出ない。

### nginx の「修正が出ているのはこの2系列のみ」

- 系列は、イベントの全アドバイザリの `fixed_versions` の各版から `series_of` で求め、重複を除き、数の順(`1.9` は `1.10` の前)に並べる。
- ちょうど 2 系列: 仕様の文(「この一覧の CVE について、修正が出ているのはこの2系列のみ: …」)。
- 2 系列でない(1・3 以上): 数を偽らず `次の{n}系列のみ(2系列とは限らない。取得元のデータのとおり)` と、データのとおりの系列を並べる。0 系列(修正なしと明記された物だけ等)は `読み取れなかった(要確認)`。
- 修正版を読み取れなかった CVE(`no_fix_stated` が偽で `fixed_versions` が空)が 1 つでもあれば、`一覧が完全でない可能性がある(要確認)` を添える。

### 英語

スクリプトが作る文は、すべて日本語と英語の両方を持つ(`header.py` の `_JA` / `_EN`)。仕様に英語の文が無い免責と警告は、意味を変えぬ訳を定数(`DISCLAIMER_EN`・`ENDING_WARNING_EN`)に置いた。言語が `ja` `en` 以外なら `ValueError`(黙って日本語に戻さない)。
