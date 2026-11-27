# GitHub Issue を出す部品(`issues/`)

`runbook` が作った手順書(Markdown)を、GitHub の Issue として出す部品。実装は `src/advisory_runbook/issues/`。GitHub への口は `github/api.py` の `GitHubApi`(Issue・コメント・ラベルの各口)で、この部品はそれだけを通して読み書きする。試験は `tests/memory_github.py`(メモリの偽)で行い、本物の GitHub には送らない。

通知(Slack など)は送らない。通知は、この部品の結果(`publish.json`)から作って送る別の部品の仕事(§9)。

## 1. 何を作るか

入口は `issues.publish_events(report, result, *, api, lang) -> PublishResult`。`report` は `check` / `release` の報告、`result` は同じ報告に対する `runbook` の結果(同じ長さ・同じ順。合わなければ `ValueError`)。報告のイベントごとに 1 件を処理する。

| イベント | 手順書(`runbook` の結果) | ここで作る物 |
| --- | --- | --- |
| `new_release` | あり | Issue 1 つ(本文 = 手順書) |
| `new_cve` | あり | Issue 1 つ(本文 = 手順書) |
| `advisory_update` | あり(短い note) | そのアドバイザリの Issue に**コメント**(無ければ更新だけの Issue) |
| どれでも | 失敗(`status: failed`) | 何も作らぬ(`not_attempted`) |

GitHub の一覧は、最初に要るときに 1 回だけ読む(`list_issues(label="advisory-runbook", state="all")`)。イベントが 0 件、または手順書がすべて失敗なら、GitHub を一度も呼ばぬ。**検索の API は使わぬ**(索引に遅れがあり、作ったばかりの Issue が見つからぬことがあるため)。

## 2. 題とラベル

題の形(`lang` で言語が決まる。製品名は手順書と同じ表記: nginx・Apache httpd・PHP・Node.js):

| 種類 | ja | en |
| --- | --- | --- |
| `new_release` | `[advisory-runbook] nginx 1.30.3 セキュリティリリース(CVE 2 件)` | `[advisory-runbook] nginx 1.30.3 security release (2 CVEs)` |
| `new_cve` | `[advisory-runbook] nginx 既存リリースに付いた新しい CVE: <アドバイザリ id>(CVE 1 件)` | `[advisory-runbook] nginx new CVE on an existing release: <advisory id> (1 CVE)` |
| 更新だけの Issue | `[advisory-runbook] nginx アドバイザリ <id> の更新` | `[advisory-runbook] nginx advisory <id> updated` |

- CVE の数は、そのイベントのアドバイザリが持つ CVE ID の重複を除いた数。0 のときは `CVE 番号なし` / `no CVE id`、1 のときは `CVE 1 件` / `1 CVE`。
- 題は 1 行で、200 字を超えたら切って `…` を付ける(GitHub の題の上限は 256 字)。
- 題は、製品・版(またはアドバイザリ id)・CVE の数だけを言う。緊急度・優先度を判定する語は入れぬ(試験で確かめる)。

ラベル(無ければ `ensure_label` で作る。同じ実行の中では 1 つのラベルにつき 1 回だけ呼ぶ。Issue を作る前に済ませる):

| ラベル | 付く条件 |
| --- | --- |
| `advisory-runbook` | すべての Issue(重複の確認はこのラベルの一覧を読む) |
| `product:<製品>` | すべての Issue(例 `product:nginx`) |
| `needs-review` | 手順書に「要確認」がある(`runbook` の結果の `needs_review`。定義は `docs/runbook-wiring.md` §4) |
| `unverified-command` | ルール集に無いコマンドが手順書にある(結果の `unverified_commands` が 1 以上) |
| `advisory-update` | 更新だけの Issue |

2 つの値は、手順書を作る時に分かった値を結果から受け取る。Markdown を読み返して当てることはしない。コメントにはラベルを付けぬ。

## 3. 印(見えない目印)

Issue の本文の先頭(と、更新コメントの先頭)に、HTML コメントの印を 1 行ずつ置く。後の実行がこれで「前の実行が作った物」を見つける。

```
<!-- advisory-runbook:event_key=nginx:release:1.30.3 -->
<!-- advisory-runbook:advisory=nginx:CVE-2026-100001 -->
<!-- advisory-runbook:update=nginx:CVE-2026-100001:<content_hash> -->
<!-- advisory-runbook:parts=3 -->
<!-- advisory-runbook:continuation=<event_key>:2/3 -->
```

