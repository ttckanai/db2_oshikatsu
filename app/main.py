"""推し活ひろば：推し活向けミニSNS（FastAPI + htmx + MySQL）

起動: python main.py
起動するとMySQLの接続情報（ホスト、ユーザー、パスワード、データベース名）を聞かれる。
事前に schema.sql と demo_data.sql で oshikatsu データベースを作成しておく。
"""

import getpass
import re
from datetime import date, datetime
from pathlib import Path

import pymysql
from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

BASE_DIR = Path(__file__).parent
HASHTAG_RE = re.compile(r"#(\w{1,50})")
MENTION_RE = re.compile(r"@([A-Za-z0-9_]{3,20})")
CATEGORIES = ["アイドル", "VTuber", "バンド", "俳優", "キャラクター"]

app = FastAPI(title="推し活ひろば")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


# ---------- DB接続 ----------

class DB:
    """SQLを実行して結果を辞書のリストで返す、薄いラッパー。"""

    def __init__(self, conn):
        self.conn = conn

    def all(self, sql, params=None):
        with self.conn.cursor() as cur:
            cur.execute(sql, params)  # 値は必ずプレースホルダで渡す
            return cur.fetchall()

    def one(self, sql, params=None):
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def run(self, sql, params=None):
        """INSERT・UPDATE・DELETEを実行し、(影響行数, 採番されたID) を返す。commitは呼び出し側で行う。"""
        with self.conn.cursor() as cur:
            count = cur.execute(sql, params)
            return count, cur.lastrowid


DB_CONFIG = {}  # 起動時に標準入力から受け取った接続情報


def connect():
    return pymysql.connect(
        **DB_CONFIG,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,  # 列名で値を取り出せるようにする
    )


def ask_db_config():
    """MySQLの接続情報を標準入力から受け取り、接続できるまで聞き直す。"""
    print("MySQLの接続情報を入力してください（[ ]内は Enter だけ押したときの値）")
    while True:
        DB_CONFIG.update(
            host=input("ホスト [localhost]: ").strip() or "localhost",
            user=input("ユーザー [root]: ").strip() or "root",
            password=getpass.getpass("パスワード（入力は表示されません）: "),
            database=input("データベース [oshikatsu]: ").strip() or "oshikatsu",
        )
        try:
            connect().close()
            print("接続できました。ブラウザで http://127.0.0.1:8000 を開いてください（終了は Ctrl+C）")
            return
        except pymysql.MySQLError as e:
            print(f"接続できませんでした：{e.args[-1]}\nもう一度入力してください。\n")


def get_db():
    """リクエストごとにDB接続を開き、終了時に閉じる。"""
    if not DB_CONFIG:
        raise pymysql.err.OperationalError(0, "接続情報が入力されていません。python main.py で起動してください")
    conn = connect()
    try:
        yield DB(conn)
    finally:
        conn.close()


@app.exception_handler(pymysql.err.OperationalError)
@app.exception_handler(pymysql.err.ProgrammingError)
def db_not_ready(request: Request, exc: pymysql.MySQLError):
    """接続失敗やテーブル未作成でSQLが実行できないときに、原因を画面に表示する。"""
    return templates.TemplateResponse(request, "base.html", {"db_error": str(exc), "me": None}, status_code=500)


# ---------- ログイン状態（授業用の簡易版。パスワード認証は行わない） ----------

class LoginRequired(Exception):
    pass


@app.exception_handler(LoginRequired)
def to_login(request: Request, exc: LoginRequired):
    if request.headers.get("HX-Request"):
        return HTMLResponse("", headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)


def current_user(request: Request, db=Depends(get_db)):
    """Cookieのuser_idからログイン中のユーザーを取得する。未ログインならログイン画面へ移る。"""
    user_id = request.cookies.get("user_id", "")
    me = db.one("SELECT user_id, handle, display_name FROM users WHERE user_id = %s", (user_id,)) if user_id.isdigit() else None
    if me is None:
        raise LoginRequired()
    return me


# ---------- テンプレート用のフィルタ ----------

