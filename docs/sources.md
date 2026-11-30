# 取得元の実物の確かめ(sources)

`docs/spec.md` の「実装前の確認結果」で未確認・実装時に確認とされた所を、公式の取得元の実物で確かめた記録。
根拠は公式の取得元(php.net・api.github.com・raw.githubusercontent.com の各公式リポジトリ)のみ。ブログ等の二次情報は使っていない。

- 取得日時は JST(+0900)。保存した実物の置き場は「保存した実物の置き場」の節に分ける(repo の試験に入れた物と、repo の外に残した物)。
- この調査での取得はすべて認証なし(トークン不使用)。実装は `GITHUB_TOKEN` があれば GitHub API の 2 か所に付ける(PHP の GHSA の節の「実装」)。
- 「spec との一致/食い違い」欄: 一致=仕様書の記述どおり。補足=仕様書にない事実(仕様の本体は変えぬ)。**spec が実装時に確認とした所の答え=仕様の記述と実物が違った所**(spec の本体は変えず、実物に合わせて実装する側の決めを書く)。今回は 1 件(Apache の JSON 形式。第 6 節)。

## 保存した実物の置き場

### repo の試験に入れた物(`tests/fixtures/`・試験が読む)

2026-12-01 に、公式の利用条件が確かめられた物だけを公式の写しとして残し、確かめられなかった物・見つからなかった物は、公式の本文を含まない作り物の最小の見本(`tests/fixtures/synthetic/`)に替えた。出所ごとの利用条件・帰属は `THIRD_PARTY_NOTICES.md`、作り物の出自は各置き場の `README.md`。

| 製品 | 物 | 今の置き場(`tests/fixtures/` の下) | 区分 |
| --- | --- | --- | --- |
| nginx | `security_advisories.xml`・`changes_master.xml`・`changes_stable-1.30.xml`(3 件。取得は 4 節の表) | `nginx/` | 公式の写し(残した) |
| nginx | 上の 3 件から陣が作った報告 2 件 | `runbook/live/` | 派生物(残した) |
| Node.js | 脆弱性 DB `vuln_core_index.json`(2026-11-27T10:12:04) | `node/` | 公式の写し(残した) |
| Node.js | リリーススケジュール `schedule.json`(1 件) | `synthetic/node/` | 作り物(替えた) |
| PHP | リリース一覧 `php_releases_v8_all.json`・GHSA の 1 ページ `ghsa_php_src_p1.json`・ブランチ表 `php_branches.json`(3 件) | `synthetic/php/` | 作り物(替えた) |
| Apache httpd | CVE の JSON と、ファイル一覧 `git_tree_json_dir.json` | `synthetic/apache/`(CVE の JSON 22 件+一覧 1 件) | 作り物(替えた) |
| (陣の作り物) | `rules_ok/`・`runbook/live/README.md` | そのまま | 作り物(元から) |

- **件数の訂正**: これまでここに「Apache は代表 10 件」と書いていたが、実際に repo に置いていたのは **CVE の JSON 全 291 件+一覧 1 件**だった(取得も全 291 件〔5-1 節〕)。
- **替えた物の消した数**(元の路・`git rm`。公開の repo では履歴からも外した): `apache/cve_json/` 291 件・`apache/` の一覧 1 件・`php/` 3 件・`node/schedule.json` 1 件=計 296 件。作り物は別の路(`synthetic/`)に置き、古い路は残していない。
- この調査での取得はすべて認証なし。このあとの各節の「取った日時」は、**元の写しを取った時刻**で、今の `synthetic/` の見本の物ではない(見本は取得していない)。

### repo の外に残した物(試験が読まぬ・URL と sha256 のみ)

取得元の形の確認・出典に使った物。repo には置かない(lint・試験が拾わぬように)。内容は下の URL から取り直せる(API の一覧は時間とともに変わるので、取り直しの内容は一致しないことがある)。

| 名前 | 取得元 | sha256 |
| --- | --- | --- |
| `php_releases_v8.json`(`?json&version=8`・最新 1 件) | `https://www.php.net/releases/index.php?json&version=8` | `b810703e87c663af…` |
| `php_releases_v8_max30.json` | `…/releases/index.php?json&version=8&max=30` | `688f0e090272c08f…` |
| `php_releases_v8.4_max8.json` | `…/releases/index.php?json&version=8.4&max=8` | `627c678c70e46f53…` |
| `php_releases_all_majors.json` | `…/releases/index.php?json` | `80b9ff00946f8607…` |
| web-php の `include/branches.inc` | `https://raw.githubusercontent.com/php/web-php/master/include/branches.inc` | `33ab86e7c396ba8d…` |
| web-php の `public/releases/index.php` | `…/php/web-php/master/public/releases/index.php` | `cc903c93fbc5998b…` |
| web-php の `public/releases/branches.php` | `…/php/web-php/master/public/releases/branches.php` | `46ad5e60f51215b9…` |
| web-php の `public/supported-versions.php` | `…/php/web-php/master/public/supported-versions.php` | `95119b491ce629f9…` |
| web-php の `bin/createReleaseEntry` | `…/php/web-php/master/bin/createReleaseEntry` | `40348837115a092c…` |
| github/docs `rate-limits-for-the-rest-api.md` | `https://raw.githubusercontent.com/github/docs/main/content/rest/using-the-rest-api/rate-limits-for-the-rest-api.md` | `3815984e337dad4d…` |
| github/docs `best-practices-for-using-the-rest-api.md` | `…/github/docs/main/content/rest/using-the-rest-api/best-practices-for-using-the-rest-api.md` | `7e553b6f693b5e28…` |
| HTTP 応答ヘッダ(`*.headers.txt`・PHP の 5 件と Node の 2 件) | 上の各 URL への応答(`ghsa_php_src_p1`・`php_branches`・`php_releases_v8`・`_v8_all`・`_v8_max30`・`_v8.4_max8`、`schedule`・`vuln_core_index`) | (取り直しで変わる) |
| nginx `changes_release-1.30.7.xml` | `https://raw.githubusercontent.com/nginx/nginx/release-1.30.7/docs/xml/nginx/changes.xml` | `c2f4e58f39d059f5…` |
| nginx `branches.json` | `https://api.github.com/repos/nginx/nginx/branches?per_page=100` | `2cf32faf768c62fc…` |
| nginx `tags.json`(タグ一覧の先頭 15 件) | `https://api.github.com/repos/nginx/nginx/tags`(取得時の件数指定は記録せず) | `84a2bdd7839248d6…` |
| Apache `contents_json_dir.json` | `https://api.github.com/repos/apache/httpd-site/contents/content/security/json`(5-1 節) | `976344f836ffb1438a…` |
| Apache `contents_security_dir.json` | `https://api.github.com/repos/apache/httpd-site/contents/content/security` | `9ea37f67ea7136d6…` |
| Apache `cvejsontohtml.py` | `https://raw.githubusercontent.com/apache/httpd-site/main/content/security/cvejsontohtml.py` | `29e62f656e05a8e5…` |
| Apache `impact_levels.md` | `…/apache/httpd-site/main/content/security/impact_levels.md` | `09c4f6707a9d2da3…` |
| Apache `makeconsolidatedjson.py` | `…/apache/httpd-site/main/content/security/makeconsolidatedjson.py` | `53fa7478db53dd7d…` |
| Apache `vulnerabilities_22.sh` | `…/apache/httpd-site/main/content/security/vulnerabilities_22.sh` | `493dae21ba62597b…` |
| Apache `vulnerabilities_24.sh` | `…/apache/httpd-site/main/content/security/vulnerabilities_24.sh` | `ae315ac43e3330444ce…` |