| 印 | どこに | 意味 |
| --- | --- | --- |
| `event_key` | Issue の本文 | その Issue を作ったイベント(`<製品>:release:<版>`・`<製品>:cve:<id>`・`<製品>:update:<id>`) |
| `advisory` | Issue の本文(扱うアドバイザリごとに 1 つ) | `<製品>:<アドバイザリ id>`。このアドバイザリの更新は、この印のある Issue に書く |
| `update` | 更新だけの Issue の本文・更新コメントの先頭 | 書いた更新の 1 つ。`content_hash` は更新後のアドバイザリの内容のハッシュ(`Advisory.content_hash()`)で、同じアドバイザリの更新を 1 つずつ区別する |
| `parts` | 本文(分けたときだけ) | 本文と続きのコメントを合わせた部分の数 |
| `continuation` | 続きのコメントの先頭 | `<値>:<番号>/<部分の数>`(値は `event_key` か `update` の値) |

- **印は先頭の連続した行だけ読む**。本文の途中や、原文の引用(コードブロックの中)に印と同じ形の字があっても、印とは扱わぬ(試験で確かめる)。
- 値は符号化する: `A-Za-z0-9._:/-` 以外の字は `%XX`(UTF-8)にし、`--` は `-%2D` にして、コメントを途中で閉じられぬようにする。同じ値は同じ字になるので、印は字の一致で照らす。
- 印の値(アドバイザリ id・版)に改行や `-->` があっても、印は 1 行のまま。
- 置き換えた Issue(§7.3)には `superseded=<event_key>` の印だけを残し、上の印は外す。

## 4. 二重作成の防止

`new_release` / `new_cve`:

1. 一覧(閉じた Issue も含む)の中から、先頭の印の `event_key` が同じ Issue を探す。複数あれば番号の小さい方。
2. 見つかれば**作らず成功**にする(`action: already_exists`)。Issue が閉じていても作らず、開け直さぬ。
3. 無ければ作る(`action: created`)。

これで、Issue を作った後・記録を進める前にジョブが落ちても、次回に Issue が二重にならぬ。

**手動実行との関係**: 手動実行(`release`)も報告の `new_release` イベントを作るので、`event_key` は定期実行と同じ `<製品>:release:<版>` になる(試験で確かめる)。手動実行が作った Issue は、定期実行が同じ版のイベントを検知したとき `already_exists` として見つかる。

## 5. アドバイザリの更新(`advisory_update`)

1. 一覧から、`advisory` の印が `<製品>:<アドバイザリ id>` に一致する Issue を探す(閉じた Issue も含む。複数あれば番号の小さい方)。
2. 見つかった場合:
   - その Issue の本文が、この更新の `update` の印をすでに持っていれば(更新だけの Issue がこの更新のために作られていた)、何もせず成功(`update_issue_exists`)。
   - そうでなければ、その Issue のコメントを読み、先頭にこの更新の `update` の印を持つコメントがあれば、何もせず成功(`comment_exists`)。無ければ、更新の note(`update.build_update` の Markdown)を、先頭に `update` の印を付けた**コメント**として書く(`commented`)。**閉じた Issue でもコメントし、開け直さぬ**。
3. 見つからぬ場合(道具を入れる前のアドバイザリの更新など): **更新だけの Issue** を作る(`update_issue_created`)。ラベルは `advisory-runbook`・`product:<製品>`・`advisory-update`。本文の先頭の印は `event_key`・`advisory`・`update`。黙って捨てぬ。この Issue も上と同じ印を持つので、同じ更新で二重に作らず(`update_issue_exists`)、次の更新はこの Issue へのコメントになる。

`content_hash` が違えば別の更新としてコメントになる。更新後の記録が進まなかったアドバイザリは旧い `content_hash` のまま次回も更新として出るが、コメントは印で二重にならぬ。

## 6. 本文に入れる前の処理

手順書の字には、外から読み取った字(要約・確認項目・判定基準・コマンドの目的・取得元の題や要確認の理由)が入る。Issue やコメントに載せる前に、**コードブロックとインラインコードの外**にある次の字を、働かぬ形(インラインコードで囲む)にする: `neutralize`(`issues/sanitize.py`)。

