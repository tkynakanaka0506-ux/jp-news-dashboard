# 重要ニュース × 影響銘柄サイト

日本株に影響しうる重要ニュースを自動収集し、各ニュースで「どの銘柄に影響が出うるか」を
表示する静的サイト。GitHub Actions が定期生成し、GitHub Pages で公開している。

公開URL: https://tkynakanaka0506-ux.github.io/jp-news-dashboard/

## コマンド

ローカル作業は `dev.py` を使う。出力は `preview.html` / `preview.news.json` のみで、
公開される `index.html` / `news.json` は GitHub Actions だけが生成する（ローカルから上書きしない）。

```bash
python3 dev.py serve --watch   # プレビュー＋保存のたび自動再生成・自動リロード
python3 dev.py sample          # サンプルデータで生成（ネット接続不要）
python3 dev.py build           # 実ニュースを取得して生成（--llm でAI補強）
python3 dev.py check           # stocks.json / rules.json の整合性チェック
python3 dev.py test            # テスト（tests/ 配下すべて）
python3 dev.py monitor         # 萌芽シグナルの監視レポート（本番実データ、読み取り専用）
```

**JSONデータを変えたら `dev.py check`、ロジックを変えたら `dev.py test` を必ず通してから終わる。**

## 構成

```
build_news_site.py   生成本体（Actionsが実行）
dev.py               ローカル開発コマンド
newssite/
  config.py            収集フィード(FEEDS)・定数
  rss.py               Google ニュースRSS取得・同じ話題の重複統合
  stocks.py            銘柄マスタの読み込み・検索
  impact.py            重要度/カテゴリ/影響銘柄のルール判定
  llm.py               Gemini/Groq 補強（任意）
  analyze.py           news.json の組み立て
  policy_lifecycle.py  政策の続報系列にpolicy_event_idを割り当て、ライフサイクル
                        状態(NEW/UPDATE/MATURED/CLOSED)を管理
  theme_trends.py      萌芽シグナル検知。テーマごとに8種類のシグナル
                        (政府一次情報/政策検討段階/研究開発/特許/設備投資/
                        海外の動き/関連企業発表/複数媒体報道)を記録する。
                        独立性の判定単位は「情報源(item['source'])の異なり
                        数」(記事数や記事内の観点数ではない。同じ省庁が
                        2回発表しても情報源は1つ)。情報源の種類も
                        政府(日本/海外)・企業・研究機関・国際機関・複数
                        メディアの6区分で可視化する。地域は「発信元」
                        (機関名から確度高く判定できる場合のみ)と「関連
                        する地域」(単なる国名の言及)を区別し、確信が
                        持てない場合は不明のままにする(推測で埋めない)。
                        milestones(各情報源種別を最初に観測した日)は
                        eventsの90日減衰とは別に永久保存し、テーマの
                        成長履歴を後から辿れるようにする
                        （「重要になる」と予言はしない、観測事実の開示のみ）
  theme_trend_history.py 萌芽シグナルの日次スナップショット記録（判定は追加せず、
                        analyze.build()から1日1テーマ1行だけ追記。dev.py monitorの
                        監視材料であり、将来の「Emerging Theme Backtest」
                        （初検知後7/14/30/90日の実際の結果を追跡する基盤）の
                        材料でもある）
  theme_trend_monitor.py 萌芽シグナルの監視レポート（dev.py monitorが呼ぶ。読み取り
                        専用でCIの自動テストゲートには含めない）。新興/要監視の
                        件数・情報源種別・地域に加え、同一ニュースの転載が別
                        情報源として重複カウントされていないかの監査(rss.pyの
                        既存の同一トピック判定を流用)、first_seen/milestonesが
                        意図せず巻き戻っていないかの監査(theme_trend_history.jsonl
                        の時系列比較)を行う
  catalyst_export.py   他プロジェクト(jp-stock-dashboard)へのシグナル書き出し
  backtest.py          政策材料シグナルのバックテスト基盤（記録のみ）
  rule_scorecard.py    ルール(rules.json)ごとの的中率スコアカード
  statefile.py         状態ファイルの読み書き。「無い」と「壊れている」を区別し、
                        壊れていれば例外で止める（空とみなして上書きしない）。
                        書き込みは一時ファイル経由。状態ファイルは必ずこれを使う
  timer.py             外部タイマーの合図を受け、更新が必要かを決める（timer.ymlが使う）
  stock_watch.py       株ダッシュボードが平日の夜9時まで更新されなければ、timer.ymlがIssueを作って
                        メールで知らせる（更新が戻ると自動で閉じる）
  ops_status.py        取得結果から更新の成否を判定（updated/partial/no_news/
                        unavailable と ok/warn/bad）し、status.jsonの中身を作る
  infra_monitor.py     稼働状況のレポート（dev.py monitorが呼ぶ）
  verification_status.py 萌芽テーマ検証の進み具合の表示
  render.py            HTML生成（JSもこの中。最初の画面の動きはHERO_JS）
  style.css            CSS（render.pyが読み込んでページに埋め込む）
  motion.js            ページ全体の動き（render.pyが埋め込む。外部の部品は使わない）。
                        指数や騰落率の数字は動かさない（途中の値を本当の値と
                        見間違えるため）。数え上げるのは件数だけ
  sample.py            ネット接続なしの表示確認用データ（build_news()に委譲、判定ロジックを複製しない）
  data/stocks.json     銘柄マスタ
  data/rules.json      ニュース→影響銘柄のルール
assets/                最初の画面の背景(hero-*.webp=完成状態、hero-*-lights.webp=照明シート)
design/                背景画像の作り方(Blender)。ページの生成では使わない
tests/                 test_pipeline.py 他、機能ごとに分割
```

