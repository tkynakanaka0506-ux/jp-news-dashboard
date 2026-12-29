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

- 自社株買いは、買った株数と金額をまだ読み取っていない(どの会社がいつ報告したかだけ)
- 出来事の分類は、理由の文の言葉と一部の公式の項目名による簡易な判定
- 上場していない会社や投資信託は載せない
