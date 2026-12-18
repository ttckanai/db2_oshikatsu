# 推し活ひろば　正解例：ER図

![](ER図.png){width=16cm}

正解例DDLの `user_oshis.main_user_id`（最推しを1人に制限するための生成列）は、業務上の属性ではないためER図には含めていない。

Mermaid記法の原本（Mermaid対応のエディタやGitHubで表示・編集できる）：

```mermaid
erDiagram
    users ||--o{ posts : "投稿する"
    users ||--o{ oshis : "登録する"
    users ||--o{ user_oshis : "推す"
    oshis ||--o{ user_oshis : "推される"
    oshis |o--o{ posts : "推しタグ"
    posts |o--o{ posts : "返信"
    users ||--o{ follows : "フォローする"
    users ||--o{ follows : "フォローされる"
    users ||--o{ likes : "いいねする"
    posts ||--o{ likes : "いいねされる"
    posts ||--o{ post_hashtags : "タグ付け"
    hashtags ||--o{ post_hashtags : "使われる"

    users {
        INT user_id PK
        VARCHAR(20) handle UK "NOT NULL"
        VARCHAR(30) display_name "NOT NULL"
        VARCHAR(160) bio
        DATETIME created_at "NOT NULL"
    }
    oshis {
        INT oshi_id PK
        VARCHAR(50) name UK "NOT NULL"
        VARCHAR(20) category "NOT NULL"
        VARCHAR(50) group_name
        CHAR(7) color "NOT NULL"
        VARCHAR(200) description
        INT created_by FK "NOT NULL"
        DATETIME created_at "NOT NULL"
    }
    user_oshis {
        INT user_id PK,FK
        INT oshi_id PK,FK
        DATE since "NOT NULL"
        BOOLEAN is_main "NOT NULL"
    }
    posts {
        INT post_id PK
        INT user_id FK "NOT NULL"
        VARCHAR(280) body "NOT NULL"
        INT oshi_id FK
        INT reply_to_post_id FK
        DATETIME created_at "NOT NULL"
    }
    follows {
        INT follower_id PK,FK
        INT followee_id PK,FK
        DATETIME created_at "NOT NULL"
    }
    likes {
        INT user_id PK,FK
        INT post_id PK,FK
        DATETIME created_at "NOT NULL"
    }
    hashtags {
        INT hashtag_id PK
        VARCHAR(50) name UK "NOT NULL"
    }
    post_hashtags {
        INT post_id PK,FK
        INT hashtag_id PK,FK
    }
```

## エンティティ

| エンティティ | 物理名 | 主キー | 1件が表すもの |
|---|---|---|---|
| ユーザー | `users` | `user_id` | 登録したユーザー1人 |
| 推し | `oshis` | `oshi_id` | アイドル・VTuber・バンドなどの推し対象1つ。ユーザーが登録する |
| ユーザーの推し | `user_oshis` | `user_id`＋`oshi_id` | あるユーザーがある推しを推している、という関係1つ |
| 投稿 | `posts` | `post_id` | 投稿1件（返信も投稿の一種） |
| フォロー | `follows` | `follower_id`＋`followee_id` | あるユーザーが別のユーザーをフォローしている関係1つ |
| いいね | `likes` | `user_id`＋`post_id` | あるユーザーがある投稿にいいねした記録1つ |
| ハッシュタグ | `hashtags` | `hashtag_id` | タグ1種類（例：#握手会） |
| 投稿のタグ | `post_hashtags` | `post_id`＋`hashtag_id` | ある投稿にあるタグが付いている関係1つ |

## 設計の判断

### 多対多は中間テーブルにする

この題材には多対多が4つある。どれも中間テーブルに分解し、2つの外部キーの組を主キーにする。主キーが組なので、同じ関係を二重に登録できない（同じ投稿に2回いいねできない、など）。

| 多対多 | 中間テーブル | 中間テーブルだけが持つ属性 |
|---|---|---|
| ユーザー − 推し | `user_oshis` | 推し始めた日 `since`、最推しか `is_main` |
| ユーザー − ユーザー（フォロー） | `follows` | フォローした日時 |
| ユーザー − 投稿（いいね） | `likes` | いいねした日時 |
| 投稿 − ハッシュタグ | `post_hashtags` | なし |

