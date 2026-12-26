# 10 スキル・プラグイン

## 指定サイト

4サイトは**すべて通信制限で読めなかった**（内容は未確認）。以下は公開リポジトリと導入済みファイルに基づく。

## 採否

| 候補 | 判断 | 理由 |
| --- | --- | --- |
| Superpowers 7.1.0 | 継続 | 導入済み。起動時のHookのみ、外部通信なし |
| security-guidance 2.0.27 | 継続 | 導入済み。認証情報があると差分を外部のAIへ送る設計だが、この環境では動いていない |
| **zizmor / actionlint** | **採用候補** | ワークフロー検査。使い捨て環境で実行済み |
| Matt Pocock Skills | 見送り | Superpowersと大きく重複 |
| Everything Claude Code | 不採用 | 常時動くHookが31件、エージェント72、スキル329と過大 |
| Karpathy Guidelines | 不採用 | 既存の方針と重複。本人・Anthropicの公式ではないとされる |
| Anthropic公式Skills | 追加不要 | 必要なものは利用可能 |
| 汎用DevOps、Python、データ品質系 | 見送り | 対象外の内容が多いか、python実行に干渉する |

新しいプラグインは導入していない。

## 今回使ったもの

- `superpowers:dispatching-parallel-agents`: 8担当の並列監査
- `superpowers:systematic-debugging`: 原因の特定を修正より先に行う
- `superpowers:requesting-code-review`: PR #2の独立レビュー
- `superpowers:verification-before-completion`、`test-driven-development`: テスト監査の基準
- zizmor（19件、high 6件）、actionlint（指摘なし）

`/go` コマンドはこの環境に存在しない。

## プロジェクト専用スキル案（未作成）

| 候補 | 判断 |
| --- | --- |
| `system-health-audit` | 作る。`github-actions-audit` を含める |
| `data-quality-audit` | 作る |
| `jp-news-analysis-audit` | 作る。実例の正誤表を使う |
| `operational-recovery` | 作る。13の手順を元にする |
| `regression-test-enforcement` | 作らない。TDDスキルとCLAUDE.mdに重複 |
| `deployment-safety-check` | 作らない。既存の `/ship` を拡張する |

監視と修正の内容が決まってから作る。先に作ると手順がすぐ古くなる。