| 対象 | 例 | 変換 |
| --- | --- | --- |
| メンション | `@name`・`@org/team` | `` `@name` `` |
| メールアドレスの形 | `a.b@example.com` | `` `a.b@example.com` ``(1 つの囲みに丸ごと) |
| Issue・PR の参照 | `#123`・`GH-123`(大小どちらも)・`owner/repo#123` | `` `#123` `` など |
| コミットの hash | 7〜40 字の 16 進で、英字(a〜f)と数字の両方を含む物 | `` `abcdef1` `` |

- そのまま残す物: フェンスのコードブロックの中(原文の引用はここにあり、**1 字も変えぬ**)・すでにあるコードスパンの中・URL(`<https://…>` と `https://…`。URL の中の `#` や `@` はリンクの一部)。
- 数字だけの 7 字以上の並び(`1234567`)と、英字だけの語(`defaced`)は hash として扱わぬ(数や語であることが圧倒的に多く、GitHub はコミットが実在するときだけリンクにするため)。
- 字に元からある `\_` のようなバックスラッシュの逃がしは、囲みの中では外す(囲みの中は書いたとおりに見えるため)。
- 同じ処理を 2 度掛けても変わらぬ(囲んだ物は囲みの外に無いため)。
- 題にはこの処理を掛けぬ(題は 1 行に整え、200 字で切る)。題は製品・版・アドバイザリ id・数だけで、外の文章を含まぬ。

### 6.1 公式の頁で確かめた事

確かめた日時: 2026-11-27 15:53〜16:05 JST の間に取得(頁の本文を取得して読んだ)。出典は docs.github.com の次の頁だけ。

| 頁 | 確かめた事 |
| --- | --- |
| https://docs.github.com/en/get-started/writing-on-github/getting-started-with-writing-and-formatting-on-github/basic-writing-and-formatting-syntax | メンション: `@name` は通知を起こす(「This will trigger a notification and bring their attention to the conversation.」)。チームは `@organization/team-name`。読める権限が無い人には通知されぬ。インラインコード: 「The text within the backticks will not be formatted.」。フェンス: 「use triple backticks」。逃がし: 「use \ before the Markdown character」(例は `*`)。題: 「The Markdown formatting will not be ignored in the title of an issue or a pull request.」 |
| https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/autolinked-references-and-urls | Issue・PR の参照(`#26`・`GH-26`・`Username/Repository#26`)は自動でリンクになる。コミットの SHA は短いリンクになる(`Username/Repository@SHA` も表にある)。標準の URL はリンクになる。「Autolinked references are not created in wikis or files in a repository.」 |
| https://docs.github.com/en/rest/issues/issues#create-an-issue | `POST /repos/{owner}/{repo}/issues`。本文の `body` は「The contents of the issue.」。「This endpoint triggers notifications.」。ラベルは書き込み権限が無いと黙って落ちる。 |
| https://docs.github.com/en/rest/issues/comments#create-an-issue-comment | `POST /repos/{owner}/{repo}/issues/{issue_number}/comments`。`body` は「The contents of the comment.」。「This endpoint triggers notifications.」 |
| https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api / https://docs.github.com/en/rest/guides/best-practices-for-using-the-rest-api | 「no more than 80 content-generating requests per minute」「no more than 500 content-generating requests per hour」。Issue の本文・コメントの**字数の上限は書かれていない**。 |

### 6.2 公式の頁が何も言っていない事(実機が要る)

次は上の頁のどこにも書かれていなかった。推測で「働かぬ」と書かず、実機での確かめに回す。

1. **コードスパン・コードブロックの中で、`@name` が通知を起こさず、`#123`・`GH-123`・hash がリンクにならぬか**。公式の頁は「中の字は書式にならぬ」としか言わず、メンションと自動リンクについては何も書いていない。
2. **`\@name`(バックスラッシュ)でメンションが止まるか**。逃がしの頁の例は `*` だけで、`@` と `#` について何も言わぬ。
3. 通知を起こす・リンクになる字の**下限**(コミットの hash は何字から・`GH-` の大小)。
4. 本文・コメントの**上限の字数**(§7)。

この部品は、1 についてインラインコードで囲む形を採る(公式が「書式にならぬ」と言う、最も狭い囲み)。囲みの外に `@名前`・`#番号`・`GH-番号`・`owner/repo#番号` が残らぬことは試験で確かめる(試験は、囲みとフェンスを消した残りを別の走査で調べ、この部品の正規表現とは共有しない)。**囲みの中で本当に通知もリンクも起きぬか**は、実機で、無関係の試験用 Issue に `` `@名前` `` と `` `#1` `` を書いて確かめる(手順は `docs/first-run.md`)。確かめるまでは、囲みの中が働かぬことは公式で確かめた事ではない。

