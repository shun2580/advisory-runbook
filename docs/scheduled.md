# 実行の口の配線(`run-scheduled` と `run-manual`)

定期実行の 1 回を 1 つの口でまとめて呼ぶ `run-scheduled` と、名指しした 1 つのリリースを処理する `run-manual`。実装は `src/advisory_runbook/{scheduled,generate,notices,cli}.py`。各段(`check`・`runbook`・`commit-state`)は今までどおり単独でも呼べる。

## 1. 口

```bash
python -m advisory_runbook run-scheduled --state-dir <路> --out-dir <路> \
    [--lang ja|en] [--plugin-dir 路] [--record-dir 路] [--timeout 秒] [--pass-env 名]...
python -m advisory_runbook run-manual --product nginx|apache|php|node --version <版> --out-dir <路> \
    [--lang ja|en] [--plugin-dir 路] [--record-dir 路] [--timeout 秒] [--pass-env 名]...
```

| 引数 | 意味 |
| --- | --- |
| `--state-dir` | `state.json` と `failures.json` を読み書きする置き場(記録のブランチのチェックアウト)。**`run-manual` はこの引数を取らない**(記録に触れぬため) |
| `--out-dir` | 作業用の置き場。手順書(`<製品>-<版>.md` など)と、一続きの各段の JSON(§3)が入る。記録のブランチに置かぬ |
| `--lang` | 既定 `ja`。手順書・Issue・Slack の文の言語 |
| `--plugin-dir`・`--record-dir`・`--timeout` | `runbook` と同じ(`docs/runbook-wiring.md` §1) |
| `--pass-env 名` | 子の Claude に渡す環境変数の**名前**(繰り返せる。値は渡さず・どこにも書かぬ)。Bedrock・Vertex・Foundry を選ぶ `CLAUDE_CODE_USE_*` と、その地域などに使う。認証の数え方が変わる(§5) |

環境変数(値は読まず、ログにも出さぬ。ここでは有無だけを見る物と、部品が読む物):