def rich_text(body):
    """本文をエスケープしたうえで、#タグと@ユーザー名をリンクにする。"""
    html = str(escape(body))
    html = HASHTAG_RE.sub(lambda m: f'<a href="/explore?q=%23{m[1]}">#{m[1]}</a>', html)
    html = MENTION_RE.sub(lambda m: f'<a href="/users/{m[1]}">@{m[1]}</a>', html)
    return Markup(html.replace("\n", "<br>"))


def ago(dt):
    """投稿日時を「3分前」「5時間前」のような表記にする。"""
    seconds = (datetime.now() - dt).total_seconds()
    if seconds < 60:
        return "たった今"
    if seconds < 3600:
        return f"{int(seconds // 60)}分前"
    if seconds < 86400:
        return f"{int(seconds // 3600)}時間前"
    if seconds < 86400 * 7:
        return f"{int(seconds // 86400)}日前"
    return dt.strftime("%Y-%m-%d")


templates.env.filters["rich"] = rich_text
templates.env.filters["ago"] = ago


def render(request, name, me, **context):
    return templates.TemplateResponse(request, name, {"me": me, **context})


def macro(macro_name, **kwargs):
    """_macros.html のマクロ1つだけをHTML断片として返す（htmxの部分更新用）。"""
    module = templates.env.get_template("_macros.html").make_module({"request": None})
    return HTMLResponse(str(getattr(module, macro_name)(**kwargs)))


# ---------- 投稿の取得（各画面で共通） ----------

POST_SELECT = """
    SELECT p.post_id, p.body, p.created_at, p.reply_to_post_id,
           u.user_id, u.handle, u.display_name,
           o.oshi_id, o.name AS oshi_name, o.color AS oshi_color,
           ru.handle AS reply_to_handle,
           (SELECT o2.color FROM user_oshis AS uo JOIN oshis AS o2 ON o2.oshi_id = uo.oshi_id
             WHERE uo.user_id = u.user_id AND uo.is_main) AS main_color,
           (SELECT COUNT(*) FROM likes AS l WHERE l.post_id = p.post_id) AS like_count,
           (SELECT COUNT(*) FROM posts AS r WHERE r.reply_to_post_id = p.post_id) AS reply_count,
           EXISTS (SELECT 1 FROM likes AS l WHERE l.post_id = p.post_id AND l.user_id = %(me)s) AS liked
    FROM posts AS p
    JOIN users AS u ON u.user_id = p.user_id
    LEFT JOIN oshis AS o ON o.oshi_id = p.oshi_id
    LEFT JOIN posts AS rp ON rp.post_id = p.reply_to_post_id
    LEFT JOIN users AS ru ON ru.user_id = rp.user_id
"""


def fetch_posts(db, me, where="TRUE", params=None, order="p.created_at DESC", limit=50):
    """条件に合う投稿を、いいね数・返信数・自分がいいね済みかと合わせて取得する。"""
    sql = f"{POST_SELECT} WHERE {where} ORDER BY {order} LIMIT {int(limit)}"
    return db.all(sql, {"me": me["user_id"], **(params or {})})


def build_threads(db, me, roots):
    """スレッドの先頭の投稿（roots）それぞれに、返信・返信への返信…を木の形でぶら下げて返す。

    戻り値は {"post": 投稿, "children": [同じ形の辞書, ...]} のリスト。
    """
    if not roots:
        return []
    root_ids = [r["post_id"] for r in roots]
    # 再帰CTE：先頭の投稿への返信をたどり、子孫の投稿IDをすべて集める
    placeholders = ", ".join(["%s"] * len(root_ids))
    rows = db.all(
        f"""WITH RECURSIVE descendants AS (
                SELECT post_id FROM posts WHERE reply_to_post_id IN ({placeholders})
                UNION ALL
                SELECT p.post_id FROM posts AS p
                JOIN descendants AS d ON p.reply_to_post_id = d.post_id
            )
            SELECT post_id FROM descendants""",
        root_ids,
    )
    replies = []
    if rows:
        ids = ", ".join(str(int(r["post_id"])) for r in rows)
        replies = fetch_posts(db, me, f"p.post_id IN ({ids})", order="p.created_at", limit=1000)
    nodes = {p["post_id"]: {"post": p, "children": []} for p in [*roots, *replies]}
    for p in replies:  # 古い順に、返信先の子として追加する
        nodes[p["reply_to_post_id"]]["children"].append(nodes[p["post_id"]])
    return [nodes[i] for i in root_ids]


