-- 推し活ひろば（推し活向けミニSNS） 正解例DDL（MySQL 8.0.16以降）
-- 実行例: mysql -u root -p < schema.sql

CREATE DATABASE IF NOT EXISTS oshikatsu CHARACTER SET utf8mb4;
USE oshikatsu;

DROP TABLE IF EXISTS post_hashtags;
DROP TABLE IF EXISTS hashtags;
DROP TABLE IF EXISTS likes;
DROP TABLE IF EXISTS follows;
DROP TABLE IF EXISTS posts;
DROP TABLE IF EXISTS user_oshis;
DROP TABLE IF EXISTS oshis;
DROP TABLE IF EXISTS users;

-- ユーザー
CREATE TABLE users (
    user_id      INT          NOT NULL AUTO_INCREMENT,
    handle       VARCHAR(20)  NOT NULL,
    display_name VARCHAR(30)  NOT NULL,
    bio          VARCHAR(160),
    created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id),
    UNIQUE (handle),
    CHECK (handle REGEXP '^[A-Za-z0-9_]{3,20}$')
);

-- 推し（アイドル、VTuber、バンドなど）。ユーザーが名前を入力して登録し、同じ名前は1件にまとめる
CREATE TABLE oshis (
    oshi_id     INT          NOT NULL AUTO_INCREMENT,
    name        VARCHAR(50)  NOT NULL,
    category    VARCHAR(20)  NOT NULL,
    group_name  VARCHAR(50),
    color       CHAR(7)      NOT NULL DEFAULT '#888888',
    description VARCHAR(200),
    created_by  INT          NOT NULL,
    created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (oshi_id),
    UNIQUE (name),
    FOREIGN KEY (created_by) REFERENCES users (user_id),
    CHECK (category IN ('アイドル', 'VTuber', 'バンド', '俳優', 'キャラクター')),
    CHECK (color REGEXP '^#[0-9A-Fa-f]{6}$')
);

-- ユーザーが推している推し（多対多の中間テーブル）
CREATE TABLE user_oshis (
    user_id    INT     NOT NULL,
    oshi_id    INT     NOT NULL,
    since      DATE    NOT NULL,
    is_main    BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (user_id, oshi_id),
    FOREIGN KEY (user_id) REFERENCES users (user_id),
    FOREIGN KEY (oshi_id) REFERENCES oshis (oshi_id)
);

-- 投稿（返信は返信先の投稿を参照する。返信先が削除されたら返信も削除する）
CREATE TABLE posts (
    post_id          INT          NOT NULL AUTO_INCREMENT,
    user_id          INT          NOT NULL,
    body             VARCHAR(280) NOT NULL,
    oshi_id          INT,
    reply_to_post_id INT,
    created_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (post_id),
    FOREIGN KEY (user_id) REFERENCES users (user_id),
    FOREIGN KEY (oshi_id) REFERENCES oshis (oshi_id),
    FOREIGN KEY (reply_to_post_id) REFERENCES posts (post_id) ON DELETE CASCADE,
    CHECK (CHAR_LENGTH(TRIM(body)) > 0)
);
CREATE INDEX ix_posts_created ON posts (created_at);

-- フォロー（ユーザー同士の多対多。自分自身はフォローできない）
CREATE TABLE follows (
    follower_id INT      NOT NULL,
    followee_id INT      NOT NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (follower_id, followee_id),
    FOREIGN KEY (follower_id) REFERENCES users (user_id),
    FOREIGN KEY (followee_id) REFERENCES users (user_id),
    CHECK (follower_id <> followee_id)
);

-- いいね（同じ投稿には1人1回）
CREATE TABLE likes (
    user_id    INT      NOT NULL,
    post_id    INT      NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, post_id),
    FOREIGN KEY (user_id) REFERENCES users (user_id),
    FOREIGN KEY (post_id) REFERENCES posts (post_id) ON DELETE CASCADE
);

-- ハッシュタグ
CREATE TABLE hashtags (
    hashtag_id INT         NOT NULL AUTO_INCREMENT,
    name       VARCHAR(50) NOT NULL,
    PRIMARY KEY (hashtag_id),
    UNIQUE (name)
);

-- 投稿に付いたハッシュタグ（投稿とハッシュタグの多対多）
CREATE TABLE post_hashtags (
    post_id    INT NOT NULL,
    hashtag_id INT NOT NULL,
    PRIMARY KEY (post_id, hashtag_id),
    FOREIGN KEY (post_id) REFERENCES posts (post_id) ON DELETE CASCADE,
    FOREIGN KEY (hashtag_id) REFERENCES hashtags (hashtag_id)
);

-- 発展：最推し（is_main = TRUE）は1人につき1件まで。
-- 最推しの行だけ user_id、それ以外は NULL になる生成列を UNIQUE にする（UNIQUE は NULL の重複を許す）。
ALTER TABLE user_oshis
    ADD COLUMN main_user_id INT AS (IF(is_main, user_id, NULL)) STORED,
    ADD UNIQUE (main_user_id);
