# GitHub Issue を出す部品(`issues/`)

`runbook` が作った手順書(Markdown)を、GitHub の Issue として出す部品。実装は `src/advisory_runbook/issues/`。GitHub への口は `github/api.py` の `GitHubApi`(Issue・コメント・ラベルの各口)で、この部品はそれだけを通して読み書きする。試験は `tests/memory_github.py`(メモリの偽)で行い、本物の GitHub には送らない。

通知(Slack など)は送らない。通知は、この部品の結果(`publish.json`)から作って送る別の部品の仕事(§9)。

## 1. 何を作るか

入口は `issues.publish_events(report, result, *, api, lang, index=None) -> PublishResult`。`report` は `check` / `release` の報告、`result` は同じ報告に対する `runbook` の結果。結果の各項目は `event_key` で報告のイベントに結び付く(報告に無い `event_key`・種類や製品の合わぬ項目があれば `ValueError`)。**結果に項目が無いイベント**(例えば、すでに Issue があるので手順書を作らなかったイベント)もある。報告のイベントごとに 1 件を処理する。

| イベント | 手順書(`runbook` の結果) | ここで作る物 |
| --- | --- | --- |
| `new_release` | 成功 | Issue 1 つ(本文 = 手順書) |
| `new_cve` | 成功 | Issue 1 つ(本文 = 手順書) |
| `advisory_update` | 成功(短い note) | そのアドバイザリの Issue に**コメント**(無ければ更新だけの Issue) |
| どれでも | 失敗、または結果に項目が無い | 何も**作らぬ**。ただし、そのイベントのために前に作った Issue(コメント)を探し、あれば成功(`already_exists` など)、無ければ `not_attempted` |

「前に作った物があれば成功」にするのは、印のある Issue は検証に通った手順書からしか作られぬので、そのイベントの手順書と Issue は過去に両方できているため。次の回で手順書の生成が失敗しても、Issue のあるイベントは取りこぼしにも二重にもならぬ。

GitHub の一覧は、最初に要るときに 1 回だけ読む(`list_issues(label="advisory-runbook", state="all")`)。イベントが 0 件なら GitHub を一度も呼ばぬ。**検索の API は使わぬ**(索引に遅れがあり、作ったばかりの Issue が見つからぬことがあるため)。

### 公開している口

- `issues.IssueIndex(api)`: 一覧を 1 回だけ読んで使い回し、Issue を作った・置き換えた時に一覧を更新する。`publish_events(..., index=index)` に同じ物を渡すと、一覧を読み直さぬ。
- `IssueIndex.find_existing(event) -> Issue | None`: そのイベントのために前に作った Issue(更新ならコメントのある Issue)。手順書を作る前(Claude を呼ぶ前)の照らしに使える。`new_release` はイベントの印、`new_cve` はイベントの印**または**そのアドバイザリの `advisory` の印を持つ Issue(更新だけの Issue は除く)。`advisory_update` はこの更新のための更新だけの Issue か、この更新の印で始まるコメントのある Issue。
- `issues.issue_title(event, lang)`: Issue の題(通知の題に同じ字を使うため)。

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

**ラベルが付いたかの確認**: Issue を作ったら、作成の応答の `labels` に、付けたかった物がすべて入っているかを確かめる(大文字小文字は区別せぬ。GitHub のラベル名はそう扱う)。GitHub は、push の権限が無いトークンでは、新しい Issue のラベルを**黙って捨てる**("Labels are silently dropped otherwise"。`docs/ci.md` 3 節)。足りなければ、そのイベントは `failed`(`stage: issue`・`reason` に足りぬラベルの名)にする。Issue 自体は作られていて、結果に `issue_number`・`issue_url` が入る。後からラベルを足す口は持たぬ(足す口も同じ権限で落ちうるため)。

## 3. 印(見えない目印)

Issue の本文の先頭(と、更新コメントの先頭)に、HTML コメントの印を 1 行ずつ置く。後の実行がこれで「前の実行が作った物」を見つける。

```
<!-- advisory-runbook:event_key=nginx:release:1.30.3 -->
<!-- advisory-runbook:advisory=nginx:CVE-2026-100001 -->
<!-- advisory-runbook:content=nginx:CVE-2026-100001:<content_hash> -->
<!-- advisory-runbook:update=nginx:CVE-2026-100001:<content_hash> -->
<!-- advisory-runbook:part=<event_key>:1/3 -->
<!-- advisory-runbook:part=<event_key>:2/3 -->
```

