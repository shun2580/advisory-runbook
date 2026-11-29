# 公開の前の確認表

リポジトリの可視性を「公開」に切り替える前に、管理者が見る項目の一覧です。**この表は判断の材料までで、公開するか・履歴を書き換えるかは管理者が決めます。** ここに書かれた確かめ方をすべて通っても、公開してよいという結論にはなりません。見つかった物を残すか直すかは、項目ごとに管理者が決めて、決めたことを記録に残してください。

- 各項目は「**何を**」「**どう確かめ**」「**何なら可**」の 3 つで書いています。「可」は、その項目の確認として足りる状態のことで、公開の可否そのものではありません。
- コマンドは、リポジトリの直下で、公開する直前の HEAD(公開に使うブランチの先頭)に対して走らせます。道具は `.venv` に入っているものを使います(入れ方は `README.md` の「開発」の節)。
- 確かめられていない物は「未確かめ」と書き、合格とは書きません(項目 7)。
- 取り込んだ公式の本文・秘匿値は、確認の出力にそのまま出さず、件数と種類だけを見ます。

## 1. 全履歴の点検の結果

**何を**: 全 ref の全 commit の ① 追加行・消した行 ② 変えたファイルの路 ③ commit メッセージ ④ 作者・commit 者の名とメールを、次の 5 種類について走査した結果。

| 種類 | 見る物 |
| --- | --- |
| `internal-word` | 公開したくない語(管理者が持つ一覧にある語) |
| `absolute-path` | `/home/` などの絶対路・Windows の利用者の路 |
| `email` | メールアドレス(commit の作者の欄を含む) |
| `user-or-host` | この機の利用者名・ホスト名 |
| `secret-shape` | 秘匿値の形(`sk-ant`・`ghp_`・`Bearer ` など。値は出さず、長さだけを出す) |

**どう確かめ**:

1. 語の一覧は **リポジトリの外** に置く(管理者が持つ。リポジトリに入れると、その一覧自体が走査に当たって 0 件にならない)。走らせる直前に、一覧が追跡対象の外にあることを見る。

   ```sh
   case "$(realpath -m <語の一覧>)" in "$(git rev-parse --show-toplevel)"/*) echo INSIDE;; *) echo outside;; esac   # outside が期待
   ```

2. 公開する直前の HEAD で走らせる。**前回の走査の後に増えた commit は、前回の結果に入っていない**ので、必ず走らせ直す。

   ```sh
   .venv/bin/python -m tools.history_scan --repo . \
       --words-file <語の一覧> \
       --output <リポジトリの外の出力先>.md
   echo "exit: $?"
   ```

   終了コード: `0` 見つからない・`1` 見つかった・`2` 走査自体の失敗・`64` 使い方の誤り。標準出力の最後の行に `commits=<走査した commit の数> findings=<件数>` が出る。
3. 出力の「Summary」の表で、種類ごとの件数を見る。**件数だけを見て、中身は出力のファイルで 1 件ずつ見る**(出力はリポジトリの外に置き、commit しない)。
4. 走査の限界を確かめる。道具は次を**走査しない**: どの ref からも届かない物・注釈つき tag のメッセージ・git notes・GitHub 側の物(Issue・PR・Actions のログ。項目 2・9)・作業木の追跡外のファイル。

   ```sh
   git tag --list | wc -l            # tag の数。0 でなければ注釈つきか確かめる(下)
   git for-each-ref --format='%(objecttype) %(refname)' refs/tags | grep -c '^tag '   # 注釈つき tag の数
   git notes list 2>/dev/null | wc -l
   git branch -a                     # 走査が見る ref の一覧。記録のブランチが手元に無ければ項目 2 へ
   ```

**何なら可**: 次のどちらかが、種類ごとに言える。