def my_oshis(db, me):
    return db.all(
        """SELECT o.oshi_id, o.name, o.color FROM user_oshis AS uo
           JOIN oshis AS o ON o.oshi_id = uo.oshi_id
           WHERE uo.user_id = %s ORDER BY uo.is_main DESC, o.oshi_id""",
        (me["user_id"],),
    )


# ---------- 推しの入力（名前で探し、なければ登録する） ----------

def get_or_create_oshi(db, user_id, name, category, color):
    """同じ名前の推しがあればそのIDを返し、なければ新しく登録してIDを返す。commitは呼び出し側で行う。"""
    name = name.strip()
    row = db.one("SELECT oshi_id FROM oshis WHERE name = %s", (name,))
    if row:
        return row["oshi_id"]
    # カテゴリの値やカラーの形式はDBのCHECK制約で検査される
    _, oshi_id = db.run(
        "INSERT INTO oshis (name, category, color, created_by) VALUES (%s, %s, %s, %s)",
        (name, category, color, user_id),
    )
    return oshi_id


@app.get("/oshis/suggest", response_class=HTMLResponse)
def suggest_oshi(oshi_name: str = "", db=Depends(get_db)):
    """入力中の名前に近い登録済みの推しを候補として返す。完全に一致するものがなければ新規登録欄を出す。"""
    name = oshi_name.strip()
    matches, exact = [], None
    if name:
        matches = db.all(
            """SELECT o.oshi_id, o.name, o.category, o.color,
                      (SELECT COUNT(*) FROM user_oshis WHERE oshi_id = o.oshi_id) AS fan_count
               FROM oshis AS o WHERE o.name LIKE %s
               ORDER BY fan_count DESC, o.oshi_id LIMIT 5""",
            (f"%{name}%",),
        )
        exact = db.one("SELECT oshi_id, name, category FROM oshis WHERE name = %s", (name,))
    return macro("oshi_suggest", name=name, matches=matches, exact=exact, categories=CATEGORIES)


# ---------- S-01 ログイン・ユーザー登録 ----------

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = "", db=Depends(get_db)):
    users = db.all("SELECT user_id, handle, display_name FROM users ORDER BY user_id")
    return render(request, "login.html", None, users=users, categories=CATEGORIES, error=error)


def login_as(user_id):
    res = RedirectResponse("/", status_code=303)
    res.set_cookie("user_id", str(user_id), httponly=True)
    return res


@app.post("/login")
def login(user_id: int = Form(...)):
    return login_as(user_id)


@app.post("/logout")
def logout():
    res = RedirectResponse("/login", status_code=303)
    res.delete_cookie("user_id")
    return res


@app.post("/register", response_class=HTMLResponse)
def register(
    request: Request,
    handle: str = Form(...),
    display_name: str = Form(...),
    bio: str = Form(""),
    oshi_name: str = Form(""),
    new_category: str = Form(""),
    new_color: str = Form("#888888"),
    db=Depends(get_db),
):
    try:
        _, user_id = db.run(
            "INSERT INTO users (handle, display_name, bio) VALUES (%s, %s, %s)",
            (handle.strip(), display_name.strip(), bio.strip() or None),
        )
        if oshi_name.strip():
            oshi_id = get_or_create_oshi(db, user_id, oshi_name, new_category, new_color)
            db.run(
                "INSERT INTO user_oshis (user_id, oshi_id, since, is_main) VALUES (%s, %s, %s, TRUE)",
                (user_id, oshi_id, date.today()),
            )
        db.conn.commit()  # ユーザー・推し・最推しの登録をまとめて確定する
    except pymysql.MySQLError as e:
        db.conn.rollback()
        return login_page(request, error=f"登録できませんでした（{e.args[-1]}）", db=db)
    return login_as(user_id)


# ---------- S-02 タイムライン・投稿 ----------

