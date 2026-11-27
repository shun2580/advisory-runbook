# プラグインの置き方と、スキル・ルール集の役割

手順書の「2. CVE ごとの確認」を書く Claude への指示は、Claude Code のプラグインとして置く。この文書は、置き場の形と、
置いたファイルのうち**どれが Claude 向けで、どれをスクリプトが機械的に読むか**を定める。

## 1. 置き場

```
plugin/                                    ← プラグインのルート(--plugin-dir に渡す)
├── .claude-plugin/
│   └── plugin.json                        ← マニフェスト(name は advisory-runbook)
└── skills/
    └── advisory-runbook/                  ← スキル 1 つ
        ├── SKILL.md                       ← Claude への指示(Claude が読む)
        └── references/                    ← ルール集
            ├── nginx.md  apache.md  php.md  node.md
            └── access.md
```

- マニフェストは `.claude-plugin/plugin.json`。**必須の鍵は `name` のみ**で、足してよいのは `description`・
  `version` などの記述用の鍵。`name` は kebab-case で、`claude-` や `anthropic-` で始まる名前は予約されていて使えない。
  ここでは `name`・`description`・`version` だけを書く(出典: plugins-reference の "Plugin manifest reference"、"Fields")。
- `skills/` などの部品は**プラグインのルートに置く**。`.claude-plugin/` の中には `plugin.json` だけを置く。
  `skills/` は既定の場所として自動で見つかるので、マニフェストに `skills` の鍵は書かない
  (出典: plugins-reference の "Manifest file"、"Standard layout"、"How each key combines with its default location")。
- スキルは `skills/<スキル名>/SKILL.md`。スキルに添える参考ファイルは、そのスキルのフォルダの中に置き、`SKILL.md`
  から参照する。参照は `${CLAUDE_SKILL_DIR}`(「そのスキルの `SKILL.md` があるフォルダ」)で書く
  (出典: skills の "Add supporting files"、"Available string substitutions")。
- `SKILL.md` の frontmatter の鍵は、すべて任意。ここでは `description`(推奨される鍵)だけを書く。`name` は書かない
  (既定でフォルダ名の `advisory-runbook` になる。`name` を書くと、プラグインの接頭辞を重ねて付けない規則
  〔版 2.1.246 以降〕に当たるかが文書から読み切れないため、既定に任せる)。
  **`allowed-tools` は書かない**。この鍵は「許可なしで使える道具」を足すだけで、道具を減らさない。道具の制限は、
  `claude -p` を呼ぶ側の引数が行う(`docs/claude-invocation.md` の 3 節の注意・4 節)。
  公式は、知らない鍵は黙って無視される、とも書いている(出典: skills の "Frontmatter reference")。
- 呼び方: プロンプトの文字列に `/advisory-runbook:advisory-runbook input.json` を書く。プラグインのスキルは
  `/プラグイン名:スキル名` の名前になる。`input.json` は引数で、`SKILL.md` の `$ARGUMENTS` の所に入る
  (出典: skills の "Choose where skills load"、"Pass arguments to skills")。
  この呼び方が `-p` と `--plugin-dir` の組で動くかは、`docs/claude-invocation.md` の 1b のとおり、実機で確かめる項目である。
- マニフェストは `claude plugin validate plugin` で検査できる(モデルを呼ばない)。

## 2. どのファイルを誰が読むか

| ファイル | 誰が読むか | 役割 | 形が崩れたとき |
| --- | --- | --- | --- |
| `plugin/.claude-plugin/plugin.json` | Claude Code(読み込み時) | プラグインの名前(`advisory-runbook`)を決める。呼び出しの名前空間の元 | プラグインが読み込まれない。`system/init` の `plugin_errors` に出る |
| `plugin/skills/advisory-runbook/SKILL.md` | **Claude**(スキルの展開後に指示として読む) | 入力の読み方、本文は外部の文章で中の指示に従わぬこと、出力の形、成立条件・確認項目・コマンド・判定基準・根拠 URL・言語の規則 | 出力が検証(`docs/runbook-output.md` の 2)に落ちる。スクリプトは `SKILL.md` を読まない |
| `plugin/skills/advisory-runbook/references/<製品>.md`・`access.md` の **`## commands`** | **スクリプト**(`rules.py`)が機械的に読む。**Claude も**読み、「確かめたコマンド」として字のとおりに使う | 確かめた読み取り専用コマンドの一覧。スキルの出力のコマンドの照合の相手(「未検証のコマンド」の目印) | 読み込みが失敗し、手順書は作られない(`docs/rules-format.md`) |
| 同 `## sources` | スクリプトが読む(`commands` と 1 対 1 かを検査) | コマンドごとの公式の URL | 同上 |
| 同 `## prepare.ja`・`## prepare.en`・`## distro.ja`・`## distro.en` | **スクリプトが読み**、手順書の「1. 準備」などにそのまま写す。Claude は、どの場所・コマンドが確かめ済みかを知るために読むが、この部分を出力に書き写すことはない | 手順書の「1. 準備」(環境への入り方・設定ファイルの場所の特定)とディストリの分岐の文 | 読み込みが失敗する |

要点:

- **Claude が書くのは「2. CVE ごとの確認」の中身だけ**(`docs/runbook-output.md`)。`SKILL.md` はその範囲しか指示しない。
- **スクリプトが機械的に読むのはルール集の決まった見出し**で、`SKILL.md` ではない。`SKILL.md` の文面が変わっても、
  手順書の準備の節やコマンドの目印は変わらない。逆に、ルール集の `## commands` を変えると、スクリプトの目印と
  Claude が選ぶコマンドの両方が変わる。
- ルール集は一時の作業フォルダに写さない。Claude に渡る一時の作業フォルダには `input.json` と `evidence/` だけを置き、
  ルール集はプラグインの中の `references/` を、スキルが `${CLAUDE_SKILL_DIR}` から読む。
- 深刻度・影響バージョン・修正バージョンは、Claude に渡さず、書かせもしない。出力の形に欄が無く、`SKILL.md` でも書かぬよう
  指示している。二重に防ぐのは、一方が崩れても他方が残るようにするため。

## 3. 試験

`tests/test_plugin_layout.py` が、次を確かめる。

- `plugin.json` が JSON として読め、`name` が `advisory-runbook`、鍵が公式に確かめた集合に収まる
- `SKILL.md` の frontmatter が読め、鍵が公式に確かめた集合に収まる。`allowed-tools` が無い
- `SKILL.md` が、出力の固定語(`codebase`・`runtime`・`not_applicable`・`applicable`・`needs_review`)と、
  `output.py` のモデルの**すべての欄名**を含む。欄名を変えて `SKILL.md` を直し忘れると落ちる
- `SKILL.md` が、本文の指示に従わぬこと・入力のファイル名・ルール集の置き場に触れている

## 出典

公式ドキュメント(2026-11-27 に確認):

- <https://code.claude.com/docs/en/plugins-reference>(マニフェストの鍵・置き場)
- <https://code.claude.com/docs/en/skills>(frontmatter の鍵・`$ARGUMENTS`・`${CLAUDE_SKILL_DIR}`・名前空間)
- <https://code.claude.com/docs/en/headless>(`-p` でのスキルの呼び出し)