- 走らせて **0 件**。
- 件数が 0 でない種類は、**残す物を管理者が 1 件ずつ(または分類ごとに)決め、決めた内容を記録した**。参考として、前回の走査(2026-11-30 の 00:56・commit 113 件)の分類は次のとおり。件数は今の HEAD では変わっている。

  | 種類 | 前回の件数 | 前回の分類 |
  | --- | --- | --- |
  | `internal-word` | 34 | すべてファイルの本文(commit メッセージには 0)。履歴にだけ残る物と、走査の後で消す予定だった物がある |
  | `absolute-path` | 14 | 取り込んだ公式の本文の中の第三者の路と、試験の仮の値 |
  | `email` | 610 | 作者・commit 者の欄(同じ 1 つの noreply 形)・署名の宛先(`noreply` 形)・取り込んだ公式の本文の連絡先・試験の仮の値 |
  | `user-or-host` | 226 | すべて作者・commit 者の欄の名。ファイルの中・メッセージには 0 |
  | `secret-shape` | 7 | すべて試験の作り物の値(接頭の後が作り物の字であることを、伏せ字にして確かめた) |

  作者・commit 者の欄(実名の形の名と、利用者名を含む noreply 形のメール)を公開してよいかは、管理者が決める。書き換えるなら全 commit の hash が変わる。

## 2. 記録のブランチ(GitHub 側)の中身

**何を**: 定期実行が処理済みの記録を置く専用のブランチ `advisory-runbook-state`。手元の `git log --all` には、取り込んでいなければ入らないので、項目 1 の走査の対象外になりうる。

**どう確かめ**:

```sh
git fetch origin advisory-runbook-state          # 管理者の端末で(開発側は GitHub の資格情報を持たない)
git ls-tree -r --name-only origin/advisory-runbook-state   # state.json と failures.json の 2 つだけか
git log --format='%h %an <%ae> %s' origin/advisory-runbook-state
.venv/bin/python -m tools.history_scan --repo . --words-file <語の一覧> --output <リポジトリの外の出力先>.md
```

取り込んだあとの走査は、`git log --all` がこのブランチも含むので、項目 1 の走らせ直しと同時にできる。`state.json` の中身が、取り込んだ公式の公開情報(製品・版・アドバイザリの識別子)だけかも、目で見る。

**何なら可**: ファイルが `state.json` と `failures.json` だけ。作者が `github-actions[bot]`。走査の結果が項目 1 の「可」を満たす。`state.json`・`failures.json` に、シークレットの値・Issue の本文・利用者の情報が無い。

## 3. 開発用の作業フォルダが履歴に無いこと

**何を**: 開発の指示書などを置く作業用のフォルダ(名は、項目 1 の語の一覧にある語の 1 つ。点で始まるフォルダ)が、どの commit にも入っていないこと。追跡しない設定(`.git/info/exclude`)は手元の設定で、clone には伝わらないので、**履歴そのもの**を見る。

**どう確かめ**: フォルダの名は、この文書の中にも字どおりには書かない(書くと項目 1 の走査に当たるため)。次のように、字の連結で変数に入れて使う。`D` の値は、管理者が語の一覧で見える名に合わせる(下の例の `.sho""gun` は、シェルが 1 つの字につなぐ)。

```sh
D=.sho""gun
git log --all --oneline -- "$D" | wc -l                          # 0 であること
git ls-files "$D" | wc -l                                         # 0 であること
git log --all --name-only --format= | sort -u | grep -cF "$D/"    # 0 であること(grep の終了コードは 1 でよい)
git check-ignore -v "$D"                                          # 手元で追跡の外になっている設定の出処(参考)
```

**何なら可**: 上の 3 つの数がすべて `0`。

## 4. シークレットが workflow に直書きされていないこと

**何を**: `.github/workflows/` の 3 つのファイルに、秘匿値(トークン・API キー・Webhook の URL・署名の鍵)の値が書かれていないこと。値は `${{ secrets.<名前> }}` の形でだけ使われていること。

**どう確かめ**:

1. 秘匿値の形を探す。形の字は、このファイル自体や走査に当たらぬよう、**字の連結**で書く(シェルは隣り合う引用符を 1 つの字にする)。

   ```sh
   grep -rnE 'sk-ant''-|gh''p_|github_pat''_|xox''[bap]-|Bearer ''[A-Za-z0-9]|hooks\.slack\.com/services/[A-Za-z0-9]' .github/ ; echo "rc=$?"
   ```

   `rc=1`(見つからない)が期待。