@app.get("/", response_class=HTMLResponse)
def timeline(request: Request, tab: str = "following", db=Depends(get_db), me=Depends(current_user)):
    if tab == "all":
        roots = fetch_posts(db, me, "p.reply_to_post_id IS NULL")
    else:
        # 自分かフォロー中のユーザーが投稿・返信しているスレッドの、先頭の投稿
        roots = fetch_posts(
            db, me,
            """p.post_id IN (
                 WITH RECURSIVE ancestors AS (
                     SELECT post_id, reply_to_post_id FROM posts
                     WHERE user_id = %(me)s
                        OR user_id IN (SELECT followee_id FROM follows WHERE follower_id = %(me)s)
                     UNION
                     SELECT p2.post_id, p2.reply_to_post_id FROM posts AS p2
                     JOIN ancestors AS a ON p2.post_id = a.reply_to_post_id
                 )
                 SELECT post_id FROM ancestors WHERE reply_to_post_id IS NULL)""",
        )
    threads = build_threads(db, me, roots)
    return render(request, "timeline.html", me, threads=threads, tab=tab, oshis=my_oshis(db, me))


def save_post(db, me, body, oshi_id, reply_to):
    """投稿と、本文中のハッシュタグを1つのトランザクションで登録する。"""
    body = body.strip()
    if not body or len(body) > 280:
        return None
    try:
        _, post_id = db.run(
            "INSERT INTO posts (user_id, body, oshi_id, reply_to_post_id) VALUES (%s, %s, %s, %s)",
            (me["user_id"], body, oshi_id, reply_to),
        )
        for tag in dict.fromkeys(HASHTAG_RE.findall(body)):  # 同じタグは1回だけ
            # 未登録のタグなら登録する（登録済みなら何もしない）
            db.run("INSERT IGNORE INTO hashtags (name) VALUES (%s)", (tag,))
            db.run(
                """INSERT INTO post_hashtags (post_id, hashtag_id)
                   SELECT %s, hashtag_id FROM hashtags WHERE name = %s""",
                (post_id, tag),
            )
        db.conn.commit()
        return post_id
    except pymysql.MySQLError:
        db.conn.rollback()
        raise


@app.post("/posts")
def create_post(
    body: str = Form(...),
    oshi_id: str = Form(""),
    reply_to: str = Form(""),
    next_url: str = Form("/"),
    db=Depends(get_db),
    me=Depends(current_user),
):
    save_post(db, me, body, int(oshi_id) if oshi_id.isdigit() else None,
              int(reply_to) if reply_to.isdigit() else None)
    return RedirectResponse(next_url if next_url.startswith("/") else "/", status_code=303)


@app.get("/posts/{post_id}", response_class=HTMLResponse)
def post_detail(request: Request, post_id: int, db=Depends(get_db), me=Depends(current_user)):
    posts = fetch_posts(db, me, "p.post_id = %(id)s", {"id": post_id})
    if not posts:
        return RedirectResponse("/", status_code=303)
    post = posts[0]
    # 再帰CTE：返信先を上へたどり、このスレッドの先頭の投稿を求める
    root = fetch_posts(
        db, me,
        """p.post_id = (
             WITH RECURSIVE ancestors AS (
                 SELECT post_id, reply_to_post_id FROM posts WHERE post_id = %(id)s
                 UNION ALL
                 SELECT p2.post_id, p2.reply_to_post_id FROM posts AS p2
                 JOIN ancestors AS a ON p2.post_id = a.reply_to_post_id
             )
             SELECT post_id FROM ancestors WHERE reply_to_post_id IS NULL)""",
        {"id": post_id},
    )
    threads = build_threads(db, me, root)
    return render(request, "post.html", me, post=post, threads=threads, oshis=my_oshis(db, me))


@app.post("/posts/{post_id}/like", response_class=HTMLResponse)
def toggle_like(post_id: int, db=Depends(get_db), me=Depends(current_user)):
    # いいね済みなら取り消し、未いいねなら登録する
    deleted, _ = db.run("DELETE FROM likes WHERE user_id = %s AND post_id = %s", (me["user_id"], post_id))
    if not deleted:
        db.run("INSERT INTO likes (user_id, post_id) VALUES (%s, %s)", (me["user_id"], post_id))
    db.conn.commit()
    post = fetch_posts(db, me, "p.post_id = %(id)s", {"id": post_id})[0]
    return macro("like_button", post=post)