## 開示レーダー(試作)

EDINETの書類を4分類(大株主の動き・自社株買い・重要な出来事・決算の数字)で見せる、ニュースとは別のサイト。
公開URL: https://tkynakanaka0506-ux.github.io/jp-news-dashboard/radar/

```
disclosure/edinet.py         一覧と中身(CSV)の取得・読み取り。株価は扱わない
disclosure/extract.py        文章や表から、自社株買いの金額・株数と、出来事の種類・要約を抜き出す。
                             読み方を変えたら edinet.py の READING を上げる(取り込み済みの書類も読み直す)
                             訂正書類の「いつの書類の、どこを直したか」は read_fix。CSVに無いので本文のHTML(type=1)から読む。読み方の版は FIXES
disclosure/build.py          radar/data.json の更新(直近14日分)。--due で更新が必要かを判断
disclosure/archive.py        取り込んだ書類を、消さずに disclosure/archive/年-月/日付.jsonl へ残す(1年で約20MBの見込み)。
                             会社別の推移の材料。中のファイルは手で編集・削除しない
disclosure/history.py        会社ごとの履歴 radar/history/証券コード.json を作る(会社別ページが読む)。archiveと直近の書類から、いつでも作り直せる。
                             大株主の比率は提出日ではなく比率が変わった日(detail.on)で並べ、株主は名前でなく番号(by)で追う。
                             訂正(fix.id)は元の値と置き換え、取り下げは除く
disclosure/feeds.py          新着のRSS radar/rss/ を作る(会社別=証券コード.xml、全社=all.xml、4分類)。届いたRSSは後から直せないので、
                             読めていない書類(wait)は入れない。guidは書類番号のまま変えない(変えると全員に二重に届く)。
                             作った時刻は書かない(毎時間すべてのファイルが変わるため)
disclosure/backfill.py       過去1年分の大株主の書類をarchiveに足す(backfill.yml。手動で起動)。止まっても、もう一度動かせば続きから。
                             進み具合は archive/backfill.json。radar/には書かない(1時間ごとの更新とぶつからないため)
disclosure/watch.py          平日の更新時間に3時間続けて届かないとき、timer.ymlがIssueを1件だけ作ってメールで知らせる
disclosure/verify.py         抜き出した値を元の書類のPDFと突き合わせる(PRで自動実行)。読み方を変えたら結果を必ず見る。
                             訂正書類はPDFに直した箇所しか載らないため、対象から外している
radar/index.html             画面(計器盤の見た目)。手で編集する。data.json を読んで表示するだけ。
                             主役は中央の計器1つ。色は水色が基本で、琥珀=注意、赤=プラス・緑=マイナス(利用者の希望。動作状態だけは緑=正常・赤=停止)
                             (分類は色で分けない)。背景は黒が主役(ごく薄い点の格子)で、光は計器の周りのオーラに集める
                             飾りの文法は2つだけ。①線と四角(.mark/.tag)=途中で切れた1pxの線、端の4pxの光る四角、英字の帯。題名と見出し
                             ②六角の板(.hex)=左右を45度に落とし、光るのは左右の<>だけ。押せるもの。角丸の箱は使わない
                             一覧と上の数字のパネルの枠だけは augmented-ui(同梱。利用者の了承済み。ほかの部品は増やさない)
                             数え上げるのは件数だけ。会社名・金額・要約は出たあと動かさない
                             会社別の画面は同じファイルの中(#c/証券コード。RSSからは #c/証券コード/書類番号 で来て、その書類を開く。この形は変えない)。お気に入りはブラウザの中(localStorage)だけに保存し、外へ送らない
                             スマホ用の指定で section や .stat を丸ごと隠さない(会社別の画面まで消える)。main> や .gauge を付けて範囲を絞る
radar/core*.webp             中央の計器・オーラの絵。design/radar_*.py で描いたもの(作り方は design/README.md)
                             オーラはCSSのぼかしで作らない(作り物に見える)。光の計算で描いた画像を使う
                             動くオーラ(breathe)は、その画像の光をWebGLで締め、明るい所が不規則に生まれて広がり消えるだけ。一定の速さで回さない(「回ってるだけ」と言われた)。もやを流さない(「湯気すぎる」と言われた)、広げすぎない(黒が主役)。使えない端末・動きを減らす設定では画像のまま、見えない間は止める
                             書体は 和文=Zen Kaku Gothic New、数字=Rajdhani、英字の札=Orbitron。太さは700まで(700は題名・見出し・会社名だけ)
                             題名は1つのロゴ塊(.title: 照準のSVG・技術ラベル・IBM Plex Sans JP 700の文字・ティールの帯・途切れた線と四角)。
                             文字をぼかして光らせない・囲わない・虹色にしない・動くのは開いたとき約0.6秒だけ。高さは固定(下の配置を動かさない)
radar/data.json, radar/history/, radar/rss/  自動生成(手で編集しない)。書き込むのは radar.yml だけ
.github/workflows/radar.yml  取得と公開。timer.yml の radar ジョブが平日の日中、約1時間おきに起動する
```