## 7. 本文の上限と分割

### 7.1 上限の値

公式の頁は本文・コメントの字数の上限を書いていない(§6.1)。よく引かれる 65,536 は公式の頁で確かめられなかったので、**実機が要る**。確かめられるまで、安全な側(小さい側)の値を置く:

- 1 つの本文・1 つのコメントの大きさの上限は **60,000 バイト**(`split.LIMIT_BYTES`。UTF-8 のバイト数で数える。字数で数えると日本語は上限が字数かバイトかで結果が変わるので、字数以上になるバイトで数える側に倒した)。
- 理由: 65,536 に届かぬ値で、しかもバイトで数えるので、上限が字数でもバイトでも超えぬ。小さく数える代わりに、長い手順書はコメントに分かれるだけで、失敗にはならぬ。

### 7.2 分け方

印と(分けるときの)末尾の一文を含めた全体が上限を超えるとき:

1. 手順書の字を、**見出しの切れ目**で分ける。まず `##` の前で切り、それでも長い塊は、その中の `###` の前で、さらに `####`…`######` の前で切る。フェンスのコードブロックの中の `#` で始まる行は見出しではない(フェンスの途中では切らぬ)。
2. 隣り合う塊は、上限に収まる間だけつなぎ直す。**字は 1 字も落とさず、順序も変えぬ**(部分をつなぐと元の字に戻る。試験で確かめる)。
3. 最初の部分が Issue の本文、残りが続きのコメント(順に 1 つずつ)。
4. 本文の先頭の印に `parts=<部分の数>` を足し、本文の**末尾**に一文を置く: ja `続きはコメントにあります。` / en `The rest continues in the comments below.`。続きのコメントの先頭は `continuation=<値>:<番号>/<部分の数>` の印。更新コメントが分かれるときも同じ形。
5. 見出しで切っても 1 つの塊が上限に収まらぬ(長い引用 1 つ、見出しの無い長い段落など)ときは、**途中で切って捨てず、失敗にする**。理由は `the text is too long for GitHub and cannot be split: …`。Issue は何も作らぬ。

### 7.3 途中で止まった場合

分けた本文は「Issue を作る → 続きのコメントを順に書く」の順に書くので、続きのコメントの途中で落ちると、続きが欠けた Issue が残る。

- そのイベントはその回に `failed`(`reason` は `the issue was made but a continuation comment failed: …`)。結果に Issue の番号と、書けたコメントの URL を残す。記録は進まぬので、次回また出る。
- 次回、`event_key` の印で見つけた Issue の `parts` が 2 以上のとき、続きのコメントの印(2〜`parts`)がそろっているかを確かめる。**そろっていれば**そのまま成功(`already_exists`)。**欠けていれば**、その Issue の印をすべて外し(`superseded=<event_key>` の印だけを残す)、「続きのコメントが揃っていなかったため新しい Issue に置き換えた」と書いて閉じ、**新しい Issue を作り直す**(`created`)。再実行で手順書を作り直すと字が変わりうるので、足りぬ部分だけを後から継ぎ足すことはせぬ。
- 更新のコメントが分かれていて続きが欠けた場合は、置き換えず `failed`(`the update was posted but its continuation comments are incomplete`)。更新の note は短く、実際に上限へ届くことはまず無い。

## 8. 失敗

1 つのイベントの失敗で、他のイベントを止めぬ。失敗は `status: failed`・`stage: issue`・1 行の `reason`。

| 場面 | `reason` の例 |
| --- | --- |
| GitHub が断った・口が失敗した(`GitHubError`) | `GitHubError` の 1 行(トークンの値を含まぬ約束) |
| 手順書のファイルが読めぬ | `could not read the runbook file: FileNotFoundError` |
| 上限に収まらぬ | `the text is too long for GitHub and cannot be split: …` |
| 続きのコメントが書けぬ | `the issue was made but a continuation comment failed: …` |
| 想定外の例外 | `unexpected error: <例外の型名>`(例外の文は載せぬ) |

- `reason` は空白を詰めて 1 行にし、300 字で切る。
- 手順書が失敗したイベントは `not_attempted`(GitHub を呼ばぬ。`stage`・`reason` は `null`)。
- 失敗したイベントは記録を進めぬので、次回もう一度出る。Issue を作った後に失敗した場合も、次回は §4・§7.3 のとおり二重にならぬ。