@app.delete("/posts/{post_id}", response_class=HTMLResponse)
def delete_post(post_id: int, db=Depends(get_db), me=Depends(current_user)):
    # 自分の投稿だけ削除できる。いいね・タグ付け・返信は外部キーのON DELETE CASCADEで消える
    db.run("DELETE FROM posts WHERE post_id = %s AND user_id = %s", (post_id, me["user_id"]))
    db.conn.commit()
    return HTMLResponse("")


# ---------- S-03 プロフィール・フォロー ----------

def profile_stats(db, user_id, me):
    return db.one(
        """SELECT u.user_id, u.handle, u.display_name, u.bio, u.created_at,
                  (SELECT COUNT(*) FROM posts WHERE user_id = u.user_id) AS post_count,
                  (SELECT COUNT(*) FROM follows WHERE follower_id = u.user_id) AS following_count,
                  (SELECT COUNT(*) FROM follows WHERE followee_id = u.user_id) AS follower_count,
                  EXISTS (SELECT 1 FROM follows WHERE follower_id = %(me)s AND followee_id = u.user_id) AS followed,
                  EXISTS (SELECT 1 FROM follows WHERE follower_id = u.user_id AND followee_id = %(me)s) AS follows_me
           FROM users AS u WHERE u.user_id = %(id)s""",
        {"id": user_id, "me": me["user_id"]},
    )


@app.get("/users/{handle}", response_class=HTMLResponse)
def profile(request: Request, handle: str, tab: str = "posts", db=Depends(get_db), me=Depends(current_user)):
    row = db.one("SELECT user_id FROM users WHERE handle = %s", (handle,))
    if row is None:
        return RedirectResponse("/", status_code=303)
    user = profile_stats(db, row["user_id"], me)
    oshis = db.all(
        """SELECT o.oshi_id, o.name, o.color, uo.since, uo.is_main
           FROM user_oshis AS uo JOIN oshis AS o ON o.oshi_id = uo.oshi_id
           WHERE uo.user_id = %s ORDER BY uo.is_main DESC, uo.since""",
        (user["user_id"],),
    )
    posts, people = [], []
    if tab == "likes":
        posts = fetch_posts(
            db, me, "p.post_id IN (SELECT post_id FROM likes WHERE user_id = %(uid)s)", {"uid": user["user_id"]}
        )
    elif tab in ("following", "followers"):
        mine, other = ("follower_id", "followee_id") if tab == "following" else ("followee_id", "follower_id")
        people = db.all(
            f"""SELECT u.handle, u.display_name, u.bio FROM follows AS f
                JOIN users AS u ON u.user_id = f.{other}
                WHERE f.{mine} = %s ORDER BY f.created_at DESC""",
            (user["user_id"],),
        )
    else:
        tab = "posts"
        posts = fetch_posts(db, me, "p.user_id = %(uid)s", {"uid": user["user_id"]})
    return render(request, "profile.html", me, user=user, oshis=oshis, posts=posts, people=people, tab=tab)


@app.post("/users/{handle}/follow", response_class=HTMLResponse)
def toggle_follow(handle: str, db=Depends(get_db), me=Depends(current_user)):
    target = db.one("SELECT user_id FROM users WHERE handle = %s", (handle,))
    deleted, _ = db.run(
        "DELETE FROM follows WHERE follower_id = %s AND followee_id = %s", (me["user_id"], target["user_id"])
    )
    if not deleted:
        try:
            db.run("INSERT INTO follows (follower_id, followee_id) VALUES (%s, %s)", (me["user_id"], target["user_id"]))
        except pymysql.err.OperationalError:
            pass  # 自分自身のフォローはCHECK制約で拒否される
    db.conn.commit()
    return macro("follow_box", user=profile_stats(db, target["user_id"], me), me=me)


# ---------- S-04 推し一覧・推しページ ----------