テストは`tests/test_radar.py`・`tests/test_feeds.py`・`tests/test_backfill.py`と、画面を本物のChromeで動かす`tests/test_radar_browser.py`(操作の中身は`tests/radar_harness.html`)。
画面(`radar/index.html`)に機能を足したり不具合を直したりしたら、必ず`radar_harness.html`に操作の確認を足す(文字の一致だけで済ませない)。
前回読めた項目が1割を超えて消えると`build.py`の`losses`が公開を止める。わざと変えたときだけ、radar.ymlを手動で`accept`を付けて動かす。
出典(EDINET)と加工した旨の表記を消さない。

## 編集する場所

| やりたいこと | ファイル |
| --- | --- |
| 銘柄を増やす・テーマタグを変える | `newssite/data/stocks.json` |
| ニュース→銘柄の関係、重要度キーワード | `newssite/data/rules.json` |
| 集めるニュースの種類 | `newssite/config.py` の `FEEDS` |
| 見た目（配色・レイアウト） | `newssite/style.css` |
| 最初の画面の動き（速さ・順番） | `newssite/render.py` の `HERO_TIMELINE_JS` |
| スクロールや操作への動き（速さ） | `newssite/motion.js` の `T` |
| ページ構成・文言 | `newssite/render.py` の `build_html` |
| AIへの指示文 | `newssite/llm.py` の `PROMPT_HEADER` |