(sha256 は先頭だけを載せた。URL を取り直して照合する。上の web-php・github/docs・Apache の各ファイルと nginx の `changes_release-1.30.7.xml`・`branches.json` は、取り直した内容が保存した物と一致することを確かめてある〔2026-11-27〕。)

以下の各節で `tests/fixtures/...` と書いた保存先のうち、上の「repo の外」の表にある物と、2026-12-01 に作り物へ替えた物(PHP・Apache の写しと Node.js の `schedule.json`)は repo には無い(試験が読むのは `tests/fixtures/synthetic/` の作り物)。

## 1. PHP

### 1-1. リリース情報 JSON

| 項目 | 内容 |
| --- | --- |
| URL | `https://www.php.net/releases/index.php?json&version=8` ほか(下の表) |
| 形式 | JSON(`application/json`)。仕様は `php/web-php` の `public/releases/index.php`(取得: web-php の `public/releases/index.php`〔repo の外・置き場の節〕、2026-11-27T10:09:59) |
| 取った日時 | 2026-11-27T10:09:29〜10:11:03(下の表) |
| spec との一致/食い違い | 一致(`tags: security` あり)+補足(下記) |

取得の形(web-php のソースで確認し、実物で裏づけ):

| 呼び方 | 返るもの | 保存先(`php_releases_v8_all.json` だけ repo の `tests/fixtures/php/` にあったが 2026-12-01 に木から外して作り物に替えた〔公開の repo では履歴からも外した〕。他は repo の外) | 取った日時 |
| --- | --- | --- | --- |
| `?json&version=8` | **最新の 1 件だけ**(`version`・`supported_versions` の欄つき) | `php_releases_v8.json` | 10:09:29 |
| `?json&version=8&max=30` | 新しい順(下記の注意あり)に 30 件。`{ "8.5.13": {...}, ... }`。`version`・`supported_versions` は付かない | `php_releases_v8_max30.json` | 10:10:06 |
| `?json&version=8&max=-1` | 8.x の**全件**(179 件・107 KB) | `php_releases_v8_all.json` | 10:11:03 |
| `?json&version=8.4&max=8` | 系列(8.4)で絞った 8 件 | `php_releases_v8.4_max8.json` | 10:10:06 |
| `?json`(version 無し) | 主バージョンごとの最新 1 件(3・4・5・7・8) | `php_releases_all_majors.json` | 10:10:06 |
| `?json&version=9.9` / `8.4.99` | `{"error":"Unknown version"}`(HTTP 200) | (保存せず) | 10:10 台 |

1 件の欄: `announcement`(`true` か `{"English":"/releases/8_4_25.php"}`。型が揺れる)・`tags`・`date`(`"19 Nov 2026"` 形式・日は 0 埋め)・`source`(`filename`・`name`・`sha256`・`date` の配列)・`museum`(古い版のみ)。**CVE 番号・深刻度は無い**(リリース JSON だけでは成立条件に進めない=GHSA が要る)。

**`tags: security` の付き方(実物 179 件)**

| `tags` の値 | 件数 | 実例 |
| --- | --- | --- |
| `["security"]` | 76 | 8.5.13・8.4.28・8.3.37・8.2.36(2026-11-19)ほか |
| `[]` | 95 | 8.6.0(新系列の初版)・8.5.7・8.4.22(2026-06-04) |
| `[""]`(空文字 1 つ) | 8 | **8.4.25・8.5.10(2026-08-27)**・8.4.11〜8.4.15・8.5.0 |
| 欄そのものが無い | 古い版のみ(PHP 5 以前) | 5.6.40 |

- 付く版: セキュリティ修正のある**各系列のリリースすべて**に付く(2026-11-19 は 4 系列すべて)。1 回のリリース日に複数系列が出る。
- 並び順は**日付順ではない**(`8.4.25`(08-27)が `8.2.33`(07-30)より前に出る)。順序に頼らず `date` と版で並べ直すこと。
- `tags` を決める処理は、web-php のソースから確かめた範囲では見つからなかった(`bin/createReleaseEntry` は告知文を作るだけ。取得: `web-php_bin_createReleaseEntry.txt`)。`include/releases.inc` の手書き=リリース担当者が決める、と読める(推測の域。実物の揺れ `[""]` がその傍証)。
- **CDN のキャッシュ**: 応答は `cache-control: public, max-age=2592000`(30 日)・BunnyCDN。同じ URL が 11/23 や 11/26 のキャッシュ(`cdn-cachedat`)で返った。クエリ文字列を足すと別のキャッシュキーになり新しい応答(`cdn-cache: MISS`)が返ることを確かめた(例 `&_=<epoch>`)。**新着の検知では、キャッシュで古い応答を掴む恐れが残る**(php.net が新リリース時にキャッシュを消すかは実物から確かめられぬ)。取得時に毎回キャッシュ回避のクエリを足すのが安全。