| 印 | どこに | 意味 |
| --- | --- | --- |
| `event_key` | Issue の本文 | その Issue を作ったイベント(`<製品>:release:<版>`・`<製品>:cve:<id>`・`<製品>:update:<id>`) |
| `advisory` | Issue の本文(扱うアドバイザリごとに 1 つ) | `<製品>:<アドバイザリ id>`。このアドバイザリの更新は、この印のある Issue に書く |
| `content` | `new_release`・`new_cve` で作った Issue の本文(扱うアドバイザリごとに 1 つ) | `<製品>:<アドバイザリ id>:<content_hash>`。その Issue を作ったときの、アドバイザリの内容のハッシュ。あとで同じイベントでその Issue が見つかったとき、アドバイザリがそのあと変わっていないかを照らす(§4.1) |
| `update` | 更新だけの Issue の本文・更新コメントの先頭 | 書いた更新の 1 つ。`content_hash` は更新後のアドバイザリの内容のハッシュ(`Advisory.content_hash()`)で、同じアドバイザリの更新を 1 つずつ区別する |
| `part` | 分けたときの本文と、続きのコメントの先頭(**分けた各片に 1 つ**) | `part=<値>:<番号>/<部分の数>`。値は Issue なら `event_key`、更新のコメントなら `update` の値。どの片が欠けたかを、この印で言える |

- **印は先頭の連続した行だけ読む**。本文の途中や、原文の引用(コードブロックの中)に印と同じ形の字があっても、印とは扱わぬ(試験で確かめる)。
- 値は符号化する: `A-Za-z0-9._:/-` 以外の字は `%XX`(UTF-8)にし、`--` は `-%2D` にして、コメントを途中で閉じられぬようにする。同じ値は同じ字になるので、印は字の一致で照らす。
- 印の値(アドバイザリ id・版)に改行や `-->` があっても、印は 1 行のまま。
- 置き換えた Issue(§7.3)には `superseded=<event_key>` の印だけを残し、上の印は外す。
- `content` の印の無い Issue(この印を足す前に作った Issue・人が作った Issue)も、読んで壊れぬ。その Issue のアドバイザリは「内容が変わったかもしれぬ」側に数える(§4.1)。
- ハッシュは 64 字の小文字の 16 進。それ以外の字(壊れた印・人が手で書いた印)は旧い内容のハッシュとは読まず、「分からぬ」に数える。
- 本文の先頭の印は、アドバイザリ 1 つにつき 2 行(`advisory`・`content`)で、1 行がおよそ 60〜130 バイト。1 つの Issue に入るアドバイザリは、先頭だけで本文の上限(§7.1)に収まる数(300 件前後)まで。それを超える**リリース**は分けられず `failed`(`the text is too long for GitHub and cannot be split`)になる。実際のリリースの CVE は数件〜十数件なので、この上限に届くことは無い。

## 4. 二重作成の防止

`new_release` / `new_cve`:

1. 一覧(閉じた Issue も含む)の中から、先頭の印の `event_key` が同じ Issue を探す。複数あれば番号の小さい方。`new_cve` は、`event_key` の印が無くても、そのアドバイザリの `advisory` の印を持つ Issue があれば同じに扱う(手動実行の `release` で作った Issue に、その CVE の印が入っているため)。ただし**更新だけの Issue**(ラベル `advisory-update`)は数えぬ(それは変更の note で、手順書ではないため)。`new_release` は自分の `event_key` の印だけで照らす(別の版の Issue が同じアドバイザリの印を持っていても、この版の Issue ではない)。
2. 見つかれば**作らず成功**にする(`action: already_exists`)。Issue が閉じていても作らず、開け直さぬ。
3. 無ければ作る(`action: created`)。

これで、Issue を作った後・記録を進める前にジョブが落ちても、次回に Issue が二重にならぬ。

### 4.1 作った後・記録の前に、アドバイザリの中身が変わったとき

Issue を作った後に落ち、次の実行までにアドバイザリの中身も変わると、次の実行は同じイベントとして Issue を見つけて成功にし、記録は**今の中身**で進む。何もしなければ、その変化は更新として二度と出ない(記録に旧い内容が残らぬため)。これを `content` の印で防ぐ(`already_exists` で見つかった `new_release`・`new_cve` だけが対象)。