| 名 | 誰が読む |
| --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN` | 有無だけを本体が見る(空白だけの値は「無い」)。次の `CLAUDE_CODE_USE_*` と合わせて**認証の道がちょうど 1 つ**ある時だけ Claude を呼ぶ(§5)。`ANTHROPIC_AUTH_TOKEN` は workflow では設定せぬが、`runbook/claude.py` が子に渡す名なので数える。値は `runbook/claude.py` が子に渡す(`docs/claude-invocation.md`) |
| `CLAUDE_CODE_USE_BEDROCK`・`CLAUDE_CODE_USE_VERTEX`・`CLAUDE_CODE_USE_FOUNDRY` | **`--pass-env` で渡され、かつ値が空でない物だけ**を、3 つ合わせて認証の**1 つの道**(クラウド経由)として数える(§5)。`--pass-env` で渡さぬ物は子に届かぬので数えぬ。値は読まず、名前だけをメッセージに出す |
| `GITHUB_TOKEN`・`GITHUB_REPOSITORY`・`GITHUB_API_URL` | GitHub の口(`github/client.py`)。足りなければ「GitHub が設定されていない」として終了コード 9 |
| `GITHUB_TOKEN`(取得の側) | 空でなければ、PHP の GHSA と Apache のファイル一覧の取得(`api.github.com` への呼び出し)にだけ付く(`run.registry_for`・`docs/sources.md`)。`run-scheduled`・`run-manual`・`check`・`release` すべて同じ。401・403 は認証なしに切り替えず、その製品の取得の失敗(失敗用 Issue の `fetch` の項目)。値は出さぬ |
| `SLACK_WEBHOOK_URL`・`GENERIC_WEBHOOK_URL`・`GENERIC_WEBHOOK_SECRET` | 通知の部品(`notify/`・`docs/notify.md`)。無い送り先へは送らず、失敗にもならぬ |

## 2. 一続きの流れ(どの関数がどの記録・ファイルを作るか)

```
run-scheduled --state-dir record/ --out-dir out/
   cli.main → cli._run_chain → scheduled.run_scheduled
      load_rules(plugin/…)                         … 読めねば終了コード 9(何も作らぬ)
      GitHub の口・通知の部品を用意                 … GitHub が未設定なら終了コード 9
      failures.load_failures(record/failures.json) … 無ければ空。壊れていれば 9(直さぬ)

  ① 検知(記録は書かぬ)
      run.run_check(write_state=False, pending_state_path=out/pending.json)
         out/pending.json = 更新後の記録の全体   out/report.json = 検知の報告
         (道具の初回だけ record/state.json を check が直接書く。イベントは 0 件)
      記録が読めねば 9

  ② 照らし → 手順書 → Issue            generate.generate_and_publish
      issues.IssueIndex(api)              … ラベル advisory-runbook の Issue の一覧を 1 回だけ読む
      issues.publish_events(report, 空の result)
                                          … **Claude を呼ぶ前に**、全イベントを印で照らす。印の Issue
                                            (コメント)があれば success / already_exists・無ければ
                                            not_attempted。何も作らぬ
      手順書を作るイベント = 照らしで見つからず、止める理由が無い物
         止める理由(blocked): ・同じ event_key で生成が 3 回続けて失敗(要人手)
                              ・認証の道が 0 個か 2 個以上(new_release / new_cve だけ。
                                更新は Claude を使わぬので通す)
      runbook.run_runbook(それらのイベントだけの報告)   → out/*.md   out/result.json
      issues.publish_events(それらのイベント, result)   … Issue を作る / コメントを書く
      out/publish.json = 照らしの結果と Issue の結果をイベントの並びで 1 つにした物

  ③ Issue を作った・コメントを書いた分の通知
      notices.issue_notices → notices.send_notice(各送り先)   … 失敗しても続ける

  ④ 失敗の記録と失敗用 Issue
      scheduled.observe(…)                 … この回の失敗(§4)と、生成が済んだイベントを集める
      failures.update_failures(prev, 観測, now) → 新しい記録 + 24 時間の再通知の対象
      failures.sync_failure_issue(api, 記録, now, lang)  … 開いている 1 つを書き換える/作る/閉じる
      作った回だけ  failure_issue の通知   再通知の対象に  failure_renotify の通知
      scheduled.add_late_failures(…)       … この 2 つの通知の失敗と、失敗用 Issue を書けなかった
                                              失敗を、同じ記録に足す(§5)
      scheduled.clear_delivered_notify_items(…)
                                           … 失敗用 Issue を書け、その送り先への後の通知がすべて届いたなら、
                                              その送り先の notify の項目を記録から外す(§5。docs/notify.md 8 節)

  ⑤ 記録
      failures.save_failures(record/failures.json)          ★ 変わった時だけ書く
      out/result.json・out/publish.json を書き、
      commit.commit_state_files(record/state.json, out/pending.json,
                                out/report.json, out/result.json, out/publish.json)
                                                            ★ 成功したイベントの記録だけ進める
      標準エラーに 1 行の要約(§7)
```

どの段も、ほかの段のファイルを書き換えぬ。`record/state.json` を書くのは `commit-state`(⑤)と、道具の初回の `check`(①)だけ。`record/failures.json` を書くのは ⑤ の 1 か所だけ。

```
run-manual --product php --version 8.4.28 --out-dir out/
   cli.main → cli._run_chain → scheduled.run_manual
      run.run_release(…)                    … 記録に関わらず、そのリリースを new_release として出す
      generate.generate_and_publish(…)      … ②と同じ(照らし → 手順書 → Issue)
      notices.issue_notices → send_notice   … ③と同じ
      out/report.json・result.json・publish.json
   record/ は読まず書かぬ(--state-dir を取らぬ)
```

呼ばれる所: `.github/workflows/scheduled.yml` が `run-scheduled`、`manual.yml` が `run-manual` を呼ぶ(記録のブランチのチェックアウトの commit と push は workflow の側)。

## 3. 各段のファイル(`--out-dir` の中)

| ファイル | 作る所 | 中身 |
| --- | --- | --- |
| `report.json` | ① `check` / `release` | イベントと製品ごとの成否(`events.Report`) |
| `pending.json` | ① `run_check` | 更新後の記録の全体(`run-scheduled` だけ) |
| `<製品>-<版>.md` など | ② `run_runbook` | 手順書(Claude を呼んだ・更新の分だけ。照らしで済んだ物は作らぬ) |
| `result.json` | ② `run_runbook` | 手順書を作ったイベントの結果(`runbook.pipeline.RunbookResult`)。照らしで済んだ・止めたイベントの行は無い |
| `publish.json` | ② と ③ | イベントごとの Issue の結果(`issues.model.PublishResult`)と、通知の送信結果(`notifications`)。通知は失敗用 Issue・再通知の分も含む |

`commit-state` が読む 5 つは上の 4 つと `--state`。`result.json` に行が無いイベントは、`publish.json` が `already_exists` 等なら成功として進み、そうでなければ旧いまま(`docs/state.md` §7.3)。

## 4. 失敗として記録する物(`failures.json` の項目)

`docs/state.md` §8 の規則(消し方・数え方・再通知)に、次の対応で渡す。

| 材料 | 項目 | 備考 |
| --- | --- | --- |
| `report.products` の失敗 | `fetch`(段は取得元の段) | その製品を `fetch_failed` に入れる(その製品の fetch 以外の項目は持ち越し) |
| `result.json` の失敗 | `runbook`(段は手順書の段) | **数に入れる(`attempted`)のは `claude_called` が真の時だけ** |
| 手順書を作らず止めたイベント | `runbook`(数に入れぬ) | 要人手のイベントは前回の段・理由をそのまま載せる。認証で止めたイベントは段 `claude`・理由は `auth` と同じ |
| `publish.json` の失敗(`stage: issue`) | `issue` | 手順書の失敗・止めただけのイベント(`not_attempted`)は載せぬ(`runbook` の項目が既にある) |
| 通知の失敗 | `notify`(段は送り先) | Issue・更新の通知と、失敗用 Issue・再通知の通知の両方 |
| 認証の道が 0 個か 2 個以上(シークレット 3 つと、`--pass-env` で渡した `CLAUDE_CODE_USE_*`=1 つ) | `auth`(段 `claude`) | イベントの有無に関わらず毎回載せる。理由は「無い」か「2 つ以上ある」で、名前だけを書き値は書かぬ |

手順書と検証が通ったイベントと、照らしで印の Issue が見つかったイベントは、生成の失敗の数を消す(`generation_succeeded`)。

## 5. 決めたこと(字の足りなかった所。どれも「取りこぼさぬ・失敗として知らせる」側に倒した)

- **照らしは Claude を呼ぶ前に必ず行う。** 印の Issue が見つかったイベント(手動実行が作った・Issue を作った後に落ちた次の回・人が印を入れて作った)は、Claude を呼ばず、通知も送らず、成功として記録を進め、生成の失敗の数を消す。分けた本文で続きのコメントが欠けた Issue は `publish_events` が「足せぬ」と失敗にするので、照らしでは済まず、手順書を作って欠けを足す。
- **要人手のイベントは Claude を呼ばぬ**が、照らしは通る(手動実行の Issue が見つかれば解ける)。項目は毎回載り続け(`attempted=False`)、数は増えぬ。`new_cve` の要人手は、人が Issue を作り印を入れれば次の定期実行が解く(`docs/state.md` §8.4)。
- **認証の道が 2 つ以上ある回**: 数える道は 2 種類。(1) `CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN` の、値が空白だけでない物(1 つにつき 1 道)。(2) **クラウド経由**: `CLAUDE_CODE_USE_BEDROCK`・`CLAUDE_CODE_USE_VERTEX`・`CLAUDE_CODE_USE_FOUNDRY` のうち、`--pass-env` で渡され、かつ環境で値が空でない物。**何個あっても合わせて 1 道**。合計が 2 以上だと、公式の優先順位(クラウド経由が最上位、次に認証トークン、API キー、…、OAuth トークン。`docs/ci.md` 3 節)の上の物が勝ち、気づかぬまま別の経路の課金になる(例: サブスクリプションのつもりが Bedrock の課金)。そこで 0 個の回と同じく、Claude を呼ばず、取得と検知は走り、`auth` の項目に設定のある名前だけを載せる(理由は「2 つ以上ある。1 つだけ設定せよ」)。生成の失敗の数は増やさず、`advisory_update` は通す。`run-manual` も同じ(照らしで見つかる Issue は見つかる)。**ただし終了コードは、どちらの口も常に 8**(Issue が既にあって他に失敗が無くても、設定の誤りを緑で隠さぬため。`run-scheduled` は `auth` の項目が毎回載るので 8、`run-manual` は設定の誤りそのものを失敗に数える。記録が保存できなかった回の 10 と、起動前の 9 だけが優先する)。
- **クラウド経由の数え方の決め**(正確さを落とさぬ側):
  - `--pass-env` で渡さぬ `CLAUDE_CODE_USE_*` は数えぬ。`claude.py` は渡された名しか子に渡さぬため、子には届かず、認証に使われぬ。
  - 値が空のものは数えぬ(公式の字: 「Claude Code treats the empty value as unset for provider selection」)。空でなければ、`0`・`false` でも数える。この 3 つの変数に有効な値の書き方は公式の頁に無く(`code.claude.com` の認証・環境変数の頁を 2026-11-30 に読んだ)、数えすぎて失敗にする側に倒した(気づかぬ課金の移動を許さぬため)。
  - 空白だけの値は、シークレットと違って「ある」と数える(子へは値が空でなければ渡るため)。
  - 数えるのは道の数だけで、Bedrock などの設定(AWS の資格情報・地域)が足りているかは見ぬ。足りなければ子の Claude の側で失敗し、手順書の失敗として載る。
- **認証の道が 0 個の回**: 取得と検知は走り、`advisory_update`(Claude を使わぬ)は Issue・コメントまで進む。`new_release` / `new_cve` は Claude を呼ばず(`attempted=False`・生成の失敗の数は増えぬ)、`auth` の項目を載せる。Claude を呼ぶかどうかは、手順書を作る前には `prepare_input` の結果(渡せる CVE があるか)を見ぬと分からぬので、`new_release` / `new_cve` は一律に止める。
- **Issue の一覧が読めぬ回**(`list_issues` が `GitHubError`): 何も作らぬ(確かめずに作ると二重になりうる)。全イベントを `issue` の失敗として載せ、記録は旧いまま。
- **通知**: Issue を作った(`created`・`update_issue_created`)ときは `issue_created`、更新のコメントを書いた(`commented`)ときは `update_commented`。`already_exists` でも、見つかった Issue に追いついて更新のコメントを書いた回(`caught_up_urls` がある)は `update_commented` を送る。それ以外の `already_exists` など(コメントが無い・欠けた片だけを足した・すでにあるコメントが見つかった)では送らぬ。更新だけの Issue(`update_issue_created`)も「Issue を作った」ので `issue_created` で送る。通知の失敗は成否に入れず(記録は進む)、`publish.json` の `notifications` と `notify` の項目に載せる。再試行はしない。
- **失敗用 Issue の通知(`failure_issue`・`failure_renotify`)は、失敗用 Issue を書いた後に送る**ので、その失敗は `update_failures` の後に分かる。そこで `add_late_failures` が、同じ回の `failures.json` に `notify` の項目として足す(続けた回数は前回の記録を引き継ぐ。この回にもう載っている項目は足さぬ)。失敗用 Issue の本文には次の回に出る(本文の書き換えは次回でよい)。
- **失敗用 Issue を書けなかった回**(`sync_failure_issue` が失敗): `issue` の項目(段 `failure_issue`)を同じ回の記録に足す。指す URL が無いので、再通知は送らず、その項目の `renotified` を偽に戻して次の回に試す。
- **`notify` の項目が消える時**(決めと理由は `docs/notify.md` 8 節): 次のどちらかで、その送り先の項目が記録から外れる。(1) 次の回以降に、その送り先へ何かが実際に送れた(`docs/state.md` §8.3)。(2) **同じ回の中で**、失敗用 Issue を書けて(`sync_error` が無く URL がある)、その後に送った失敗用 Issue の通知・24 時間の再通知のうち、その送り先へ送った物が**すべて**届いた。(2) では、この回の項目も前の回から持ち越した項目も、その送り先の `notify` の項目はすべて外れる。ほかの送り先の項目・ほかの種類の項目は外れぬ(Slack が届いても、汎用の項目は外れぬ)。同じ送り先への後の通知に 1 つでも落ちた物があれば外れぬ。失敗用 Issue を書けなかった回は、後の通知も送られぬので外れぬ。失敗用 Issue が既に開いている回は、新しい失敗用 Issue の通知を送らぬので、効くのは再通知が届いた回だけ(再通知は 1 項目に 1 度)。
- **通知を落とした回は赤のまま**: 終了コードは、保存した記録に項目があるか、**その回に落ちた通知が 1 つでもあれば** 8。項目を外した回も、通知を失った事実を Actions の画面で隠さぬため赤にする。項目が無くなった次の回で 0 に戻り、失敗用 Issue は「回復した」とコメントして閉じる。
- **手動実行**: 取得に失敗した・版が取得元に無い・手順書が失敗した・Issue が失敗した・通知が失敗した・認証の道が 0 個か 2 個以上(Issue が既にあって何も作らずに済んだ時も)、のどれかがあれば終了コード 8。セキュリティ修正の無い版はイベントが無く、標準エラーに注記を出して 0。記録も要人手の数も触れぬ(要人手の数は次の定期実行が印の Issue を見て消す)。
- **認証の有無だけを見る**: `CLAUDE_CODE_OAUTH_TOKEN`・`ANTHROPIC_API_KEY`・`ANTHROPIC_AUTH_TOKEN` と `CLAUDE_CODE_USE_*` の値は、空でないかを調べるだけで、ログ・記録・Issue・通知・例外のどこにも出さぬ(出るのは名前だけ)。通知の送り先の URL・鍵も同じ。
- **作業用の置き場**(`--out-dir`)の `pending.json` などは、記録のブランチの外に置く。記録のブランチに commit するのは `state.json` と `failures.json` だけ(workflow の側でパスを明示する)。

## 6. 終了コード

| 値 | 意味 | どのコマンドか |
| --- | --- | --- |
| 0 | 最後まで済み、失敗している項目が無い | `run-scheduled`・`run-manual` |
| 8 | 最後まで済んだが、失敗した・失敗が続いている物がある(取得できぬ製品・手順書や Issue を作れぬ・通知できぬ・認証の道が 0 個か 2 個以上・要人手)。`run-scheduled` では、保存した記録に項目がある時のほか、**その回に落ちた通知が 1 つでもある時**(その送り先の項目を同じ回で外した時も)。workflow を赤にする | 両方 |
| 9 | 何も処理しなかった: 記録(`state.json`・`failures.json`)が読めぬ・ルール集が読めぬ・GitHub が設定されていない・作業用の置き場が書けぬ | 両方 |
| 10 | 最後まで済んだが、記録を保存できなかった(`failures.json` が書けぬ・`commit-state` の入力が合わぬ・`state.json` が書けぬ)。旧い記録はそのまま | `run-scheduled` |
| 64 | 引数の誤り | 両方(共通) |

8・9・10 は、`check` の 2・3、`runbook` の 4・5、`commit-state` の 6・7、共通の 64 と紛れぬ。`run-scheduled` で 8 と 10 の両方に当たる回は 10。

`run-scheduled` の「失敗が続いている」は、その回の最後の `failures.json` に項目が 1 つでもあること。`commit-state` は止めたイベントがあっても 0 で終わるので、赤にする判定は失敗の記録の側でする。

## 7. Actions のログの 1 行

標準エラーの最後に、数だけの 1 行が出る(値・URL は出ぬ)。

```
advisory_runbook: scheduled run: events=0 claude_called=0 issues_created=0 comments=0 already_there=0 not_run=0 notices_sent=0 notices_failed=0 failing_items=0 state_written=true events_recorded=0
```

| 欄 | 意味 |
| --- | --- |
| `events` | 検知したイベントの数 |
| `claude_called` | Claude を呼んだイベントの数 |
| `issues_created`・`comments` | 作った Issue の数・更新のコメントを書いたイベントの数。`comments` には、見つかった Issue に追いついて更新のコメントを書いた回(`already_exists`)も入る(`update_commented` の通知の数と同じ数え方)。続きの片や欠けた片を足しただけの回は入らぬ |
| `already_there` | 照らしで印の Issue が見つかり、何も作らなかったイベントの数(追いついて更新のコメントを書いたイベントも含む。`comments` にも入る) |
| `not_run` | 手順書を作らず止めたイベントの数(要人手・認証なし) |
| `notices_sent`・`notices_failed` | 通知の送信の成功・失敗(送り先ごとに数える) |
| `failing_items` | この回の最後の `failures.json` の項目の数(`run-scheduled` だけ) |
| `state_written` | `state.json` を書いたか(道具の初回は `check` が書くので `true`)(`run-scheduled` だけ) |
| `events_recorded` | 記録を進めたイベントの数(`run-scheduled` だけ) |

道具の初回は `events=0 claude_called=0 issues_created=0` で、`state_written=true`。`run-manual` は `manual run:` で始まり、後ろの 3 欄は付かぬ。