### 1-2. php-src の GHSA(GitHub REST API)

| 項目 | 内容 |
| --- | --- |
| URL | `https://api.github.com/repos/php/php-src/security-advisories?per_page=100&sort=published&direction=desc`(ヘッダ `Accept: application/vnd.github+json`・`X-GitHub-Api-Version: 2022-11-28`) |
| 形式 | JSON 配列(HTTP 200・838 KB・83 件。`Link` ヘッダ無し=1 ページで全件。100 件を超えたら `Link: rel="next"` で続きを取る必要がある) |
| 取った日時 | 2026-11-27T10:10:42(2026-12-01 に写し `tests/fixtures/php/ghsa_php_src_p1.json` を木から外した〔公開の repo では履歴からも外した〕。試験は作り物 `tests/fixtures/synthetic/php/ghsa_php_src_p1.json` を読む) |
| 認証 | 不要(公開済みの `state: published` のみ見える。83 件すべて `published`) |
| spec との一致/食い違い | 一致(「GHSA を使う」)+補足(下記の揺れ) |

**欄の名**(1 件): `ghsa_id`・`cve_id`・`url`・`html_url`・`summary`・`description`・`severity`・`state`・`cvss`・`cvss_severities`(`cvss_v3`・`cvss_v4` それぞれ `vector_string`・`score`)・`cwe_ids`・`cwes`・`identifiers`・`vulnerabilities`(配列)・`published_at`・`updated_at`・`closed_at`・`withdrawn_at`・`author`・`publisher`・`credits`・`credits_detailed`・`collaborating_users`・`collaborating_teams`・`comments`・`created_at`・`private_fork`・`submission`。

- `vulnerabilities[]`: `package`(`ecosystem`・`name`)・`vulnerable_version_range`・`patched_versions`・`vulnerable_functions`。
- `severity`: `critical`/`high`/`medium`/`low`(83 件の内訳 11/17/42/13)。2026-11-19 の 17 件は `cvss_v4` のみ(v3 は `null`)。
- `description`: Markdown。2026-11-19 の 17 件はすべて見出し `Summary`・`Details`・`Impact`・`Affected versions`・`Mitigation` を持ち、2,185〜5,546 字(中央 3,522)。**改行は `\r\n`**(「引用が本文に文字どおりあるか」の照合では改行の扱いを決める要がある)。83 件で本文が空のものは無し。

**GHSA とリリースの結び付け方(実例で確認)**

- 結び付けは **`vulnerabilities[].patched_versions` = リリースの版**(例 `8.4.28`)。リリース JSON に GHSA の ID・CVE は無いので、逆向き(GHSA → 版)でしか結べない。
- 実例(2026-11-19): `GHSA-qc49-hpvq-g2w6`(CVE-2026-129289・critical・sapi-fpm)は 4 系列の行を持ち、`patched_versions` が `8.2.36`・`8.3.37`・`8.4.28`・`8.5.13` で、`vulnerable_version_range` が `< 8.2.36`・`>= 8.3.0, < 8.3.37`・`>= 8.4.0, < 8.4.28`・`>= 8.5.0, < 8.5.13`。その日のリリースに結ぶと 8.5.13=17 件・8.4.28=14・8.3.37=13・8.2.36=12 件。
- 公開は同日(GHSA `published_at` 2026-11-19T14:08 UTC、リリース日 19 Nov)。同日のうちに `updated_at` が動く(18:42・19:01)=「アドバイザリの後からの更新」は `updated_at` で見分けられる。
- 2024 年以降の `["security"]` のリリースで、結べる GHSA が無いのは 8.4.1(2024-11-21)のみ(実測)。2023-08 の 8.1.22・8.2.9 など古い例もある(GHSA の公開は 2023-02 以降)。= 「`tags: security` なのに GHSA に結べない」リリースも実在するので、結べぬ場合は落とさず「要確認」の印にする。