1. イベントのアドバイザリごとに、今の `content_hash` が、見つかった Issue の `content` の印、または `update` の印(更新だけの Issue の先頭)のどれかと一致するかを見る。**すべて一致すれば何もせず**、コメントも読まぬ(通常の道では GitHub の呼び出しは増えぬ)。
2. 一致せぬアドバイザリ(`content` の印が無い Issue のアドバイザリも)があれば、その Issue のコメントを 1 回読み、先頭の `update` の印に今のハッシュを持つコメントがあるものは除く。
3. 残ったアドバイザリごとに、**更新のコメント**を 1 つ書く(`update.build_update` の note。言語は実行の言語)。先頭に `update` の印(今のハッシュ)を付けるので、同じ更新は二重にならず、後から本物の `advisory_update` が同じ中身で出ても `comment_exists` で見つかる。閉じた Issue でも開け直さぬ。
4. note は事実だけで作る(Claude は呼ばぬ)。記録に旧い内容が無く、どの欄が変わったかは分からぬので、変わった欄は「内容のハッシュ」の 1 行で、旧い値(`content` の印にあるハッシュ。無ければ `none`)→ 今のハッシュを示す。重要かどうかは書かぬ。
5. 結果は `action: already_exists` のまま(記録を進める側の「すでにあった」の判定がこの値に依るため、値は変えぬ)。書いたコメントの URL が `comment_urls` と `caught_up_urls` の両方に入り、`caught_up_urls` が空でないことが通知の元になる(通知の種類は `update_commented`。§9 の表)。コメントが書けなかったとき・コメントの一覧が読めなかったときは、そのイベントを `failed`(Issue の番号つき)にする。記録は進まず、次回、書けた分は印で除かれ、残りだけが書かれる。

「`content` の印が無い Issue」は、取りこぼさぬ側に倒して「変わったかもしれぬ」に数える。その結果、人が作った Issue(`docs/first-run.md` の、人が Issue を作って印を入れる手順)や、この印を足す前に作った Issue が同じイベントでもう一度見つかったときに、**1 度だけ**、現在のハッシュを示す短いコメントが付く(同じハッシュでは 2 度目は付かぬ)。余計に 1 件付くことと、変化を取りこぼすことの両方を見て、前者を選んだ。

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

