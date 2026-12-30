# 開示レーダー(試作)

- いま見られるURL: https://tkynakanaka0506-ux.github.io/jp-news-dashboard/radar/
- 更新: 平日9時半ごろ〜18時ごろ、約1時間おき。外部タイマー(docs/TIMER.md)の合図で動く。パソコンは不要
- すぐ更新する: GitHubのActions →「Disclosure radar」→「Run workflow」

## Cloudflare Pagesにつなぐ(利用者がブラウザで1回だけ行う)

1. https://dash.cloudflare.com/sign-up で無料の登録をする
2. 「Workers & Pages」→「Create application」→「Pages」→「Connect to Git」
3. GitHubで許可する。「Only select repositories」で`jp-news-dashboard`だけを選ぶ
4. 次のとおりに入れて「Save and Deploy」
   - Project name: `kaiji-radar`(URLの一部になる)
   - Production branch: `main`
   - Framework preset: `None`
   - Build command: 空のまま
   - Build output directory: `radar`
5. できた`https://….pages.dev`を開く
6. 「Settings」→「Build」→「Build watch paths」のIncludeを`radar/*`にする。
   ニュースの更新のたびに作り直されるのを防ぎ、無料の回数を使い切らないようにするため

パスワードやキーをどこかに貼る作業はない。以後、データが更新されるたびに自動で反映される。

## 止まったとき

平日の更新時間(9:20〜18:10)に3時間続けて更新が届かないと、GitHubからメールが1通届く。
1回だけの失敗、夜、土日では届かない。更新が戻ると自動で閉じる(閉じたことを知らせるメールが届くことがある)。

## 過去の記録

`disclosure/archive/`に、日ごとに消さずに残している。一覧には直近2週間分(自社株買いは5週間分)、会社別ページには残した分のすべてが出る。
会社別ページの「大株主の比率の推移」は、比率が変わった日で並べる。記録は2026年12月16日から。

大株主の書類だけは、過去1年分をあとから足せる: Actions →「Past disclosures」→「Run workflow」。約5時間かかる。
途中で止まっても壊れず、もう一度動かせば続きから始まる(進み具合は`disclosure/archive/backfill.json`)。

## 新着のRSS

画面の「新着を受け取る」を押すと、URLと登録のしかたが出る。場所は `radar/rss/`。

- `証券コード.xml`: その会社の新しい書類20件
- `all.xml`: 全社。`holders.xml`・`buybacks.xml`・`events.xml`・`results.xml`: 分類ごと(全社)。どれも、書類が出た直近2日分をすべて(少ない分類は30件まで)

中身を読み終えた書類だけを載せる。取り下げは数字を出さず、訂正は【訂正】と付ける。
サイトのURLを変えると、登録した人のRSSは届かなくなる(登録し直しが必要)。

## 公開が止まり「まとめて消えた」と出たとき

前回読めていた数字が1割を超えて消えると、間違ったデータを出さないように公開を止める(前回の画面が残る)。
Actionsの記録に、消えた項目と書類の番号が出る。わざと変えた場合だけ、「Run workflow」で`accept`にチェックを入れて動かす。

## まだ粗いところ

- 自社株買いは、表の文字列から読み取っている。書き方が変わった書類は「読み取れませんでした」と出る
- 出来事の要約は、書類の言葉を決まった形で抜き出したもの(AIは使わない)。長すぎる文(140字超)は読点の所で切る
- 訂正書類は、書類の「訂正事項」にある欄の名前だけを出す。元の数字がいくつからいくつに変わったかは出していない
- お気に入りは、登録したブラウザの中だけに残る(パソコンとスマホは別々。履歴やサイトデータを消すと消える)
- PDFだけで提出する会社(外国会社など)の書類は読み取れない。画面では書類を見るよう案内する
- 上場していない会社や投資信託は載せない

## 読み取り方を変えたとき

`disclosure/edinet.py`の`READING`の数字を1つ上げる。取り込み済みの書類も、次の更新から順に読み直される
(1回に600件まで。約9分)。
