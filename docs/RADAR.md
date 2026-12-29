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

## まだ粗いところ

- 自社株買いは、表の文字列から読み取っている。書き方が変わった書類は「読み取れませんでした」と出る
- 出来事の要約は、書類の言葉を決まった形で抜き出したもの(AIは使わない)。長い文は途中で切れる

## 読み取り方を変えたとき

`disclosure/edinet.py`の`READING`の数字を1つ上げる。取り込み済みの書類も、次の更新から順に読み直される
(1回に600件まで。約9分)。
- 上場していない会社や投資信託は載せない