- そのまま残す物: フェンスのコードブロックの中(原文の引用はここにあり、**空白を改行に置き換えるだけで、ほかの字は 1 字も変えぬ**。改行にするのは文の終わりの後の空白と、幅 80 字を超える行の空白。`docs/runbook-markdown.md`)・すでにあるコードスパンの中・URL(`<https://…>` と `https://…`。URL の中の `#` や `@` はリンクの一部)。
- 数字だけの 7 字以上の並び(`1234567`)と、英字だけの語(`defaced`)は hash として扱わぬ(数や語であることが圧倒的に多く、GitHub はコミットが実在するときだけリンクにするため)。
- 字に元からある `\_` のようなバックスラッシュの逃がしは、囲みの中では外す(囲みの中は書いたとおりに見えるため)。
- **逃がしたバッククォート**: 手順書の Claude の字は、`runbook/mdtext.inline` が Markdown として効かぬよう、字の中のバッククォートを `\`` に逃がしている。GitHub の Markdown の仕様(GFM spec 6.1「Backslash escapes」の例 310: `` \`not code` `` は code にならぬ)では、バックスラッシュが 1 つ(奇数個)前にあるバッククォートは**ただの字**で、コードスパンを始めぬ。したがって `` Ask \`@kept\` about it `` の `@kept` はコードの**外**にあり、メンションとして働く。`neutralize` は、奇数個のバックスラッシュの直後のバッククォートをコードスパンの始まりと数えず、中の名前を囲む(`` Ask \``@kept`\` about it ``)。偶数個(`\\``)ならバッククォートは本物である。コードスパンの**中**ではバックスラッシュはただの字(同 6.3 の例 348: `` `foo\`bar` `` は `foo\` の span と、その後の `` bar` ``)なので、閉じの並びを隠さぬ。出典: <https://github.github.com/gfm/>(2026-11-27 に取得して読んだ)。
- **名の直前のバックスラッシュ**: 包みの開きのバッククォートの前にバックスラッシュが奇数個あると、それが開きのバッククォートを逃がし、名がコードの外に残る(`` \@kept `` を単純に包むと `` \`@kept` `` になる)。奇数個のとき、`@`・`#`・`&` を逃がしているだけのバックスラッシュ(`\@kept`・`\#12`)は落とす(ページには逃がされた字そのものが出ていたので、見た目は変わらぬ)。それ以外の字の前(`\GH-12`)では、ただのバックスラッシュなので、もう 1 つ足して偶数にし、表示を保つ。偶数個なら、バックスラッシュ自身が逃がされているので、そのまま。
- **`@`・`#` になる文字参照**(`&#64;`・`&#x40;`・`&commat;`・`&#35;`・`&#x23;`・`&num;`。10 進は 0 が前に続いてもよい): **GitHub のメンション・自動リンクが、ページに出る字に掛かるのか、Markdown の字に掛かるのかは、公式の頁に書かれておらぬ(実機が要る。§11 の 6)。取りこぼさぬ安全な側に倒し、`@` や `#` と同じに扱って**名・番号を囲む。囲みの中は文字参照が解かれぬので、囲みの中には**ページに出ていた字そのもの**(`@kept`)を書く(`&#64;kept` → `` `@kept` ``)。`@`・`#` にならぬ文字参照(`&#123;`・`&amp;`・`&lt;` など)と、`&#35;` だけで数字の続かぬものは、そのまま。
- **相手の無いバッククォート**(同じ長さの閉じが無い並び)は、`\`` に逃がす。そのままだと、隣の名前を囲む span のバッククォートと組んでしまい(`` a ` b @x `` は `` a ` b `@x` `` となり、2 つ目と 1 つ目が組んで `@x` が外に出る)、メンションが働く。逃がした字は同じ字として表示される。
- バッククォートで終わる塊と、バッククォートで始まる塊が隣り合うとき(`` ``code``@user `` の `` `@user` `` の囲みが、前の閉じの 2 つと続いて 3 つの並びになる)は、間に空白を 1 つ入れる(`` ``code`` `@user` ``)。続けると組が狂い、名前がコードの外に出る。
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
4. 分けた各片に `part=<値>:<番号>/<部分の数>` の印を付ける(本文は先頭の印の最後の行、続きのコメントはその先頭の行)。本文の**末尾**には一文を置く: ja `続きはコメントにあります。` / en `The rest continues in the comments below.`。更新のコメントが分かれるときも同じ形。
5. 見出しで切っても 1 つの塊が上限に収まらぬ(長い引用 1 つ、見出しの無い長い段落など)ときは、**途中で切って捨てず、失敗にする**。理由は `the text is too long for GitHub and cannot be split: …`。Issue は何も作らぬ。

### 7.3 途中で止まった場合

分けた本文は「Issue を作る → 続きのコメントを順に書く」の順に書くので、続きのコメントの途中で落ちると、続きが欠けた Issue が残る。

- そのイベントはその回に `failed`(`reason` は `the issue was made but a continuation comment failed: …`)。結果に Issue の番号と、書けたコメントの URL を残す。記録は進まぬので、次回また出る。
- 次回、印で見つけた Issue(失敗した回の Issue も、手動実行で作った Issue も)が分けた本文のとき、各片の `part` の印を本文とコメントから集め、**欠けた片が無いか**を確かめる。**欠けた片があれば**、次の順で決める:
  1. 手順書がある(この回の手順書が成功した)かつ、**すでに載っている片が、この回の手順書の同じ番号の片と同じ字**で、片の数も同じなら: **欠けた片だけを足して**成功にする(`action` は `already_exists` のまま。本文は触らず、すでにあるコメントを二重にしない)。最後の片は、末尾に手順書を作った時刻があるため比べぬ。
  2. 手順書はあるが字が違う(スキルの答えが前の回とずれた)とき、かつその Issue がこのイベントのために作られた物(`event_key` の印が同じ)なら: 違う回の字を混ぜぬよう、**その Issue の印をすべて外し**(`superseded=<event_key>` の印だけを残す)、「続きのコメントが揃っていなかったため新しい Issue に置き換えた」と書いて閉じ、**新しい Issue を作り直す**(`created`)。そのあと、**閉じた古い Issue に、新しい Issue の URL をコメントで書く**(ja `この Issue は新しい Issue に置き換えました。読むのは新しい Issue です: <URL>` / en `This issue was replaced by a new one. Read the new issue: <URL>`)。古い Issue に行き当たった人が新しい方へ辿れる。URL は GitHub が新しい Issue に返した `html_url` で、他の本文と同じ処理(§6)を通す(URL の中の `#`・`@` はそのまま、本文は URL のほかに固定の文だけ)。新しい Issue には何も足さぬ。
     - このコメントが書けなかったとき(`create_comment` の失敗)は、**そのイベントを `failed`** にする(黙って成功にせぬ)。`reason` に新しい Issue の URL と、古い Issue の番号を入れる(`the new issue <URL> was made, but its address could not be left on the replaced #<番号>: …`)。新しい Issue はもうあるので、結果にその番号と URL を残す。次回は新しい Issue が `already_exists` で見つかり、イベントは済みになる(古い Issue への再試行はせぬ。URL は `reason` にあるので、人が書ける)。この失敗では、新しい Issue の通知は送られぬ(`failed` の項目には通知を作らぬ規則のため。続きのコメントが書けなかったときと同じ)。
  3. 手順書が無い(手順書が失敗した・結果に項目が無い)、または別のイベントの Issue(`new_cve` の `advisory` の印で見つけた物)、または更新のコメントのとき: 足せぬので **`failed`**(`stage: issue`。`reason` に Issue の番号と欠けた片を書く)。分けた本文を欠けたまま成功にはしない。
