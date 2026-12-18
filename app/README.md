# 推し活ひろば（本番アプリ）の動かし方

FastAPI + htmx + MySQL で動くミニSNS。SQLは正解例のテーブル名・列名で書いているため、DB担当の `db/schema.sql` で作ったデータベースで動く。

## 必要なもの

- Python 3.10以降
- MySQL 8.0.16以降（起動しておく）
- インターネット接続（画面のCSSとhtmxをCDNから読み込む）

```bash
pip install fastapi uvicorn jinja2 python-multipart pymysql
```

## 1. テーブルを作り、デモデータを入れる

`oshikatsu` データベースを作り直し、デモデータ（ユーザー8人、推し7人、投稿28件など）を入れる。MySQL Workbenchで2つのSQLファイルを開いて実行してもよい。

```bash
mysql -u root -p < ../db/schema.sql
mysql -u root -p < ../db/demo_data.sql
```

`schema.sql` は既存のテーブルを削除してから作り直す。投稿日時は実行時刻からの相対時間で入るため、授業の直前に実行すると「10分前」「2時間前」のような表示になり、トレンドにも表示される。

## 2. 起動する

```bash
python main.py
```

起動するとMySQLの接続情報を順に聞かれる。[ ] 内は Enter だけ押したときの値で、パスワードは入力しても画面に表示されない。

```text
MySQLの接続情報を入力してください（[ ]内は Enter だけ押したときの値）
ホスト [localhost]:
ユーザー [root]:
パスワード（入力は表示されません）:
データベース [oshikatsu]:
接続できました。ブラウザで http://127.0.0.1:8000 を開いてください（終了は Ctrl+C）
```

接続できなかった場合は理由を表示して、もう一度聞き直す。接続できたらブラウザで http://127.0.0.1:8000 を開き、ユーザーを選んでログインする。ログインはユーザーを選ぶだけの授業用の簡易版で、パスワード認証は行わない。

`uvicorn main:app` で直接起動すると接続情報を入力する場面がないため、画面に「python main.py で起動してください」と表示される。`main.py` を書き換えたときは、Ctrl+C で止めてから起動し直す。

## ファイル構成

| ファイル | 内容 |
|---|---|
| `main.py` | URLごとの処理とSQL |
| `templates/base.html` | 全画面共通の枠（メニュー、CSS） |
| `templates/_macros.html` | 投稿カード、いいねボタン、フォローボタンなどの部品。htmxの部分更新ではこの部品だけを返す |
| `templates/login.html` | S-01 ログイン・新規登録 |
| `templates/timeline.html` | S-02 ホーム |
| `templates/post.html` | S-03 投稿詳細 |
| `templates/profile.html` | S-04 プロフィール |
| `templates/oshis.html` | S-05 推し一覧 |
| `templates/oshi.html` | S-06 推しページ |
| `templates/explore.html` | S-07 見つける |
| `templates/notifications.html` | S-08 通知 |

## htmxを使っている箇所

| 操作 | 送信先 | 画面の更新 |
|---|---|---|
| いいね | `POST /posts/{id}/like` | いいねボタンだけを差し替える |
| 投稿の削除 | `DELETE /posts/{id}` | 投稿カードを消す |
| フォロー | `POST /users/{handle}/follow` | フォローボタンと人数の枠を差し替える |
| 推し登録・最推し | `POST /oshis/{id}/toggle`、`/main` | 推し歴とボタンの枠を差し替える |
| 投稿・返信 | `POST /posts` | 画面の本体（`#main`）を差し替える |
| 検索 | `GET /explore?q=...` | 入力のたびに検索結果（`#results`）だけを差し替える |
| 推しの名前入力 | `GET /oshis/suggest?oshi_name=...` | 入力のたびに入力欄の下の候補欄だけを差し替える |