2. 値が `secrets.` 以外の形で書かれていないかを見る。シークレットの名の行で、値が `${{ secrets.… }}` でない物を出す。

   ```sh
   grep -rnE '^\s+(CLAUDE_CODE_OAUTH_TOKEN|ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|SLACK_WEBHOOK_URL|GENERIC_WEBHOOK_URL|GENERIC_WEBHOOK_SECRET|GITHUB_TOKEN):' .github/workflows | grep -v 'secrets\.' ; echo "rc=$?"
   ```

   `rc=1` が期待。あわせて、ログインの道を選ぶ名(クラウド経由の `CLAUDE_CODE_USE_BEDROCK`・`CLAUDE_CODE_USE_VERTEX`・`CLAUDE_CODE_USE_FOUNDRY`)が workflow に書かれていないことも見る(値は秘匿ではない。`docs/ci.md` の T0-3 の決めで、配る workflow には書かぬ。書いて `--pass-env` で渡し、シークレットもあれば、認証の道が 2 つになり、Claude を呼ばず失敗する)。

   ```sh
   grep -rnE 'CLAUDE_CODE_USE_(BEDROCK|VERTEX|FOUNDRY)' .github/workflows ; echo "rc=$?"
   ```

   こちらも `rc=1` が期待。
3. 使われているシークレットの名の一覧が、`docs/ci.md` 10-2 節の表と合っているか。

   ```sh
   grep -rnoE '\$\{\{ *secrets\.[A-Z_]+' .github/workflows | sed 's/.*secrets\.//' | sort | uniq -c
   ```

   出る名は `ANTHROPIC_API_KEY`・`CLAUDE_CODE_OAUTH_TOKEN`・`GENERIC_WEBHOOK_SECRET`・`GENERIC_WEBHOOK_URL`・`GITHUB_TOKEN`・`SLACK_WEBHOOK_URL` の 6 つだけ。
4. ジョブ全体の `env:`(2 か所)に、シークレットが置かれていないこと(要る手順の `env:` にだけ置く決め。`docs/ci.md` 10-2 節)を、目で見る。

   ```sh
   grep -n -A12 '^    env:' .github/workflows/scheduled.yml .github/workflows/manual.yml
   ```

5. 履歴の追加行にも無いこと。項目 1 の `secret-shape` の件数(過去の版の workflow を含む)。

**何なら可**: 1・2 が `rc=1`、3 が上の 6 つだけ、4 のジョブ全体の `env:` に `secrets.` が無い、5 が項目 1 の「可」を満たす。

## 5. LICENSE・README.md・README.ja.md・SECURITY.md

**何を**: 4 つのファイルがあり、互いのリンクと、中の相対リンクが切れていないこと。英語の `README.md` と日本語の `README.ja.md` が互いにリンクしていること。免責の固定文言が両方にあること。

**どう確かめ**:

```sh
ls -l LICENSE README.md README.ja.md SECURITY.md      # 4 つとも在る
head -3 LICENSE                                        # ライセンスの名(MIT)
grep -c 'README.ja.md' README.md                       # 1 以上
grep -c 'README.md' README.ja.md                       # 1 以上
```

相対リンクが指す先が在るか(`http` などの外へのリンクは対象外):

```sh
python3 - <<'PY'
import pathlib, re
broken = 0
for name in ("README.md", "README.ja.md", "SECURITY.md"):
    path = pathlib.Path(name)
    if not path.exists():
        print("MISSING", name); broken += 1; continue
    for m in re.finditer(r"\]\(([^)#\s]+)(#[^)]*)?\)", path.read_text(encoding="utf-8")):
        target = m.group(1)
        if re.match(r"[a-z]+:", target):
            continue
        if not (path.parent / target).exists():
            print("BROKEN", name, target); broken += 1
print("broken:", broken)
PY
```