`stocks.json` の `themes` と `rules.json` の `impacts[].themes` は同じタグ語彙。
新しいタグを使うときは両方に入れる（`dev.py check` とテストが不整合を検出する）。

## 体制: 完全無人の自動push（ユーザー承認済み・2026-09-20）

GitHub Actions (`update.yml`) が定期実行され、以下の順でチェックしてから
**人の確認無しで直接 `index.html`/`news.json` をpush**する。

1. `python3 -m py_compile` で対象.pyファイル全部の構文チェック
2. `python3 -m unittest discover -s tests`（回帰テスト、失敗したらジョブごと失敗しpush省略）
3. Java（`data.json`の市況）→ `build_news_site.py` 本体実行 → 旧ダッシュボードの分析・HTML・LINE通知
   （Javaと旧ダッシュボードは失敗してもニュースの更新を止めない。失敗時は前回のファイルを残す）
4. 差分があればPush(通常のpush。forceは使わない)

実行は常に1本ずつで、`ref: main`により**開始時点の最新のmain**から始まる。
実行中に状態ファイル(`PERSISTENT_STATE_FILES`)がmain側で変わった場合は、
上書きせずジョブを失敗させる。どれか1つでも外すと履歴が無言で巻き戻る
(`tests/test_update_workflow.py`が実際にgitを動かして検査している)。

### 取得スケジュール(実際の挙動・2026-09-21実測)

`.github/workflows/update.yml`の`schedule:`が意図している頻度:

| 時間帯(JST) | 頻度 | cron(UTC) |
| --- | --- | --- |
| 8:07〜15:37(日本市場時間帯、morning) | 30分おき | `7,37 23,0-6 * * *` |
| 16:07〜翌6:07(それ以外、evening) | 2時間おき | `7 7,9,11,13,15,17,19,21 * * *` |

**ただし、GitHub Actionsの`schedule`トリガーは公式にも「高負荷時に遅延・ドロップ
されうる」と明記されている既知の制約があり、このリポジトリでは実際にかなり
深刻な影響が出ている。** 2026-09-21、ユーザー報告「更新が止まっている気がする」
の調査で、直近3.5日分(2026-09-17〜20)の実行間隔を計測したところ:

- 想定の間隔(30分/2時間)に対し、実測は**26分〜462分(7.7時間)**とばらつく
- 想定トリガー数に対し、実際に発火したのは**約35%のみ**(残り約65%は
  GitHub側で未発火。実行された分は全て成功しており、コード側の問題ではない)

**再発防止1: 外部タイマーで補う(パソコンの電源に関係なく動く)。** cron-job.orgが30分おきに
`timer.yml`へ合図を送り、`newssite/timer.py`が必要と判断したときだけ`update.yml`を起動する。
設定のしかたは`docs/TIMER.md`。

**再発防止2: 利用者のWindowsの見張り役で補う(Macは2026-12-26に廃止。戻さない)。**
`jp-stock-dashboard`の`windows/setup.ps1`が、タスク`\StockDashboard\NewsWatchdog`を登録する。
30分おきに本番の`news.json`の`generated_iso`を見て、予定より遅れていれば`update.yml`を手動起動する
(基準は同リポジトリの`news_watchdog.mjs`)。ワークフローYAMLのcronを変えてもGitHub側の
未発火は解決しない。パソコンの電源が切れている間は補えない。

```powershell
Get-ScheduledTask -TaskPath '\StockDashboard\'                                        # 登録の確認
Get-Content "$env:LOCALAPPDATA\stock-dashboard\logs\jp-news-watchdog.log" -Tail 20    # 動作の記録
```

`watchdog_check.sh`は廃止したMac用。経緯の記録として残しているだけで、使わない。

**このリポジトリでは、上記の自動テストゲートだけが「壊れたコードを本番に出さない」
唯一の防波堤。** そのため：