@app.get("/oshis", response_class=HTMLResponse)
def oshi_list(request: Request, category: str = "", error: str = "", db=Depends(get_db), me=Depends(current_user)):
    oshis = db.all(
        """SELECT o.oshi_id, o.name, o.category, o.group_name, o.color,
                  (SELECT COUNT(*) FROM user_oshis WHERE oshi_id = o.oshi_id) AS fan_count,
                  (SELECT COUNT(*) FROM posts WHERE oshi_id = o.oshi_id
                     AND created_at >= NOW() - INTERVAL 7 DAY) AS week_posts,
                  EXISTS (SELECT 1 FROM user_oshis WHERE oshi_id = o.oshi_id AND user_id = %(me)s) AS is_mine
           FROM oshis AS o
           WHERE %(cat)s = '' OR o.category = %(cat)s
           ORDER BY fan_count DESC, week_posts DESC, o.oshi_id""",
        {"me": me["user_id"], "cat": category},
    )
    return render(request, "oshis.html", me, oshis=oshis, category=category, categories=CATEGORIES, error=error)


@app.post("/oshis", response_class=HTMLResponse)
def add_oshi(
    request: Request,
    oshi_name: str = Form(...),
    new_category: str = Form(""),
    new_color: str = Form("#888888"),
    db=Depends(get_db),
    me=Depends(current_user),
):
    """推しを名前で追加する。未登録の名前なら推しそのものも登録する。"""
    if not oshi_name.strip():
        return RedirectResponse("/oshis", status_code=303)
    try:
        oshi_id = get_or_create_oshi(db, me["user_id"], oshi_name, new_category, new_color)
        db.run(
            "INSERT IGNORE INTO user_oshis (user_id, oshi_id, since) VALUES (%s, %s, %s)",
            (me["user_id"], oshi_id, date.today()),
        )
        db.conn.commit()
    except pymysql.MySQLError as e:
        db.conn.rollback()
        return oshi_list(request, error=f"登録できませんでした（{e.args[-1]}）", db=db, me=me)
    return RedirectResponse(f"/oshis/{oshi_id}", status_code=303)


def oshi_status(db, oshi_id, me):
    return db.one(
        """SELECT o.*, uo.since, uo.is_main, cu.handle AS creator_handle,
                  (SELECT COUNT(*) FROM user_oshis WHERE oshi_id = o.oshi_id) AS fan_count
           FROM oshis AS o
           JOIN users AS cu ON cu.user_id = o.created_by
           LEFT JOIN user_oshis AS uo ON uo.oshi_id = o.oshi_id AND uo.user_id = %s
           WHERE o.oshi_id = %s""",
        (me["user_id"], oshi_id),
    )


@app.get("/oshis/{oshi_id}", response_class=HTMLResponse)
def oshi_page(request: Request, oshi_id: int, db=Depends(get_db), me=Depends(current_user)):
    oshi = oshi_status(db, oshi_id, me)
    if oshi is None:
        return RedirectResponse("/oshis", status_code=303)
    fans = db.all(
        """SELECT u.handle, u.display_name, uo.since, uo.is_main
           FROM user_oshis AS uo JOIN users AS u ON u.user_id = uo.user_id
           WHERE uo.oshi_id = %s ORDER BY uo.is_main DESC, uo.since""",
        (oshi_id,),
    )
    posts = fetch_posts(db, me, "p.oshi_id = %(oid)s", {"oid": oshi_id})
    return render(request, "oshi.html", me, oshi=oshi, fans=fans, posts=posts, today=date.today())


@app.post("/oshis/{oshi_id}/toggle", response_class=HTMLResponse)
def toggle_oshi(oshi_id: int, db=Depends(get_db), me=Depends(current_user)):
    deleted, _ = db.run("DELETE FROM user_oshis WHERE user_id = %s AND oshi_id = %s", (me["user_id"], oshi_id))
    if not deleted:
        db.run(
            "INSERT INTO user_oshis (user_id, oshi_id, since) VALUES (%s, %s, %s)",
            (me["user_id"], oshi_id, date.today()),
        )
    db.conn.commit()
    return macro("oshi_box", oshi=oshi_status(db, oshi_id, me), today=date.today())