**揺れ(解析で落とさぬための記録。#02 以降の「要確認」の元)**

| 揺れ | 実例 | 件数・場所 |
| --- | --- | --- |
| `patched_versions` が文字列 `"None"`(JSON の `null` ではない) | `GHSA-mmf9-xm3v-hg2x`・`GHSA-jm4m-qfqx-967m`(2026-11-19・範囲 `>= 8.1.x, <= 8.1.34`=EOL の 8.1 系列で修正なし) | 2 行(`patched_versions` が標準形でない行は全部で 7 行) |
| `patched_versions` が空文字 | `GHSA-hh26-4ppw-5864`(2024) | 1 行 |
| 先頭に空白 | `" 8.1.28"`(`GHSA-h746-cjrr-wfmr`・`GHSA-pc52-254m-w9w7`) | 2 行 |
| カンマ区切りで複数 | `"8.1.29, 8.2.20, 8.3.8"`(`GHSA-9fcc-425m-g385`)・末尾にピリオド `"8.3.8."`(`GHSA-w8qr-v226-r27w`) | 2 行 |
| `vulnerable_version_range` の書式が 9 通り(数字を N に置いた型) | `< 8.5.13`・`>= 8.3.0, < 8.3.37`(標準の 2 型=215 行)、`<8.5.11`(空白なし=58 行)、残り 9 行は `>= x, <= y`・`>=x, <=y`・`> x, < y`・`<=x`・`7.3.27 - 7.3.33, ...`・裸の `8.3.6` | `vulnerabilities` の全 282 行のうち標準形でない物 67 行 |
| `package.ecosystem` が `php`(160 行)/ 空文字(114 行)/ `other`(8 行)、`name` が `ext-soap`・`sapi-fpm`・`php-src`・`PHP-FPM`・`php`・空文字 | 2024〜2025 は空文字が大半、2026 は `php`(`other` は 2026-09-24 の `ext-filter` の 8 行) | 部品名としては使えるが、空もある |
| `cve_id` が `null` | 83 件中 4 件(`GHSA-ch8v-r6jh-4vvr`・`GHSA-www2-q4fc-65wf`・`GHSA-wg4p-4hqh-c3g9`・`GHSA-4w77-75f9-2c8w`)=CVE が後から付く余地がある | 4 件 |
| **GHSA の修正版が、`tags` が `[""]` のリリースを指す** | `GHSA-ch8v-r6jh-4vvr`(low・CVE なし・published 2026-09-24)の `patched_versions` が `8.2.34`・`8.3.35`・`8.4.25`・`8.5.10`。他の同日の GHSA はみな `8.4.26`・`8.5.11`。8.4.25・8.5.10 は 2026-08-27 のリリースで `tags` は `[""]`。範囲の書式も他と違う(`<8.4.25`)ので、GHSA 側の誤記か、8月に黙って直していたのかは実物から判らぬ | 1 件(2 リリース) |

→ **「`tags: security` のリリースだけ」を引き金にすると、上の最後の例のような GHSA は拾えない**(仕様のとおり動かせば取りこぼす)。仕様の本体(セキュリティ修正のあるリリースだけ)は変わらぬ。引き金の決めは次の行。

**実装の決め(決めた者=実装担当・理由=取りこぼさぬ側)**: PHP の「セキュリティ修正のあるリリース」は「リリース情報の `tags` に `security` がある、**または** php-src の GHSA の `patched_versions` に当たる」とする。GHSA に結べぬ `tags: security` のリリース(例 8.4.1)と、GHSA があるのに `tags` が `security` でないリリース(例 8.4.25・8.5.10)は、落とさず「要確認」の印と理由を付ける。GHSA の修正版が php.net のリリース一覧に見当たらぬときも、その GHSA に「要確認」の印を付ける。`patched_versions` は空白・カンマ・末尾のピリオドを除いて `N.N.N` にし、文字列 `None` は「取得元が修正なしと明示」と読み(要確認にはせず、`fixed_versions` が空という事実のまま残す)、null・空・空白(修正版が書かれていない)と版でない語(読めなかった)は区別して、その GHSA に「the fix is not stated …」「could not be read as a version …」の理由を付けた要確認にする。GHSA の `description` は改行 `\r\n` を `\n` にして保存する(後で引用を文字どおり照合する本文と同じ文字列にするため)。

### 1-3. PHP のサポート期間

| 項目 | 内容 |
| --- | --- |
| URL(構造化) | `https://www.php.net/releases/branches.php`(JSON。`public/releases/branches.php` が出す。**仕様書にない取得元**) |
| URL(HTML) | `https://www.php.net/supported-versions.php`(HTML 表。構造化データではない。使わなくて済む) |
| 形式 | JSON 配列(25 件=系列ごと)。各件: `branch`・`latest`・`state`(`stable`/`security`/`eol`)・`initial_release`・`active_support_end`・`security_support_end`(いずれも `2026-12-31T00:00:00+00:00` 形式) |
| 取った日時 | 2026-11-27T10:10:35(2026-12-01 に写し `tests/fixtures/php/php_branches.json` を木から外した〔公開の repo では履歴からも外した〕。試験は作り物 `tests/fixtures/synthetic/php/php_branches.json` を読む)。ソース: 同 10:10:00〜10:10:30(`web-php_include_branches.inc.txt`・`web-php_public_supported-versions.php.txt`・`web-php_public_releases_branches.php.txt`) |
| spec との一致/食い違い | 一致(サイトのソースの規則どおり)+補足(構造化 JSON がある=HTML 解析は要らぬ) |

実物(抜粋・`security_support_end`): 8.6=2030-12-31・8.5=2029-12-31・8.4=2028-12-31・8.3=2027-12-31・**8.2=2026-12-31**・8.1=2025-12-31(eol)。8.2 は取得時点で残り 34 日=**90 日前の警告の対象**。

php/web-php のソース(`include/branches.inc`)の計算の規則:

- 初版の日付 = 系列の `.0` のリリース日(`get_initial_release`)。`$BRANCHES` で個別に上書きできる(現在は 8.4 の `date => 2024-11-21` と、古い系列の `stable`/`security`)。
- セキュリティ修正の終了日(`get_branch_security_eol_date`): 8.1 以降 = 初版の日 + 4 年 → **その年の 12/31**。5.3〜8.0 = + 3 年。5.3 未満は最終リリース日。`$BRANCHES[..]['security']` があれば優先。
- 積極サポートの終了日(`get_branch_bug_eol_date`): 初版 + 2 年(8.2 以降は年末まで)。`$BRANCHES[..]['stable']` があれば優先。
- 「サポート中」の系列 = 現在日 < セキュリティ修正の終了日。リリース JSON の `supported_versions`(`version` 指定のみ・`max` 無しのとき)もこの判定の結果(`["8.2","8.3","8.4","8.5","8.6"]`)。
- この規則は仕様書の「公開日+規則(8.2 以降は年末まで)」と一致。**このツールの「サポート期間」は `security_support_end`(セキュリティ修正が出る期間)を使うのが仕様の「セキュリティ修正が出る期間内の系列」と合う**。

## 2. Node.js

### 2-1. 脆弱性 DB

| 項目 | 内容 |
| --- | --- |
| URL | `https://raw.githubusercontent.com/nodejs/security-wg/main/vuln/core/index.json` |
| 形式 | JSON。**配列ではなくオブジェクト**(キーは連番の文字列 `"1"`〜`"204"`=204 件、欠番なし)。`content-type: text/plain`(JSON として読むときは自前で解析)。`cache-control: max-age=300` |
| 取った日時 | 2026-11-27T10:12:04(`tests/fixtures/node/vuln_core_index.json`。応答ヘッダは repo の外) |
| spec との一致/食い違い | 一致(「実物を確認済み」)+補足(下記) |

**欄の名**(全 204 件にある=必須扱いにできる): `cve`(配列。空配列が 14 件)・`vulnerable`・`patched`・`affectedEnvironments`・`severity`。ほぼある: `overview`(202)・`ref`(196)。一部のみ: `description`(97)・`author`・`reported_by`(各 14)・`publish_date`(10・2018〜2019 のみ)・`type`(10・CWE 名)・`cvss`・`cvss_score`(各 2)。

- `severity`: `critical`/`high`/`medium`/`low`/`unknown`(5/90/71/25/13)。
- `vulnerable`: `"22.x || 24.x || 26.x"` の形(semver 風の範囲。先頭に空白のある古い例が 10 件)。
- `patched`: `"^22.23.4 || ^24.22.1 || ^26.12.1"` の形(系列ごとの**最初の修正版**。裸の `N.N.N` が 1 件・先頭空白 10 件)。系列ごとの行になっておらず 1 つの文字列。
- `affectedEnvironments`: `["all"]` が 193 件、`["win32"]` 9 件、`["linux"]` 1 件。
- **公開日の欄は無い**(`publish_date` は 2019 までの 10 件だけ)。新着は連番キー(最大 `204`)の差分で見るしかない。**リリースの版・日付も無い**。結び付けは `ref`(公式ブログの URL の末尾 `october-2026-security-releases` が 1 回のリリースの塊)と `patched`(修正版)で行う。
- 実例: `204`=`CVE-2026-111497`・high・`ref` `.../october-2026-security-releases`・`vulnerable` `22.x || 24.x || 26.x`・`patched` `^22.23.4 || ^24.22.1 || ^26.12.1`・`description` `Node.js Brotli decoder out-of-bounds write permits remote code execution`。`199`=`CVE-2026-106070`・low・`26.x` だけ(`patched` `^26.12.1`)。
- **成立条件の本文**: 直近 30 件(175〜204)は全件 `overview` と `description` がある。`overview` は 192〜816 字(中央 320)=PHP の GHSA(中央 3,500 字)より短い。末尾に「This vulnerability affects Node.js **26.x** and **24.x**.」の形の文が付く。
- 「公式ブログより反映が遅れる可能性」(仕様の注意点): 実物で遅れの有無は判らぬ(ブログは取得元の範囲外なので取っていない)。

**実装の決め(決めた者=実装担当・理由=取りこぼさぬ側)**: アドバイザリの識別子は DB の連番キーから `node-vuln-<キー>` とする(CVE 番号は `cve: []` から後で付くことがあり、同じ CVE が 2 つの entry に出る例〔CVE-2024-27980=141 と 150〕もあるので、キーには使わぬ)。リリースは各 entry の `patched` に出る版(`^22.23.4` なら 22.23.4)から作り、日付は DB に無いので持たぬ(`None`)。`patched` の `>= 10.9.0`・先頭の空白・裸の版も版として読む。本文は `description`(1 行の題)と `overview` を空行でつなぎ、`affectedEnvironments` が `["all"]` でなければ `Affected environments: …` を 1 行足す。`ref` が無い 8 件の根拠 URL は DB の URL にする。`cve` が空の 14 件は落とさず「要確認」。`patched` から版が 1 つも読めぬ entry は「the fix is not stated …」の理由つきの要確認(現データでは 0 件)。必須の欄(`cve`・`vulnerable`・`patched`・`severity`・`affectedEnvironments`、schedule の `start`・`end`)が欠ければ製品ごと失敗にする。

### 2-2. リリーススケジュール

| 項目 | 内容 |
| --- | --- |
| URL | `https://raw.githubusercontent.com/nodejs/Release/main/schedule.json` |
| 形式 | JSON オブジェクト(キー `"v0.8"`〜`"v27"`=27 系列)。`content-type: text/plain`・`cache-control: max-age=300` |
| 取った日時 | 2026-11-27T10:12:04(2026-12-01 に写し `tests/fixtures/node/schedule.json` を木から外した〔公開の repo では履歴からも外した〕。試験は作り物 `tests/fixtures/synthetic/node/schedule.json` を読む) |
| spec との一致/食い違い | 一致(終了日が取れる=90 日前の警告ができる) |

**欄の名**: `start`・`end`(全 27 件)・`maintenance`(23)・`lts`(13)・`codename`(13)・`alpha`(1・`v27` のみ)。日付はすべて `YYYY-MM-DD`(例外なし)。

実例: `v22 {start: 2024-04-24, lts: 2024-10-29, maintenance: 2025-10-21, end: 2027-04-30, codename: Jod}`、`v25 {start: 2025-10-15, maintenance: 2026-04-01, end: 2026-06-01}`(奇数系列は LTS なし・早く終わる)、`v27 {alpha: 2026-10-28, start: 2027-04-22, lts: 2027-10-20, end: 2030-04-30, codename: ""}`(**未リリース・`codename` が空文字**)。

- 「サポート中」= `start` ≤ 今日 ≤ `end`。取得時点: v22(終了 2027-04-30)・v24(2028-04-30)・v26(2029-04-30)がサポート中。v20(2026-04-30)・v25(2026-06-01)は終了済み。v27 は `alpha` で `start`(2027-04-22)前=未リリース扱い(`start` の前は対象外にする規則が要る)。
- 90 日前の警告の対象は取得時点では無し(最も近い v22 の終了まで 154 日)。

## 3. GitHub API の回数制限

出典: `github/docs` リポジトリの `content/rest/using-the-rest-api/rate-limits-for-the-rest-api.md` と `data/reusables/rest-api/*.md`、`content/rest/using-the-rest-api/best-practices-for-using-the-rest-api.md`(取得: 2026-11-27T10:11:44〜10:11:55。保存先は上の「repo の外」の表)。

| 場合 | 公式 docs の値 |
| --- | --- |
| 認証なし | **60 回/時間**(IP アドレス単位。ユーザー・アプリ単位ではない) |
| 認証あり(個人トークン等) | 5,000 回/時間(個人単位。GitHub Enterprise Cloud の組織のアプリ経由は 15,000) |
| Actions の `GITHUB_TOKEN` | **1,000 回/時間/リポジトリ**(GHEC の組織のリソースへは 15,000) |
| 条件つきリクエスト(`If-None-Match`)で `304` | 一次の回数に**数えられない。ただし `Authorization` ヘッダ付きで正しく認証された場合のみ** |
| `GET /rate_limit` | 一次の回数に数えない(二次の制限には数えうる) |
| 二次の制限 | 同時 100 件まで、1 エンドポイント 900 点/分、CPU 時間 90 秒/60 秒 など。`403`/`429` と `retry-after` で来る |

応答ヘッダの実物(認証なし・2026-11-27T10:10:42・`ghsa_php_src_p1.headers.txt`): `x-ratelimit-limit: 60`・`x-ratelimit-remaining: 52`・`x-ratelimit-used: 8`・`x-ratelimit-resource: core`・`x-ratelimit-reset: 1795741928`(=2026-11-27T10:12:08+0900)。公式 docs のとおり、値は応答ごとにばらつくことがあり、ヘッダが正本。

- 実測の注意: 同じ作業のほかの端末(別の作業者)も同じ IP から api.github.com を使っており、**この実測の `remaining` は他者の分を含む**(IP 単位の仕様どおり)。認証なしで `If-None-Match` を送った `304` 応答が回数を減らしたか(52 → 50)は、他者の呼び出しと切り分けられず確定できぬ。docs の記述(認証つきの `304` のみ免除)に従い、認証なしの `304` は数えられる前提で設計するのが安全。
- 実装への含意: 1 回の実行で PHP の GHSA は 1〜数呼び出し(83 件で 1 ページ)。認証なしの 60 回/時間は IP 単位=**GitHub Actions のランナーは IP を共有するため、認証なしでは枯れうる**。Actions では `GITHUB_TOKEN`(1,000 回/時間/リポジトリ)を使う前提にし、認証なしは手元での試用に限るのが妥当。
- **実装(トークンの渡し方)**: 環境変数 `GITHUB_TOKEN` が空でなければ、`run-scheduled`・`run-manual`・`check`・`release` のどの取得でも、PHP の GHSA の取得(`sources/php.py` の `github_token`)と Apache のファイル一覧の取得(`sources/apache.py` の `github_token`)に `Authorization: Bearer` として付ける(`run.registry_for`)。**送るのは `api.github.com` への呼び出しだけ**で、php.net と `raw.githubusercontent.com`(Apache の本文)・nginx・Node.js には付けぬ。`GITHUB_TOKEN` が無い(または空白だけ)なら今までどおり認証なし。401・403 は、他の 2xx 以外と同じく製品の取得の失敗(`FetchError`)で、**トークン無しでやり直さぬ**。値はログ・失敗の理由・記録のどこにも出ぬ。
- `sort=published&direction=desc&per_page=100` は実物で 200 を返し、先頭が最新だった(欄 `sort` の許す値は docs の生成部分で、本書では実物の挙動のみ確認)。

## 4. nginx(数字は保存した実物で検算済み)

### 4-1. アドバイザリ XML

| 項目 | 内容 |
| --- | --- |
| URL | `https://raw.githubusercontent.com/nginx/nginx.org/master/xml/en/security_advisories.xml` |
| 形式 | XML。`<security>` の下に `<item …/>` が新しい順。**79 件** |
| 取った日時 | 2026-11-27T10:09:23(HTTP 200・18,946 バイト。`tests/fixtures/nginx/security_advisories.xml`) |
| spec との一致/食い違い | 一致(公開日の欄が無い)+補足(下記) |

欄(item の属性): `name`(79)・`cve`(**78**)・`advisory`(70・F5 の記事 URL)・`good`(79)・`vulnerable`(79)・`cert`(2)・`core`・`href`(各 1)。子 `<patch name>` は古い物のみ。

- **`cve` は `CVE-` の接頭辞なし**(`2026-132779`。桁は 4〜6 桁=検査は `\d{4}-\d{4,}` に寛く)。**`cve` が無い item が 1 件**(`core="CORE-2010-0121"`)=必須欄としては扱えない。同じ CVE が複数 item に出る型・1 item に複数 CVE の型は無い(78 件とも一意)。
- `good`: `1.31.10+, 1.30.8+`(`+` 付き・カンマ区切り・1〜4 系列)。**`none` が 1 件**(CVE-2009-4487)。`vulnerable`: `1.21.4-1.31.9` の範囲、`範囲, 範囲`・`範囲, 単一版`・`nginx/Windows 0.7.52-0.8.32`・`all` など 6 型。
- **公開日・深刻度の欄は無い**(spec どおり。新着は処理済み CVE との差分)。公開日の代わりに、`good` の版を変更履歴の `<changes ver date>` に引けば「修正版の公開日」が取れる(例 CVE-2026-132779 → 1.31.10 / 1.30.8 とも 2026-11-23)。

### 4-2. 変更履歴(成立条件の本文)

| 項目 | 内容 |
| --- | --- |
| URL | `https://raw.githubusercontent.com/nginx/nginx/<ref>/docs/xml/nginx/changes.xml` |
| 取った日時 | 2026-11-27T10:09:48 前後(HTTP 200) |
| spec との一致/食い違い | **spec の「実装時に確認」の答え**(下記)+補足 |

| ref | バイト | 最新の項 | 保存 |
| --- | --- | --- | --- |
| `master` | 923,823 | 1.31.10 (2026-11-23)・504 リリース | `changes_master.xml` |
| `stable-1.30`(ブランチ) | 902,233 | 1.30.8 (2026-11-23)・502 リリース | `changes_stable-1.30.xml` |
| `release-1.30.8`(タグ) | 902,233(stable-1.30 と同一) | 同上 | (同一のため保存せず) |
| `release-1.31.10`(タグ) | 923,823(master と同一) | 同上 | (同一のため保存せず) |
| `release-1.30.7`(タグ) | 901,502 | 1.30.7 (2026-11-18) | `changes_release-1.30.7.xml` |

- **stable(1.30 系)の変更履歴の置き場所 = `nginx/nginx` の `stable-1.30` ブランチ(または `release-1.30.x` タグ)の `docs/xml/nginx/changes.xml`**。系列の規則は「偶数 minor=stable(1.30)、奇数 minor=mainline(1.31)」。ブランチは `GET /repos/nginx/nginx/branches?per_page=100` で 24 件(`master`・`default`・`stable-0.5`〜`stable-1.30`)。タグは約 600 件でページング必須(`tags.json`・`branches.json` は 2026-11-27T10:09:38)。**`stable-<偶数 minor>` を URL で直接取るほうが API を使わず確実**。
- **master の `changes.xml` は 0.1.0〜1.31.10 の全履歴で、1.30.x の項は 0 件**(検算済み。stable-1.30 には 1.30.x が 9 件)。**1.31 系(mainline)だけで直った CVE は stable-1.30 に出ない**(CVE-2026-120993・CVE-2026-42530 は master のみ=検算済み)。→ 突き合わせは **master を主**、stable-1.30 は「どの 1.30.x に入ったか」の確認用。mainline のみの CVE が stable に無いのは正常で「要確認」にしてはならぬ(`good` に 1.30 系列が含まれぬ CVE は stable を引かない、が条件)。
- 形式: `<change_log><changes ver date><change type="security|bugfix|feature|change|workaround|(無し)"><para lang="ru">…</para><para lang="en">…(CVE-2026-132779).</para>`。**CVE は本文中に `(CVE-2026-132779)` と書かれる(属性ではない・`CVE-` 接頭辞つき)**。突き合わせは `CVE-` を足して照らす。`type="security"` は master 72 件・stable-1.30 70 件(検算済み)。うち CVE 番号が本文に無い security が 13 件(古い Windows 版など)、1 change に複数 CVE が 5 件。
- **XML を標準の解析器で読むと失敗する**: `<!DOCTYPE … SYSTEM "../../dtd/changes.dtd">` の外部 DTD が引けず、`&mdash;`・`&lt;`・`&gt;`・`&amp;` の実体参照が `undefined entity` になる。実装では DOCTYPE を除き実体参照を置換する前処理が要る(`html.unescape` での置換で 2 ファイルとも読めることを確認済み)。
- 全件の照合(実測): アドバイザリの CVE 78 件のうち、master と一致 67・無し 11(すべて 2009〜2013 の古い物)。stable-1.30 と一致 65・無し 13(古い 11 件+ 2026-120993・2026-42530=mainline のみ)。
- 成立条件の本文: **英文 1〜数文の事象の要約**(設定ディレクティブ名が出る型が多い)。取れない: 厳密な設定の組み合わせ・緩和策・CVSS(アドバイザリ XML にも無い)。`advisory` の F5 記事は取得元の範囲外で未確認。

## 5. Apache httpd

### 5-1. ファイル一覧の取り方

| 項目 | 内容 |
| --- | --- |
| URL | `https://api.github.com/repos/apache/httpd-site/contents/content/security/json`(取得 2026-11-27T10:10:22・HTTP 200・`apache/contents_json_dir.json`)、別案 `…/git/trees/main:content/security/json`(10:11:49・`apache/git_tree_json_dir.json`) |
| 形式 | JSON。**291 件**、すべて `CVE-YYYY-NNNN.json`(2026 年分 47 件=検算済み)。各 blob の `sha` は両 API で一致 |
| spec との一致/食い違い | 一致(「GitHub API で一覧」)+補足 |

- どちらも 1 回の呼び出し。contents API は 1 ディレクトリ **1,000 件まで**(超えると打切り)、git trees API は `truncated` で打切りが分かる。**`truncated` が真なら失敗にする**検査を入れること。ページングは無い。
- **更新の検知**: ファイルごとの git blob `sha` が内容の版になる=「既存アドバイザリの更新」は `sha` の変化で検知でき、変わった物だけ raw で取れる。
- 実装では、この一覧の呼び出し(`api.github.com`)にだけ `GITHUB_TOKEN` を付ける(上の PHP の「実装(トークンの渡し方)」と同じ。本文の取得には付けぬ)。
- 本文: `https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/<CVE>.json`(API の回数に数えぬ)。全 291 件を 24 秒で取得(並列 4・失敗 0・計 1.3MB・最大 15KB)。repo に置いていた写し(全 291 件)は 2026-12-01 に木から外した〔公開の repo では履歴からも外した〕(「代表 10 件」は誤りだった。上の「repo の試験に入れた物」の節)。試験は作り物の 22 件(`tests/fixtures/synthetic/apache/`)を読む。公式サイトの生成スクリプト(`cvejsontohtml.py`・`vulnerabilities_{24,22}.sh`・`impact_levels.md`)は同 repo の物(repo の外に保存)。

### 5-2. JSON の形式 — **spec が実装時に確認とした所の答え(spec の記述と実物が違う)**

**新しい CVE の JSON は 4.0 形式ではなく CVE JSON 5.0/5.1(`dataType: "CVE_RECORD"`)。** spec 表の「CVE JSON(4.0 形式を確認)」は 2021 年の 1 件の確認で、今は混在している。全 291 件: 4.0=208(2022 年以前)・5.0=27・5.1=56。2023 年以降はすべて 5.x、**2026 年分 47 件は 5.0 が 5 件・5.1 が 42 件**。この節の数は 2026-11-27 の取得時の実物で数えた(その写しは今は repo に無い)。**4.0 と 5.x では欄の名が総入れ替え**:

| 意味 | 4.0(`data_version: "4.0"`) | 5.x(`dataVersion`) |
| --- | --- | --- |
| CVE ID | `CVE_data_meta.ID` | `cveMetadata.cveId` |
| 公開日 | `CVE_data_meta.DATE_PUBLIC` | **無し**(下記) |
| 題 | `CVE_data_meta.TITLE` | `containers.cna.title` |
| 深刻度 | `impact[0].other`(`important`・`low` 等) | `containers.cna.metrics[0].other.content.text`(`low`/`moderate`/`important`/`critical`) |
| 影響版 | `affects.vendor.vendor_data[].product.product_data[].version.version_data[]` | `containers.cna.affected[].versions[]`(`version`・`lessThan`/`lessThanOrEqual`・`status`・`versionType: semver`) |
| 修正版・公開日 | `timeline[]` の `"2.4.28 released"` | `containers.cna.timeline[]` の `{lang,time,value:"2.4.69 released"}` |
| 本文 | `description.description_data[].value` | `containers.cna.descriptions[].value` |
| 対処・回避策 | `work_around[]`・`solution[]`(10〜11 件のみ) | **無し**(2025〜26 の 57 件に欄 0 件) |

- **5.x に `datePublished`・`dateUpdated` が無い**(`cveMetadata` は `cveId`・`state`・`serial`・`assignerOrgId` のみ。2025〜26 の 57 件で確認)。**修正版と公開日は `timeline[]` の自由文 `"2.4.69 released"`(その `time`)からしか取れない**。公式サイト自身の生成スクリプトも同じ正規表現 `(released in )?(\d\.\d\.\d+(-\S+)?)( released)?` で取っている。→ 「必須の欄が欠けたら失敗」の対象は timeline の `released` 行。
- `cveMetadata.state` は全件 `PUBLISHED` だが `CNA_private.state` は `DRAFT`/`RESERVED` のままの物が多い(Apache 側の運用の印)=**状態では未公開を弾けぬ**。弾く根拠は「timeline に `x.y.z released` がある」こと(291 件すべてにある)。
- 揺れ: `lessThan`(2 件)と `lessThanOrEqual`(52 件)の混在、`CVE-2026-56449` は `version: 2.4.68` の単一版のみ。timeline の `value` の揺れ(`released`・`fixed in 2.4.x by r…`・`reported`・`Report`・`fixed` 等)、`lang` は `en`/`eng` 混在、**`never released`(`2.2.35-never released`・`time: "--"`)が 1 件(CVE-2017-9798)あり `time` が日付でない**。
- 試験が読む作り物(`tests/fixtures/synthetic/apache/cve_json/`・22 件)が持つ型: 4.0・5.0・5.1 の各形、`lessThan`・`lessThanOrEqual`・単一版、`CNA_private`/`cveMetadata` の state が `PUBLISHED` でない物(`RESERVED`)、`never released`(時刻が `--`)の行、`2.4.x released` の行が読めぬ型(`2.4.49 release`・`released in 2.4.54`)、`defaultStatus` が `unknown` の物、深刻度が `n/a` の物、公開日が食い違う物、`work_around` を持つ 4.0。実物の写しは repo に置かぬ(2026-12-01。実物は 2026-11-27T10:10:28〜10:10:52 に取った)。各ファイルの役目は `tests/fixtures/synthetic/apache/README.md`。

### 5-3. 2.4 系のみの扱い

- 291 件すべて `Apache HTTP Server` の 1 製品。timeline の修正版の系列: 2.4=183・2.2=69・2.0=68・1.3=33(1 件が複数系列に出る)。
- 公式の `vulnerabilities_24.sh` は `cvejsontohtml.py --version 2.4` で「timeline の `x.y.z released` の x.y.z が `2.4` で始まる物」を 2.4 の一覧とする。**この規則と同じに切れば公式の一覧と一致する**。1 CVE が 2.4 と 2.2 の両方に効く物(CVE-2017-9798)は 2.4 の行(`2.4.28 released`)で拾える。
- 2.2/2.0/1.3 の EOL の公式宣言は `httpd.apache.org`(許された口の外)で**未確認**。spec の「2.4 系のみ」の根拠は、公式サイトが 2.4 の一覧を別に作っていること。

### 5-4. #02 に向けて(nginx・Apache)

- nginx: 英文 1〜数文の事象の要約(中央値で数行)。「要確認」になりそうな所: (1) changes.xml への反映の遅れ(窓の長さは 1 時点の実測では測れぬ)、(2) `good="none"`、(3) `cve` 欄が無い item、(4) 1 change に複数 CVE(本文を共有)。
- Apache: 1〜3 文の説明(中央値 273 字・最大 802 字)・深刻度の語・影響版の範囲・修正版と公開日・CWE。取れない: 緩和策(5.x に欄なし)・CVSS 数値・設定の厳密な条件。「要確認」になりそうな所: (1) `lessThanOrEqual` が `2.4.68` で修正版が timeline にしか無い=版の突き合わせは文字の解析、(2) `version: "0"`(下限不明)、(3) `CNA_private.state` が `RESERVED`、(4) timeline に `released` が複数・別系列。
- 未確認: nginx の `advisory`(F5)の中身、Apache の 2.2/2.0 の EOL の公式宣言、`GITHUB_TOKEN` の実測(未認証のみ測定=docs の値のみ)。

## 6. 仕様との食い違いの有無

**spec が実装時に確認とした所の答えが spec の記述と違った所: 1 件。**

1. **Apache httpd の新しい CVE の JSON は 4.0 ではなく CVE JSON 5.0/5.1**(5-2 節)。2023 年以降は全件 5.x、4.0 と欄の名が総入れ替え、**5.x には `datePublished`/`dateUpdated` が無く修正版と公開日は `timeline` の自由文からのみ**。パーサーは両形式を持つ必要がある。**決め(決めた者=実装担当・理由=取りこぼさぬ側): 両形式を読む。**

**補足(仕様の本体は変えぬ)**:

2. nginx: stable(1.30 系)の変更履歴は `stable-1.30` ブランチだが、**mainline のみで直った CVE は stable に出ない**ので突き合わせは master を主に。`changes.xml` は外部 DTD と実体参照のため前処理が要る。アドバイザリ XML の `cve` は接頭辞なしで、無い item が 1 件。
3. PHP のサポート期間は HTML でなく JSON(`/releases/branches.php`)が取れる(仕様書は HTML か計算としていた)。
4. PHP のリリース JSON は `version=8` だけだと最新 1 件。複数件は `&max=N`(全件 `-1`)。`tags` は `["security"]`・`[]`・`[""]` の 3 通り。応答は 30 日のキャッシュで、クエリ文字列を足せば避けられる。
5. PHP の GHSA はリリースと「修正版 = `patched_versions`」で結ぶ。書式の揺れ(null・空・空白・カンマ・8 通りの範囲)と、`tags` が `[""]` のリリースに結ぶ GHSA が 1 件ある(**「`tags: security` のみ」を引き金にすると取りこぼす例**。引き金の決めは 1-2 節の「実装の決め」)。
6. Node.js の脆弱性 DB は連番キーのオブジェクトで、公開日・リリースの版が無い(新着は連番の差分、リリースの結び付けは `ref` の末尾と `patched`)。