- **バグを直したら、そのたびに必ず `tests/` へ回帰テストを追加すること。**
  ユーザーから「再発防止して」と毎回言われなくても、これはデフォルトの作業手順にする。
  テストを足さない修正は、次に同じバグが再発しても誰も気づけない（pushが自動で
  進んでしまうため）。jp-stock-dashboard（`sync_and_push.sh`）でも同じ運用にしている。
- モバイルUI（`render.py`内の`mobile_app_html`や埋め込みJS）のように、生成HTML
  文字列の中に埋め込まれたクライアントJSは、DOM環境の無いPythonのunittestでは
  実際には実行されない。この手のコードの回帰テストは、生成したHTML文字列や
  `render.py`自身のソーステキストに対して、期待するパターンが含まれる/
  含まれないことを文字列一致・正規表現で確認する形になる。

## 守ること

- **依存を増やさない**: Python標準ライブラリのみ（`pip install` 不要を維持）。
  フレームワーク・npmパッケージ・ビルドツールは入れない。
- **APIキー無しでも動く**: 生成AI（`newssite/llm.py`）は補強にすぎない。キーが無い/失敗しても
  ルール判定だけでページが完成する状態を壊さない。
- **ネットワーク失敗で落とさない**: RSS取得やAPI呼び出しの失敗はログに残して処理を続ける。
  取得できなかったときは前回値を使わず空表示にする（古い情報で判断させない）。
- **取得失敗を隠さない**: `rss.fetch()`は失敗をNone、該当なしを空リストで返す。この2つを
  混同しない。失敗した情報源は`news.json`・`status.json`・画面の帯に出す。
- **断定表現を書かない**: 表示文・プロンプトとも「必ず上がる」等の確約表現は使わず、
  「〜の可能性がある」「〜が意識されやすい」に留める。投資助言にしない。
- **数字を創作しない**: 見出しに無い株価・業績数値をコードやプロンプトで作らない。
- **「重要になる」と予言しない**: 萌芽シグナル(theme_trends.py)は、観測できた
  独立したシグナルの種類・件数を事実として提示するだけにする。統計的な
  伸び率などから「今後大きくなる」と予測する設計にはしない(ユーザー方針
  2026-09-20)。
- **生成物を手で編集しない**: `index.html` / `news.json` / `preview.html` は自動生成物。
  直すのは生成元のコード。
- **日をまたいで状態を持つファイルはCIでも永続化する**: `.github/workflows/
  update.yml`の「差分があればPush」ステップは、`PERSISTENT_STATE_FILES`
  (状態)と`GENERATED_FILES`(生成物)の配列2つを1箇所で定義し、
  `git reset --hard`の前後で退避・復元・`git add`をループで一括処理する形に
  一元化してある。**新しいレジストリ/履歴ファイルを追加するときは、
  `PERSISTENT_STATE_FILES`配列に1行足すだけでよい**(cp/mv/git addを個別に
  書き足す必要はない・書いてはいけない)。
  実測バグ2026-09-20: 最初はpolicy_event_registry.jsonが一度もコミットされて
  おらず「続報」判定が本番で機能していなかった。個別ファイル名を並べる方式の
  まま気づかずbacktest_events.jsonl・policy_catalyst_signals.jsonも同じ穴に
  落ちていたため、二度目の再発を機に一元化した。
  `tests/test_pipeline.py`の`CIConfigTest.test_every_runtime_data_file_is_registered_for_persistence`
  が、`newssite/data/`配下に新しい`.json`/`.jsonl`を置いたのに配列へ追加し
  忘れた場合に機械的に検出する(人間が編集するマスタデータは
  `HUMAN_EDITED_DATA_FILES`へ追加)。

## 旧ダッシュボード

`render_dashboard.py` / `news_analyzer.py` / `notify_line.py` / `src/main/java/Main.java` は
旧デイトレードダッシュボード（`dashboard.html`）用。市況ヘッダーの指数は `data.json` 経由で
ニュースサイトも使っているため消さずに残している。