@app.post("/oshis/{oshi_id}/main", response_class=HTMLResponse)
def set_main_oshi(oshi_id: int, db=Depends(get_db), me=Depends(current_user)):
    # 最推しは1人だけ。先に全部外してから付け替える（同じトランザクション内）
    db.run("UPDATE user_oshis SET is_main = FALSE WHERE user_id = %s", (me["user_id"],))
    db.run("UPDATE user_oshis SET is_main = TRUE WHERE user_id = %s AND oshi_id = %s", (me["user_id"], oshi_id))
    db.conn.commit()
    return macro("oshi_box", oshi=oshi_status(db, oshi_id, me), today=date.today())


# ---------- S-05 見つける（検索・トレンド・おすすめ） ----------

@app.get("/explore", response_class=HTMLResponse)
def explore(request: Request, q: str = "", db=Depends(get_db), me=Depends(current_user)):
    q = q.strip()
    results = []
    if q.startswith("#") and len(q) > 1:
        results = fetch_posts(
            db, me,
            """p.post_id IN (SELECT ph.post_id FROM post_hashtags AS ph
                             JOIN hashtags AS h ON h.hashtag_id = ph.hashtag_id WHERE h.name = %(tag)s)""",
            {"tag": q[1:]},
        )
    elif q:
        results = fetch_posts(db, me, "p.body LIKE %(kw)s", {"kw": f"%{q}%"})
    trends = db.all(
        """SELECT h.name, COUNT(*) AS post_count
           FROM post_hashtags AS ph
           JOIN hashtags AS h ON h.hashtag_id = ph.hashtag_id
           JOIN posts AS p ON p.post_id = ph.post_id
           WHERE p.created_at >= NOW() - INTERVAL 24 HOUR
           GROUP BY h.hashtag_id, h.name
           ORDER BY post_count DESC, MAX(p.created_at) DESC
           LIMIT 10"""
    )
    # 同じ推しを推していて、まだフォローしていないユーザー
    suggestions = db.all(
        """SELECT u.handle, u.display_name, COUNT(*) AS common_count,
                  GROUP_CONCAT(o.name ORDER BY o.oshi_id SEPARATOR '、') AS common_oshis
           FROM user_oshis AS mine
           JOIN user_oshis AS theirs ON theirs.oshi_id = mine.oshi_id AND theirs.user_id <> mine.user_id
           JOIN users AS u ON u.user_id = theirs.user_id
           JOIN oshis AS o ON o.oshi_id = mine.oshi_id
           WHERE mine.user_id = %(me)s
             AND theirs.user_id NOT IN (SELECT followee_id FROM follows WHERE follower_id = %(me)s)
           GROUP BY u.user_id, u.handle, u.display_name
           ORDER BY common_count DESC, u.user_id
           LIMIT 5""",
        {"me": me["user_id"]},
    )
    return render(request, "explore.html", me, q=q, results=results, trends=trends, suggestions=suggestions)


# ---------- S-06 通知 ----------

@app.get("/notifications", response_class=HTMLResponse)
def notifications(request: Request, db=Depends(get_db), me=Depends(current_user)):
    # 通知はテーブルに保存せず、いいね・フォロー・返信の記録から組み立てる
    items = db.all(
        """
        SELECT 'like' AS kind, l.created_at, u.handle, u.display_name, p.post_id, p.body
        FROM likes AS l JOIN posts AS p ON p.post_id = l.post_id JOIN users AS u ON u.user_id = l.user_id
        WHERE p.user_id = %(me)s AND l.user_id <> %(me)s
        UNION ALL
        SELECT 'follow', f.created_at, u.handle, u.display_name, NULL, NULL
        FROM follows AS f JOIN users AS u ON u.user_id = f.follower_id
        WHERE f.followee_id = %(me)s
        UNION ALL
        SELECT 'reply', r.created_at, u.handle, u.display_name, r.post_id, r.body
        FROM posts AS r JOIN posts AS p ON p.post_id = r.reply_to_post_id JOIN users AS u ON u.user_id = r.user_id
        WHERE p.user_id = %(me)s AND r.user_id <> %(me)s
        ORDER BY created_at DESC
        LIMIT 50
        """,
        {"me": me["user_id"]},
    )
    return render(request, "notifications.html", me, items=items)


if __name__ == "__main__":
    import uvicorn

    ask_db_config()
    uvicorn.run(app, host="127.0.0.1", port=8000)
