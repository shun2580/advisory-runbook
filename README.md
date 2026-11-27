# advisory-runbook

> この手順書は公式アドバイザリをもとに自動生成した判断の補助です。正確さは保証しません。最終的な判断は、根拠のリンク先の原文を確認したうえで行ってください。

## 目的

脆弱性を修正したバージョンアップが発表されたとき、既存システムで攻撃が成立しうるか(緊急対応が必要か)を調べるには、「何を、どう確認すればいいか」が要ります。この手間を減らすため、公式のリリース情報の更新をきっかけに、確認項目と確認方法を手順書として自動で提示するツールです。対象は nginx、Apache httpd、PHP、Node.js です。

既存の脆弱性スキャナーは「該当バージョンかどうか」までしか出しません。このツールは、成立条件を自分の構成で確かめる手順を出す点で役割が異なります。

- 根拠は公式情報のみ(ブログなどの二次情報は使いません)
- ツールは緊急度を判定しません。判定基準を示し、判断は人が行います
- 成立条件が読み取れない場合は、推測せず「要確認」と出します

詳しくは [docs/spec.md](docs/spec.md) を参照してください。

## 開発

```
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements-dev.txt
.venv/bin/pip install --no-deps -e .
.venv/bin/ruff check . && .venv/bin/mypy --strict && .venv/bin/pytest
```

依存の固定は pip-tools(`pip-compile`)で行い、`requirements.txt`(実行に必要なもの)と `requirements-dev.txt`(開発用を含む)に置いています。pip-tools は開発用の依存には含めず、固定を作り直すときだけ別に入れます。

```
pip install pip-tools
pip-compile --generate-hashes --strip-extras -o requirements.txt pyproject.toml
pip-compile --generate-hashes --strip-extras --extra dev -o requirements-dev.txt pyproject.toml
```

## 使い方

使い方は #04 で足します。

## 利用者への注意(公開範囲)

利用者には非公開リポジトリでの運用を推奨します。その理由は #04 で足します。

## ライセンス

MIT([LICENSE](LICENSE))