免責の固定文言が、日本語・英語の README に、コードの定数と字どおりに入っているか:

```sh
.venv/bin/python - <<'PY'
import pathlib
from advisory_runbook.runbook.header import DISCLAIMER_EN, DISCLAIMER_JA
ja = pathlib.Path("README.ja.md").read_text(encoding="utf-8")
en = pathlib.Path("README.md").read_text(encoding="utf-8")
print("ja:", DISCLAIMER_JA in ja, "en:", DISCLAIMER_EN in en)
PY
```

あわせて目で見る: `README.ja.md` と `README.md` の「利用者への注意(公開範囲)」の節に、非公開リポジトリでの運用を推奨する**理由**(Issue から使っている製品や対応中の脆弱性が読み取れる)が書かれているか。英語の README の末尾に、英語の免責文は訳であるという 1 行があるか。見出しへのリンク(`#…`)は、上のコマンドが見ないので、クリックして開くか見出しの綴りを目で照らす。

**何なら可**: 4 つとも在る・`broken: 0`・`ja: True en: True`・README の 2 つが互いにリンクしている・上の目視の 3 点が満たされている。

## 6. `SECURITY.md` の報告の入口が実際に開いているか

**何を**: `SECURITY.md` は、GitHub の非公開の脆弱性報告(Private vulnerability reporting)を使うよう書いている。この機能は、**リポジトリの設定で管理者が有効にして初めて**使える(`SECURITY.md` が 2026-11-30 に確かめた公式の頁: <https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository>)。ファイルを置くだけでは入口ができない。

**どう確かめ**: 公開に切り替えたあと、ログインしていない状態(または別のアカウント)で、リポジトリの「Security」タブ(「Security and quality」と出る場合がある)を開き、「Report a vulnerability」のボタンが出ることを見る。設定の場所は Settings → Advanced Security → Private vulnerability reporting。公開の前にも、同じ設定の画面で有効になっていることは見られる。

**何なら可**: 設定が有効で、ボタンが出る。出ないまま公開するなら、`SECURITY.md` の「ボタンが無い場合」の案内が実態に合っていることを、管理者が確かめて決める。

## 7. 本物の確かめの結果(未確かめが残る)

**何を**: `docs/ci.md` の R の表(8 節・10-5 節)と `docs/first-run.md` の本物の確かめの結果。**未確かめの R が残ることを、公開の判断の材料として見る**(合格とは書かない)。

**どう確かめ**: `docs/ci.md` の 10-6 節の記録(2026-11-29・管理者が Actions の画面とログで確かめた)と、8 節・10-5 節の「結果」の列を読む。未確かめの行を一覧にする。

```sh
grep -nE '^\| R[0-9]+ ' docs/ci.md | grep -E '未確かめ|確かめない|結果の記録に無い|欠番'
```

この記録の時点(2026-11-29)で、結果が合格でない行は次のとおり。**公開の前に確かめるか、未確かめのまま公開するかを管理者が決める。**

| 項目 | 状態 | 公開の判断に関わる点 |
| --- | --- | --- |
| R10 | 未確かめ | コードブロック・インラインコードの中の `@名前`・`#番号` が、本物の GitHub でメンション・自動リンクにならないか。道具はコードの外の `@名前` を囲んで働かぬようにするが、**囲みの中で働かぬかは公式に記述が無く、実機でも確かめていない**。公開したリポジトリでは、働いた場合に実在の利用者へ通知が飛びうる(`docs/ci.md` 5 節) |
| R11 | 未確かめ | 短い hash の自動リンクが働くか |
| R13 | 未確かめ | Slack に送った本文が字どおり表示されるか(Slack を設定していないため) |
| R17 | 未確かめ | 手動実行と定期実行が重なったときの待ちの置き換わり |
| R12 | 未確かめ(60 日後) | 公開リポジトリでは、60 日間リポジトリの動きが無いと定期実行が自動で無効になる。記録のブランチへの push がその動きに数えられるかは、60 日後でなければ分からない。README に、無効になったら Actions の画面で有効にし直す旨が書かれているか |
| R19 | 結果の記録に無い | 外部の action の版が動くこと。`ci` が緑であることしか記録に無い |
| R9 | 確かめない項目 | 本文・コメントの上限の字数(公式に記述なし)。上限に当たれば 422 が失敗として出る |
| Issue の編集(`PATCH`)・コメントの作成 | 未確かめ | 失敗用 Issue の更新と「回復した」のコメントが、本物で通るか(`docs/first-run.md` 5 節の「失敗の道」が未実施) |