- 更新のコメントが分かれて続きが欠けた場合も 1 と 3 の規則(置き換えは Issue だけ)。更新の note は短く、実際に上限へ届くことはまず無い。

## 8. 失敗

1 つのイベントの失敗で、他のイベントを止めぬ。失敗は `status: failed`・`stage: issue`・1 行の `reason`。

| 場面 | `reason` の例 |
| --- | --- |
| GitHub が断った・口が失敗した(`GitHubError`) | `GitHubError` の 1 行(トークンの値を含まぬ約束) |
| 手順書のファイルが読めぬ(前に作った Issue も無い) | `could not read the runbook file: FileNotFoundError` |
| 分けた本文の片が欠けていて足せぬ | `#12 was posted in parts and part 3 of 4 are missing; the runbook cannot be added to it` |
| 上限に収まらぬ | `the text is too long for GitHub and cannot be split: …` |
| 続きのコメントが書けぬ | `the issue was made but a continuation comment failed: …` |
| ラベルが付かなかった | `#12 was made but GitHub did not put these labels on it: needs-review (the token may lack push access)` |
| 想定外の例外 | `unexpected error: <例外の型名>`(例外の文は載せぬ) |

- `reason` は空白を詰めて 1 行にし、300 字で切る。
- 手順書が失敗した(または結果に項目が無い)イベントで、前に作った Issue が無いものは `not_attempted`(GitHub は一覧を読むだけ。`stage`・`reason` は `null`)。前に作った Issue があれば `success`・`already_exists`(など。§1)。
- 失敗したイベントは記録を進めぬので、次回もう一度出る。Issue を作った後に失敗した場合も、次回は §4・§7.3 のとおり二重にならぬ。
- **書き込みの間隔**: `github/client.py` は、書き込みの要求(Issue の作成・編集・コメント・ラベルの作成)の間を、前の要求が終わってから 1 秒以上あける(公式の best practices の頁: "If you are making a large number of `POST`, `PATCH`, `PUT`, or `DELETE` requests, wait at least one second between each request."。二次の回数制限の予防。`docs/ci.md` 3 節)。読む要求は待たせぬ。403・429 は再試行せず、その回の失敗にする(次回、印で続きから進む)。手元の 127.0.0.1(試験の偽の受け口)は GitHub ではないので待たぬ。試験は待つ関数を差し替えて、待ちが入ることを確かめる。

## 9. 結果(`publish.json`)

`PublishResult`(`issues/model.py`)。報告のイベントと同じ順で 1 件ずつ。

```json
{"schema_version": 1,
 "results": [
   {"event_key": "nginx:release:1.30.3", "kind": "new_release", "product": "nginx",
    "status": "success", "action": "created",
    "issue_number": 12, "issue_url": "https://github.com/…/issues/12",
    "comment_urls": [], "caught_up_urls": [], "stage": null, "reason": null}],
 "notifications": []}
```