## 9. 結果(`publish.json`)

`PublishResult`(`issues/model.py`)。報告のイベントと同じ順で 1 件ずつ。

```json
{"schema_version": 1,
 "results": [
   {"event_key": "nginx:release:1.30.3", "kind": "new_release", "product": "nginx",
    "status": "success", "action": "created",
    "issue_number": 12, "issue_url": "https://github.com/…/issues/12",
    "comment_urls": [], "stage": null, "reason": null}],
 "notifications": []}
```

- `status`: `success`・`failed`・`not_attempted`。`success` は `action`・`issue_number`・`issue_url` がそろい、`stage`・`reason` は `null`。`failed` は `stage`(`issue`)と 1 行の `reason` があり、`action` は無い(Issue があれば `issue_number` を残す)。`not_attempted` は他がすべて空。
- `action`: `created`・`already_exists`・`commented`・`comment_exists`・`update_issue_created`・`update_issue_exists`。
- `comment_urls`: **この実行で**書いたコメント(続きのコメントを含む)。`comment_exists` では見つかった既存のコメントの URL。
- `notifications` は、通知を送る側が埋める(各 `{"target", "kind", "event_key", "status", "reason"}`)。この部品は空で返す。

通知を送る側が見るべき対応(通知は「今回、作った・書いた」ときだけ。すでにあった物は送らぬ):

| `action` | 通知の種類 |
| --- | --- |
| `created`・`update_issue_created` | `issue_created` |
| `commented` | `update_commented` |
| `already_exists`・`comment_exists`・`update_issue_exists` | 送らぬ(前の実行で作った物。前の実行が通知の前に落ちていた場合、その通知は出ない) |

## 10. 決めたこと(字の足りなかった所。どれも「正確さを落とさぬ」側に倒した)

- **決め 1: 上限は 60,000 バイト**。公式の頁に字数の上限が無いので、安全な小さい側を、バイトで数えて置いた(§7.1)。実機で確かめた値が分かれば `LIMIT_BYTES` を変える。
- **決め 2: メンションなどはインラインコードで囲む**。公式の頁はコードの中の働きを書いていないので、囲みの中が働かぬことは「実機が要る」とした(§6.2)。囲みの外に何も残さぬことだけを試験で保証する。
- **決め 3: hash は「英字と数字の両方を含む 7〜40 字の 16 進」だけ**。数字だけ・英字だけは hash とみなさず囲まぬ(§6)。数字だけの hash がリンクになる場合があっても、それはリンクが付くだけで、公式の頁にはコミットの参照が通知を起こすとは書かれていない。
- **決め 4: 続きが欠けた Issue は、置き換えて作り直す**。足りぬ部分だけを継ぎ足すと、作り直した手順書の字と食い違うため(§7.3)。
- **決め 5: `needs_review` は手順書が「要確認」の印を 1 か所でも出すとき真**。冒頭の「要確認の事項」を決める `header.review_lines` に、表・各 CVE の節・渡せなかったアドバイザリの印を足した(`docs/runbook-wiring.md` §4)。取りこぼさぬ側(要確認に倒す側)。ラベルは付きすぎても害が小さく、付かぬと見落とす。
- **決め 6: 更新のコメントが続きまで欠けたときは置き換えず失敗**。更新の note は短く、実際に起きぬため(§7.3)。
- **決め 7: `advisory` の印のある Issue が複数あるときは番号の小さい方**に更新を書く。最初に作られた Issue が元の議論の場所のため。
- **決め 8: 手順書のファイルを読めぬ・上限に収まらぬ・想定外の例外は、そのイベントの失敗**として扱い、他のイベントを止めぬ(§8)。
- **決め 9: 題は 200 字で切る**(GitHub の上限 256 字より小さい側)。
- **決め 10: 更新だけの Issue にも `event_key` の印を付ける**。重複の確認の「同じ `event_key`」の規則が、すべての Issue で同じに効くため。

## 11. 実機が要る事

1. 本文・コメントの上限の字数(字かバイトか・値)。
2. コードスパン・コードブロックの中で、メンション・`#番号`・`GH-番号`・hash が働かぬこと。
3. `\@name` でメンションが止まるか(この部品は頼らぬ)。
4. 上限を超える長さの Issue がコメントに分かれて 1 つに読めること(`parts` と続きのコメントの印)。
