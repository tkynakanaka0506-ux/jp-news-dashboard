# 13 運用マニュアル（暫定版）

**現在の仕組みで使える手順だけを載せている。** 自動復旧と3段階の監視は未実装で、段階3の完了後に書き直す。

## 更新が止まっているとき

1. サイトの「生成時刻」を見る。記事の「○分前」は生成時の固定文字なので、判断に使わない。
2. 実行中の更新がないかを[Actions](https://github.com/tkynakanaka0506-ux/jp-news-dashboard/actions)で確認する。
3. 実行中のものが**なければ**、手動で起動する。

```bash
gh run list --repo tkynakanaka0506-ux/jp-news-dashboard --workflow update.yml --limit 5
gh workflow run update.yml --repo tkynakanaka0506-ux/jp-news-dashboard -f mode=morning   # 午前。午後以降は evening
```

本番にはまだ二重実行の対策がない。**実行中に重ねて起動すると、履歴が消えることがある。** 古い実行の「Re-run」も同じ理由で使わない。

## Macのwatchdogの確認

```bash
launchctl list | grep news-watchdog
tail -n 50 ~/Library/Logs/jp-news-watchdog.log
gh auth status
```

| 結果 | 考えられる状態 |
| --- | --- |
| 1行目が何も出ない | 登録されていない |
| ログの日付が古い | 起動していない（スリープ、登録解除など） |
| ログに起動失敗が並ぶ | `gh` の認証切れなど |

## 状態ファイルを直すとき

実行中の更新が、手で直した内容を元に戻すことがある。Actionsで実行中のものがないことを確認してからpushする。

消えたデータはgitの履歴から取り出せる。

```bash
git log --oneline -- newssite/data/backtest_events.jsonl
git show <コミット>:newssite/data/backtest_events.jsonl > /tmp/restored.jsonl
```