- `status`: `success`・`failed`・`not_attempted`。`success` は `action`・`issue_number`・`issue_url` がそろい、`stage`・`reason` は `null`。`failed` は `stage`(`issue`)と 1 行の `reason` があり、`action` は無い(Issue があれば `issue_number` を残す)。`not_attempted` は他がすべて空。
- `action`: `created`・`already_exists`・`commented`・`comment_exists`・`update_issue_created`・`update_issue_exists`。
- `comment_urls`: **この実行で**書いたコメント(続きのコメントを含む。§4.1 で書いた更新のコメントも)。`comment_exists` では見つかった既存のコメントの URL。
- `caught_up_urls`: `comment_urls` のうち、§4.1 で、すでにある Issue をアドバイザリの変化に追いつかせるために書いたコメント。`success` で `action` が `already_exists` のときだけ空でなく、必ず `comment_urls` の中にある(検証で断る)。ほかはすべて空。
- `notifications` は、通知を送る側が埋める(各 `{"target", "kind", "event_key", "status", "reason"}`)。この部品は空で返す。

通知を送る側が見るべき対応(通知は「今回、作った・書いた」ときだけ。すでにあった物は送らぬ):

| `action` | 通知の種類 |
| --- | --- |
| `created`・`update_issue_created` | `issue_created` |
| `commented` | `update_commented` |
| `already_exists` で `caught_up_urls` が空でない | `update_commented`(§4.1 で更新のコメントを書いた回。イベントごとに 1 通で、書いたアドバイザリが複数でも 1 通) |
| 上のほかの `already_exists`・`comment_exists`・`update_issue_exists` | 送らぬ(前の実行で作った物。前の実行が通知の前に落ちていた場合、その通知は出ない)。足りなかった片を足しただけの回(`already_exists` で `comment_urls` が空でなく `caught_up_urls` が空)も送らぬ |

アドバイザリの中身が変わっておらぬ回(§4.1 の 1)は、コメントを書かぬので通知も出ぬ。コメントが書けなかった回は `failed` で、通知は出ぬ(次回、書けた回に 1 通出る)。同じ変化は印で除かれるので、次の回に二重には出ぬ。

## 10. 決めたこと(字の足りなかった所。どれも「正確さを落とさぬ」側に倒した)