追加で、次のものは本物の確かめの記録に無く、この表では何も言えない: Slack・汎用 Webhook の本物の送信、`ADVISORY_RUNBOOK_LANG` を `en` にした本物の実行。

**何なら可**: 未確かめの各行について、「公開の前に確かめた」または「未確かめのまま公開すると管理者が決めた」のどちらかが記録されている。

## 8. 記録の置き場(本物の `claude -p` の記録・判定テストの出力)を commit していないこと

**何を**: 本物の `claude -p` の記録(`--record-dir` の `*.stream.jsonl`・`*.stderr.txt`・起動の事実の JSON)、ぶれの検証の出力(`variance-<日付>/`)、判定テストの出力(`--log-dir`)は、**リポジトリの外**に置き、commit しないこと。記録には、本物のモデルの出力・環境変数の名・作業用のパスが入りうるため。

**どう確かめ**: 履歴と今の追跡の両方で、記録の置き場の名と、記録のファイルの形が無いことを見る。

```sh
git log --all --name-only --format= | sort -u | grep -E '\.stream\.jsonl$|\.stderr\.txt$|(^|/)record/|(^|/)variance-|(^|/)trials|(^|/)\.work/' ; echo "rc=$?"
git ls-files | grep -E '\.stream\.jsonl$|\.stderr\.txt$|(^|/)record/|(^|/)variance-|(^|/)trials|(^|/)\.work/' ; echo "rc=$?"
git status --short | grep -E '^\?\?' | head          # 追跡の外にあるファイル。記録が repo の中に混ざっていないか
```

`tests/` の下にある偽の `claude` の出力の見本(試験の入力。本物の記録ではない)は、`record/` や `*.stream.jsonl` の名では置かれていない前提で、上の 2 つの `rc` が `1`(見つからない)になる。当たった場合は、本物の記録か、試験用の見本かを 1 件ずつ見て決める。

**何なら可**: 上の 2 つが `rc=1`。当たった物は、試験用の見本であることを確かめたか、管理者が残すと決めた。`git status` に、記録のように見える追跡の外のファイルが無い。

## 9. 公開で見える GitHub 側の物

**何を**: リポジトリを公開にすると、ファイルと履歴のほかに、次の物も見える状態になる。項目 1 の走査は GitHub 側の物を見ない。

**どう確かめ**(管理者が GitHub の画面で):

- **Issues**: 本物の確かめで作られた Issue(題・本文・コメント・ラベル)。使っている製品や対応中の脆弱性が読み取れる内容でないか。不要なら公開の前に閉じる・消すかを決める(Issue の本文は、閉じても公開後に読める)。
- **Actions の実行の記録**: 過去の実行のログに、シークレットの値・内部の語・路が出ていないか。シークレットの値をログで伏せる GitHub の仕組みに頼らず、目で見る。この道具は Claude の呼び出しの記録(`--record-dir`)を成果物として上げない作りだが(`docs/ci.md` 10-4 節の T6-11)、実際に成果物が無いことを Actions の画面で見る。
- **Settings → Secrets and variables**: シークレットと変数の一覧。使っていない古い物が残っていないか(`docs/ci.md` 10-2 節の表にある名だけが残っているのが期待)。
- **ブランチ・tag・Releases・Pull request**: 項目 1・2 の対象外の物が無いか。`git ls-remote origin` の出力で、`main` と `advisory-runbook-state` のほかに ref が無いかを見る。
- **Settings の「Actions」→「General」**: 公開すると、fork や外部からの Pull request が workflow を動かせるようになる。その設定(fork からの実行の承認・`Workflow permissions`)が、意図した値になっているか。この表の作成者は、これらの設定の既定値を公式の頁で確かめていない(未確かめ)ので、管理者が設定の画面と公式の説明を見て決める。

