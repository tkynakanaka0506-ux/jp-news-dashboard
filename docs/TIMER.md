# 外部タイマーの設定

パソコンの電源に関係なく、ニュースを予定どおり更新するための設定。最初に1回だけ行う。

しくみ: cron-job.orgが30分おきに合図 → `timer.yml`が必要かを判断 → 必要なら`update.yml`を起動。
間隔は、平日8:00〜15:45が約30分、それ以外が約2時間。変えたいときは`newssite/timer.py`を直す(cron-job.org側は触らない)。

## 1. GitHubの鍵を作る

<https://github.com/settings/personal-access-tokens/new> を開き、次のとおりにする。

| 項目 | 入れるもの |
| --- | --- |
| Token name | `news-timer` |
| Expiration | 1年以内の日付(切れると合図が届かなくなる) |
| Repository access | Only select repositories → `jp-news-dashboard`だけ |
| Permissions → Repository permissions | `Actions`を **Read and write**。他は増やさない(`Metadata: Read-only`は自動で付く) |

「Generate token」を押し、`github_pat_`で始まる文字を写す。一度しか表示されない。
**チャット・メール・リポジトリには貼らない。** 貼る先はcron-job.orgの設定だけ。

## 2. cron-job.orgに登録する

<https://cron-job.org/> でアカウントを作り、新しいジョブを作る。

| 項目 | 入れるもの |
| --- | --- |
| Title | `news-timer` |
| URL | `https://api.github.com/repos/tkynakanaka0506-ux/jp-news-dashboard/actions/workflows/timer.yml/dispatches` |
| 実行間隔 | 30分おき。選べるなら毎時2分と32分(混みやすい0分を避ける) |
| 失敗時の通知 | オン |
| Request method | `POST` |
| Request body | `{"ref":"main"}` |

Headersに次の3つを足す。

| Key | Value |
| --- | --- |
| `Authorization` | `Bearer ` の後に鍵(間に半角の空白を1つ) |
| `Accept` | `application/vnd.github+json` |
| `Content-Type` | `application/json` |

## 3. 確かめる

ジョブのテスト実行で、結果が`204`(または`200`)なら成功。
<https://github.com/tkynakanaka0506-ux/jp-news-dashboard/actions/workflows/timer.yml> に実行が増える。

| 結果 | 原因 |
| --- | --- |
| 401 | 鍵の写し間違い、期限切れ、`Bearer `の抜け |
| 403 | 鍵の`Actions`が Read and write になっていない、または鍵の対象に`jp-news-dashboard`が入っていない。<https://github.com/settings/personal-access-tokens> で直す(鍵の文字は変わらないので、貼り直しは不要) |
| 404 | Request methodが`GET`のまま、またはURLの間違い |
| 400・422 | Request bodyの間違い |

## やめるとき

cron-job.orgのジョブを止め、<https://github.com/settings/personal-access-tokens> で`news-timer`を削除する。
鍵が漏れたと思ったときも、まずこの画面で削除する。
