import sqlite3
from datetime import date, timedelta
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="壘球戰術板 & 攻守記錄", layout="wide")

DB_PATH = "softball_tracker.db"
BAT_RESULTS = ["1B", "2B", "3B", "HR", "BB", "HBP", "SO", "GO/FO", "SF", "ROE"]
POS_CHOICES = ["P", "C", "1B", "2B", "SS", "3B", "LF", "SF", "CF", "RF", "EP"]


# ----------------------------
# 1. 資料庫初始化與遷移
# ----------------------------
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_date TEXT NOT NULL,
            opponent TEXT NOT NULL,
            venue TEXT DEFAULT '',
            note TEXT DEFAULT ''
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT NOT NULL,
            name TEXT NOT NULL,
            position TEXT NOT NULL,
            batting_order INTEGER NOT NULL,
            active INTEGER NOT NULL DEFAULT 1
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS batting_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id INTEGER,
            game_date TEXT NOT NULL,
            player_id INTEGER NOT NULL,
            result TEXT NOT NULL,
            rbi INTEGER NOT NULL DEFAULT 0,
            note TEXT DEFAULT ''
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS fielding_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id INTEGER,
            game_date TEXT NOT NULL,
            player_id INTEGER NOT NULL,
            event TEXT NOT NULL,
            note TEXT DEFAULT ''
        )
    """)

    # 舊版相容遷移
    p_cols = [r[1] for r in c.execute("PRAGMA table_info(players)").fetchall()]
    if "active" not in p_cols:
        c.execute("ALTER TABLE players ADD COLUMN active INTEGER NOT NULL DEFAULT 1")

    b_cols = [r[1] for r in c.execute("PRAGMA table_info(batting_logs)").fetchall()]
    if "game_id" not in b_cols:
        c.execute("ALTER TABLE batting_logs ADD COLUMN game_id INTEGER")

    f_cols = [r[1] for r in c.execute("PRAGMA table_info(fielding_logs)").fetchall()]
    if "game_id" not in f_cols:
        c.execute("ALTER TABLE fielding_logs ADD COLUMN game_id INTEGER")

    # 預填預設場次
    c.execute("SELECT COUNT(*) FROM games")
    if c.fetchone()[0] == 0:
        c.execute(
            "INSERT INTO games (game_date, opponent, venue, note) VALUES (?, ?, ?, ?)",
            (str(date.today()), "預設練習賽", "", "系統自動建立"),
        )

    # 預填範例 10 人名單
    c.execute("SELECT COUNT(*) FROM players")
    if c.fetchone()[0] == 0:
        sample = [
            ("#12", "林冠宇", "LF", 1, 1),
            ("#7", "陳威廷", "SS", 2, 1),
            ("#24", "張家豪", "3B", 3, 1),
            ("#55", "王柏鈞", "1B", 4, 1),
            ("#18", "李育丞", "SF", 5, 1),
            ("#10", "郭建宏", "CF", 6, 1),
            ("#2", "黃信瀚", "2B", 7, 1),
            ("#17", "許哲瑋", "RF", 8, 1),
            ("#9", "謝政達", "P", 9, 1),
            ("#42", "周宇哲", "C", 10, 1),
        ]
        c.executemany(
            "INSERT INTO players (number, name, position, batting_order, active) VALUES (?, ?, ?, ?, ?)",
            sample,
        )

    conn.commit()
    conn.close()


def query_df(sql, params=()):
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(sql, conn, params=params)
    conn.close()
    return df


def exec_sql(sql, params=()):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(sql, params)
    conn.commit()
    conn.close()


def swap_positions(p1_id, p2_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    pos1 = c.execute("SELECT position FROM players WHERE id=?", (p1_id,)).fetchone()[0]
    pos2 = c.execute("SELECT position FROM players WHERE id=?", (p2_id,)).fetchone()[0]
    c.execute("UPDATE players SET position=? WHERE id=?", (pos2, p1_id))
    c.execute("UPDATE players SET position=? WHERE id=?", (pos1, p2_id))
    conn.commit()
    conn.close()


def swap_batting_order(p1_id, p2_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    o1 = c.execute("SELECT batting_order FROM players WHERE id=?", (p1_id,)).fetchone()[0]
    o2 = c.execute("SELECT batting_order FROM players WHERE id=?", (p2_id,)).fetchone()[0]
    c.execute("UPDATE players SET batting_order=? WHERE id=?", (o2, p1_id))
    c.execute("UPDATE players SET batting_order=? WHERE id=?", (o1, p2_id))
    conn.commit()
    conn.close()


def undo_last_batting():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    row = c.execute("""
        SELECT b.id, p.number, p.name, b.result
        FROM batting_logs b
        LEFT JOIN players p ON b.player_id = p.id
        ORDER BY b.id DESC LIMIT 1
    """).fetchone()
    if row:
        c.execute("DELETE FROM batting_logs WHERE id=?", (row[0],))
        conn.commit()
    conn.close()
    return row


def calc_batting_stats(players_df, start_date, end_date, game_id=None):
    if game_id is not None:
        logs = query_df(
            "SELECT * FROM batting_logs WHERE game_id = ?",
            (int(game_id),),
        )
    else:
        logs = query_df(
            "SELECT * FROM batting_logs WHERE game_date BETWEEN ? AND ?",
            (str(start_date), str(end_date)),
        )

    rows = []
    for _, p in players_df.iterrows():
        pid = p["id"]
        g = logs[logs["player_id"] == pid] if not logs.empty else pd.DataFrame()
        pa = len(g)
        bb = int((g["result"] == "BB").sum()) if pa else 0
        hbp = int((g["result"] == "HBP").sum()) if pa else 0
        sf = int((g["result"] == "SF").sum()) if pa else 0
        so = int((g["result"] == "SO").sum()) if pa else 0
        b1 = int((g["result"] == "1B").sum()) if pa else 0
        b2 = int((g["result"] == "2B").sum()) if pa else 0
        b3 = int((g["result"] == "3B").sum()) if pa else 0
        hr = int((g["result"] == "HR").sum()) if pa else 0
        rbi = int(g["rbi"].sum()) if pa else 0

        ab = pa - bb - hbp - sf
        h = b1 + b2 + b3 + hr
        tb = b1 + 2 * b2 + 3 * b3 + 4 * hr

        avg = round(h / ab, 3) if ab > 0 else 0.0
        obp = (h + bb + hbp) / (ab + bb + hbp + sf) if (ab + bb + hbp + sf) > 0 else 0.0
        slg = tb / ab if ab > 0 else 0.0
        ops = round(obp + slg, 3)

        rows.append({
            "id": pid,
            "棒次": p["batting_order"],
            "背號": p["number"],
            "球員": p["name"],
            "守位": p["position"],
            "PA": pa,
            "AB": ab,
            "H": h,
            "HR": hr,
            "BB": bb,
            "SO": so,
            "RBI": rbi,
            "AVG": avg,
            "OPS": ops,
        })
    return pd.DataFrame(rows)


def calc_fielding_stats(players_df, start_date, end_date, game_id=None):
    if game_id is not None:
        logs = query_df(
            "SELECT * FROM fielding_logs WHERE game_id = ?",
            (int(game_id),),
        )
    else:
        logs = query_df(
            "SELECT * FROM fielding_logs WHERE game_date BETWEEN ? AND ?",
            (str(start_date), str(end_date)),
        )

    rows = []
    for _, p in players_df.iterrows():
        pid = p["id"]
        g = logs[logs["player_id"] == pid] if not logs.empty else pd.DataFrame()
        po = int((g["event"] == "PO").sum()) if len(g) else 0
        a = int((g["event"] == "A").sum()) if len(g) else 0
        e = int((g["event"] == "E").sum()) if len(g) else 0
        tc = po + a + e
        fpct = f"{(po + a) / tc:.3f}" if tc > 0 else "-"
        rows.append({
            "id": pid,
            "守位": p["position"],
            "背號": p["number"],
            "球員": p["name"],
            "TC": tc,
            "PO": po,
            "A": a,
            "E": e,
            "FPCT": fpct,
        })
    return pd.DataFrame(rows)


def render_field_svg(df):
    coords = {
        "P": (250, 325),
        "C": (250, 415),
        "1B": (345, 305),
        "2B