**何なら可**: 各項目を見て、公開してよい内容であることを管理者が確かめた。または、不要な物を公開の前に消した。

## 10. 取り込んだ公式の本文・第三者の連絡先

**何を**: 試験の実物として、公式のアドバイザリの本文(Apache の CVE の JSON・PHP の GHSA の JSON のほか、nginx・Node.js の公式の文書の写し)が `tests/fixtures/` に入っている。公式が公開している本文そのままだが、**第三者の連絡先(メール)や、第三者のスタックトレースの路**を含む。項目 1 の `email`・`absolute-path` の大部分はこれに当たる。

**どう確かめ**:

```sh
git ls-files tests/fixtures | wc -l                    # 取り込んだ物の数
du -sh tests/fixtures                                  # 大きさ
sed -n 1,60p docs/sources.md                           # 取り込んだ物と、リポジトリの外に残した物の表(出所・取った日時)
```

出所は `docs/sources.md` にある。**各公式の本文の再配布の条件(利用条件・ライセンス)を確かめた記録は、`docs/` に無い。** 未確かめなので、公開の前に、取り込んだ出所ごとの公式の利用条件を管理者が確かめるか、本文の写しを試験から外す(要約の最小の見本に替える)かを決める。

**何なら可**: 出所ごとに、再配布してよいことを管理者が確かめた、または写しを外した、のどちらかが記録されている。第三者の連絡先を残すか伏せるかも、決めて記録されている。

## 11. 公開の直前の HEAD で、試験が通ること

**何を**: 公開する commit で、`ruff`・`mypy --strict`・`pytest`(SKIP 0)が通ること。公開の直前の変更で壊れていないこと。

**どう確かめ**:

```sh
git status --short                                     # 作業木に未 commit の変更が無いこと
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy --strict
.venv/bin/pytest -q -rs 2>&1 | tail -5                 # 「skipped」が出ないこと
```

GitHub 側では、公開に使うブランチの先頭の commit で、Actions の `ci` が緑であること(`actionlint` の手順を含む)。

**何なら可**: `git status` が空・3 つの検査が通る・`pytest` が全件通って SKIP が 0・`ci` が緑。通らない場合は、通らない理由を管理者が確かめて決める。

## 12. 公開のあとに変わること(見ておく物)

**何を**: 公開すると運用が変わる点。公開の前に、読んで知っておく。

- 公開リポジトリでは、60 日間リポジトリの動きが無いと、定期実行が自動で無効になる(項目 7 の R12)。
- 生成される Issue は、リポジトリが公開なら誰でも読める。使っている製品や対応中の脆弱性が読み取れるため、**利用者には非公開リポジトリでの運用を推奨している**(`README.md`・`README.ja.md` の「利用者への注意(公開範囲)」)。このツールの本体を公開することと、利用者が自分の運用を非公開にすることは別の事で、前者は本表の対象、後者は README の案内。
- 公開した後に履歴を書き換えると、fork・clone に残った物は消せない。**履歴の書き換えを考えるなら、公開の前に行う**(書き換えるかは管理者が決める。項目 1)。

**何なら可**: 管理者が上の 3 点を読んだ。

## 管理者が決めて、記録に残す物の一覧

| 項目 | 決める事 |
| --- | --- |
| 1 | 走査で見つかった物を残すか・書き換えるか。作者・commit 者の欄を残すか |
| 2 | 記録のブランチの中身を公開してよいか |
| 6 | 非公開の脆弱性報告を有効にするか |
| 7 | 未確かめの R を、公開の前に確かめるか |
| 8 | 記録の置き場に当たった物を残すか |
| 9 | 公開前に消す Issue・実行の記録・シークレットがあるか |
| 10 | 取り込んだ公式の本文を再配布してよいか |
| 全体 | リポジトリの可視性を切り替えるか |