- **決め 1: 上限は 60,000 バイト**。公式の頁に字数の上限が無いので、安全な小さい側を、バイトで数えて置いた(§7.1)。実機で確かめた値が分かれば `LIMIT_BYTES` を変える。
- **決め 2: メンションなどはインラインコードで囲む**。公式の頁はコードの中の働きを書いていないので、囲みの中が働かぬことは「実機が要る」とした(§6.2)。囲みの外に何も残さぬことだけを試験で保証する。
- **決め 3: hash は「英字と数字の両方を含む 7〜40 字の 16 進」だけ**。数字だけ・英字だけは hash とみなさず囲まぬ(§6)。数字だけの hash がリンクになる場合があっても、それはリンクが付くだけで、公式の頁にはコミットの参照が通知を起こすとは書かれていない。
- **決め 4: 続きが欠けた Issue は、字が同じなら欠けた片だけ足し、字が違えば置き換えて作り直し、足せぬなら失敗にする**。足りぬ部分を、違う回の手順書の字で継ぎ足すと 1 つの文書に食い違う字が混ざるため(§7.3)。「足せねば失敗」という指示のうち、**足せぬ理由が字の食い違いだけのとき**は、失敗のまま止めず(毎回失敗して赤が続くので)置き換えて作り直す。手順書が無い・別のイベントの Issue・更新のコメントは失敗のまま。
- **決め 5: `needs_review` は手順書が「要確認」の印を 1 か所でも出すとき真**。冒頭の「要確認の事項」を決める `header.review_lines` に、表・各 CVE の節・渡せなかったアドバイザリの印を足した(`docs/runbook-wiring.md` §4)。取りこぼさぬ側(要確認に倒す側)。ラベルは付きすぎても害が小さく、付かぬと見落とす。
- **決め 6: 更新のコメントの続きが欠けて足せぬときは、置き換えず失敗**。コメントは本文のように印を外して閉じられぬため。更新の note は短く、実際に上限へ届くことはまずない(§7.3)。
- **決め 7: `advisory` の印のある Issue が複数あるときは番号の小さい方**に更新を書く。最初に作られた Issue が元の議論の場所のため。
- **決め 8: 手順書のファイルを読めぬ・上限に収まらぬ・想定外の例外は、そのイベントの失敗**として扱い、他のイベントを止めぬ(§8)。
- **決め 9: 題は 200 字で切る**(GitHub の上限 256 字より小さい側)。
- **決め 10: 更新だけの Issue にも `event_key` の印を付ける**。重複の確認の「同じ `event_key`」の規則が、すべての Issue で同じに効くため。
- **決め 11: `needs_review`・`unverified_commands` は手順書の結果で必須(既定値なし)**。欄の無い結果は読めずに断る。欄の無い物を「要確認なし」と読むと、見落とす向きに倒れるため。
- **決め 12: 手順書の無いイベントも照らす**。手順書が失敗・結果に項目が無いイベントでも、前に作った Issue があれば成功にする(§1)。Issue のあるイベントを、次の回の手順書の失敗で取りこぼしにも二重にもしないため。
- **決め 13: 欠けた片を足すとき、最後の片は比べぬ**。最後の片は手順書を作った時刻で必ず違うため。最後の片が欠けていれば今の物で足し、すでにあっても比べぬ。
- **決め 14: 作った Issue にラベルが付かなかったときは失敗**。ラベルが無い Issue を成功とすると、人が `needs-review` で絞っても見つからず、気づかれぬ。足りぬラベルの名を `reason` に入れる。足りぬ中に `advisory-runbook` があれば、それは次回の一覧(このラベルで絞る)に出ず、同じイベントで Issue がもう一度作られうる。`reason` の末尾にその旨を書く(`; without advisory-runbook the next run cannot find it and may make it again`)。この失敗は GitHub の権限の設定の誤りの印なので、権限を直してから、できた Issue のラベルを人が足す(または閉じる)。
- **決め 15: 作った後・記録の前に中身が変わったときは、更新のコメントで残す**(§4.1)。記録は今の中身で進むので、残さねば変化は二度と出ぬ。旧い内容は残っておらぬので、note は 2 つのハッシュだけを示す。`content` の印が無い Issue は「変わったかもしれぬ」側(余計な 1 件のコメントのほうが、取りこぼしより害が小さい)。
- **決め 16: §4.1 で更新のコメントを書いた回は、通知の種類 `update_commented` で知らせる**。Issue を作った後に変わった中身を Slack・Webhook の利用者に知らせぬと、GitHub の購読者だけが知る取りこぼしになる。`action` の値は変えず(`commit.ALREADY_THERE` と、記録を進める側の判定を保つため)、`PublishItem.caught_up_urls` を足して通知の元にした。新しい通知の種類は足さず、汎用 Webhook の形(`schema_version` 1)・Slack の見出しも変えぬ。通知の CVE の一覧はイベントのアドバイザリ全体で、コメントを書いた分だけには絞らぬ(コメントの中身は Issue にあり、通知は Issue を指す)。
- **決め 17: 置き換えた Issue への URL のコメントが書けなかったときは失敗**(§7.3)。URL が無い閉じた Issue を黙って成功にすると、人が辿れぬ Issue が残ったことに誰も気づかぬ。失敗でも新しい Issue は残り、次回に済みになる。
- **決め 18: 古い Issue への URL のコメントは再試行せぬ**。再試行には、置き換えた Issue を一覧から探し、コメントを読む処理がいる。起きるのは「作り直し」と「コメントの失敗」が重なるときだけで、失敗の `reason` に URL を残して人に渡す。

## 11. 実機が要る事

1. 本文・コメントの上限の字数(字かバイトか・値)。
2. コードスパン・コードブロックの中で、メンション・`#番号`・`GH-番号`・hash が働かぬこと。
3. `\@name` でメンションが止まるか(この部品は頼らぬ)。
4. 上限を超える長さの Issue がコメントに分かれて 1 つに読めること(各片の `part` の印)。
5. `issues: write` と `contents: write` の `GITHUB_TOKEN` で作った Issue に、ラベルが実際に付くこと(応答の `labels` の確認が通ること)。付かなければ、手順書の Issue は `failed` になる(§2)。
6. `&#64;名前`・`&commat;名前`・`&#35;12`・`&num;12` などの文字参照が、コードの外では通知やリンクを起こすか(起こさぬなら、この部品の囲みは要らぬが、害は無い)。§6 のとおり、今は実機が要る前提で、安全な側に囲む。