「推し始めた日」はユーザーにも推しにも属さず、組み合わせごとに決まる。こうした属性が中間テーブルに置かれることを確認する。

### 自己参照：フォローと返信

- **フォロー**は、ユーザーとユーザーの多対多である。同じ `users` を2回参照するため、列名を `follower_id`（フォローする側）と `followee_id`（される側）に分けて役割を区別する。「フォロー中」と「フォロワー」は、同じ表をどちらの列で絞り込むかの違いになる。
- **返信**は、投稿が別の投稿を参照する1対多である。返信用のテーブルは作らず、`posts.reply_to_post_id` で返信先を指す。返信でない投稿はNULLになる。返信への返信も同じ列で表せるので、投稿は木構造になる。スレッドを表示するには、返信先を何段もたどる必要があり、再帰CTE（`WITH RECURSIVE`）を使う（テーブル定義書「主なSQL」）。

### 本文のハッシュタグは分解して持つ

本文に `#握手会 #ミルキーステラ` と書かれていても、本文の文字列だけではトレンド集計やタグ検索のたびに全投稿の本文を解析することになる。投稿時にタグを取り出し、`hashtags` と `post_hashtags` に登録する（1つの列に複数の値を詰め込まない、第1正規形の考え方）。

### 数や状態は保存せず、記録から求める

| 画面に出る値 | 求め方 |
|---|---|
| いいね数、返信数、フォロー数、フォロワー数、ファン数 | 各テーブルの行を `COUNT` する |
| トレンド | 直近24時間の投稿に付いたタグを `GROUP BY` して数える |
| 通知 | いいね・フォロー・返信の記録を `UNION ALL` で時刻順に並べる |
| 同じ推しのファン | `user_oshis` を自己結合し、共通の推しを持つユーザーを探す |

いいね数を `posts` の列に持つと、いいねのたびに2か所を更新する必要があり、ずれが起きる。授業の規模では毎回数えて問題ない。アクセスが非常に多いサービスでは、速さのために数を列に持つ（非正規化する）こともあり、その場合は整合を保つ仕組みが別に必要になる。

### 推しはユーザーが登録し、名前で1つにまとめる

推しは運営が用意した一覧から選ぶのではなく、ユーザーが名前を入力して登録する。同じ推しが別々の行として登録されると、ファン数やタグの集計が分かれてしまうため、`oshis.name` に `UNIQUE` を付け、入力された名前がすでにあればその行を使う。誰が最初に登録したかは `created_by`（`users` への外部キー）で記録する。ユーザーと推しの間には「推す」（多対多、`user_oshis`）と「登録する」（1対多、`created_by`）の2種類の関係があり、意味が違うので別々に持つ。

`UNIQUE` は文字列が同じかどうかしか見ないため、「星宮ルナ」と「ほしみやるな」のような表記の違いは別の推しになる。画面で入力中に似た名前の候補を出すのは、こうした重複登録を減らすためである。

### 削除の扱い

投稿を削除したとき、その投稿へのいいね・タグ付け・返信が残ると、存在しない投稿を参照する行になる。`likes`、`post_hashtags`、`posts.reply_to_post_id` の外部キーに `ON DELETE CASCADE` を付け、投稿と一緒に削除されるようにした。ユーザーと推しの削除は今回扱わないため、これらを参照する外部キーには付けていない。

## 別解として認めてよい設計

- 中間テーブルに連番の主キー（`like_id` など）を付け、2つの外部キーの組には `UNIQUE` を付ける設計。重複を防げていれば正解とする。
- 最推しを `users.main_oshi_id` として持つ設計。ただし「推していない推しを最推しにできてしまう」ため、`user_oshis` との整合をどう保つかを説明できる必要がある。
- `oshis.category` を別テーブル（カテゴリマスタ）にする設計。

## 発展

- **最推しは1人まで**：`is_main` が TRUE の行は1ユーザーにつき1件、というルールは、主キーや通常の `UNIQUE` では表せない。正解例DDLでは、最推しの行だけ `user_id` が入る生成列に `UNIQUE` を付けて実現している（テーブル定義書を参照）。
- **リポスト・ブックマーク・ブロック**を追加する場合、それぞれどのテーブルとどのテーブルの多対多になるかを考えるとよい。
