這四點需求完全切中實戰痛點——特別是**守位衝突卡住**與**場邊調度節奏**。以下先說架構怎麼改最順，再附上可直接覆蓋的完整 `app.py`。

### 設計調整說明

1. **先選比賽日期／場次／對手，再進本場紀錄**
* 進頁先以「本場比賽選擇器」鎖定 `game_id`（可選既有場次或直接建立新場次：日期、對手、球場），所有打擊、守備與調度都會綁定在該場次。


2. **解耦「打擊棒次（Order）」與「守備位置（Position）」**
* 資料庫新增 `game_lineups`（以場次為單位存 `player_id`、`batting_order`、`field_position`、`is_starter`），不再讓替補/換人直接改寫全域預設守位而撞車。
* **「互換模式」**（點兩張卡互換棒次與守位）與 **「覆蓋/指派模式」**（把替補卡拉到先發卡上時，可選「直接互換」或「指定新守位並自動讓出原位」），避免守位重複卡死。


3. **替補球員圖卡拖曳／點選互換（同步改 Order 與守位）**
* Streamlit 原生元件沒有跨 iframe 的原生 HTML5 Drag-and-Drop 雙向回傳，因此這裡用 **SVG 球場圖卡 + 替補席圖卡列**，並搭配 **「點選兩張圖卡互換」**（支援先發↔先發、先發↔替補、替補↔替補），同時提供可勾選的「同步互換棒次 (Order)」與「換上時指定守位」，操作體感接近拖曳且不會在 Streamlit Cloud 斷線。


4. **統計區間獨立分頁**
* 主畫面專注本場戰術板與記帳；區間查詢、自選日期、單場/多場篩選、CSV 與 `.db` 備份全部收進獨立的 `📊 統計區間與報表` 分頁。



---

### 完整 `app.py`（可直接覆蓋）

```python
import json
import sqlite3
from datetime import date, timedelta
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="壘球戰術板 & 本場攻守記錄", layout="wide")

DB_PATH = "softball_tracker.db"
BAT_RESULTS = ["1B", "2B", "3B", "HR", "BB", "HBP", "SO", "GO/FO", "SF", "ROE"]
FIELD_POSITIONS = ["P", "C", "1B", "2B", "SS", "3B", "LF", "SF", "CF", "RF"]
POS_CHOICES = FIELD_POSITIONS + ["EP", "BENCH"]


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
            default_position TEXT NOT NULL DEFAULT 'EP',
            default_order INTEGER NOT NULL DEFAULT 99,
            active INTEGER NOT NULL DEFAULT 1
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS game_lineups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            batting_order INTEGER NOT NULL,
            field_position TEXT NOT NULL DEFAULT 'BENCH',
            is_starter INTEGER NOT NULL DEFAULT 1,
            UNIQUE(game_id, player_id)
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS batting_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id INTEGER NOT NULL,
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
            game_id INTEGER NOT NULL,
            game_date TEXT NOT NULL,
            player_id INTEGER NOT NULL,
            event TEXT NOT NULL,
            note TEXT DEFAULT ''
        )
    """)

    if c.execute("SELECT COUNT(*) FROM players").fetchone()[0] == 0:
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
            ("#31", "蔡明諺", "EP", 11, 1),
            ("#88", "洪子翔", "EP", 12, 1),
        ]
        c.executemany(
            "INSERT INTO players (number, name, default_position, default_order, active) VALUES (?, ?, ?, ?, ?)",
            sample,
        )

    if c.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 0:
        c.execute(
            "INSERT INTO games (game_date, opponent, venue, note) VALUES (?, ?, ?, ?)",
            (str(date.today()), "範例友誼賽", "大漢橋球場", "預設場次"),
        )
        gid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        ensure_game_lineup(gid, conn=c)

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


def ensure_game_lineup(game_id, conn=None):
    own_conn = conn is None
    if own_conn:
        conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    existing = {
        r[0] for r in c.execute("SELECT player_id FROM game_lineups WHERE game_id=?", (int(game_id),)).fetchall()
    }
    players = c.execute(
        "SELECT id, default_position, default_order FROM players WHERE active=1 ORDER BY default_order ASC, id ASC"
    ).fetchall()

    used_pos = {
        r[0]
        for r in c.execute(
            "SELECT field_position FROM game_lineups WHERE game_id=? AND field_position IN ({})".format(
                ",".join("?" * len(FIELD_POSITIONS))
            ),
            (int(game_id), *FIELD_POSITIONS),
        ).fetchall()
    }
    max_order = c.execute(
        "SELECT COALESCE(MAX(batting_order), 0) FROM game_lineups WHERE game_id=?",
        (int(game_id),),
    ).fetchone()[0]

    for pid, def_pos, def_order in players:
        if pid in existing:
            continue
        max_order += 1
        if def_pos in FIELD_POSITIONS and def_pos not in used_pos:
            pos = def_pos
            used_pos.add(pos)
            starter = 1
        else:
            pos = "BENCH"
            starter = 0
        order = def_order if def_order > 0 else max_order
        c.execute(
            """
            INSERT INTO game_lineups (game_id, player_id, batting_order, field_position, is_starter)
            VALUES (?, ?, ?, ?, ?)
            """,
            (int(game_id), int(pid), int(order), pos, starter),
        )

    if own_conn:
        conn.commit()
        conn.close()


def get_game_lineup_df(game_id):
    return query_df(
        """
        SELECT gl.id AS lineup_id, gl.game_id, gl.player_id, gl.batting_order,
               gl.field_position, gl.is_starter, p.number, p.name, p.default_position
        FROM game_lineups gl
        JOIN players p ON gl.player_id = p.id
        WHERE gl.game_id = ? AND p.active = 1
        ORDER BY gl.batting_order ASC, gl.player_id ASC
        """,
        (int(game_id),),
    )


def apply_player_swap(game_id, p1_id, p2_id, swap_order=True, target_pos_for_p2=None):
    if p1_id == p2_id:
        return
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    r1 = c.execute(
        "SELECT batting_order, field_position, is_starter FROM game_lineups WHERE game_id=? AND player_id=?",
        (int(game_id), int(p1_id)),
    ).fetchone()
    r2 = c.execute(
        "SELECT batting_order, field_position, is_starter FROM game_lineups WHERE game_id=? AND player_id=?",
        (int(game_id), int(p2_id)),
    ).fetchone()
    if not r1 or not r2:
        conn.close()
        return

    o1, pos1, st1 = r1
    o2, pos2, st2 = r2

    new_o1, new_o2 = (o2, o1) if swap_order else (o1, o2)

    if target_pos_for_p2 and target_pos_for_p2 in FIELD_POSITIONS:
        holder = c.execute(
            "SELECT player_id FROM game_lineups WHERE game_id=? AND field_position=? AND player_id NOT IN (?, ?)",
            (int(game_id), target_pos_for_p2, int(p1_id), int(p2_id)),
        ).fetchone()
        if holder:
            fallback_pos = pos2 if pos2 in FIELD_POSITIONS else "BENCH"
            c.execute(
                "UPDATE game_lineups SET field_position=?, is_starter=? WHERE game_id=? AND player_id=?",
                (fallback_pos, 1 if fallback_pos in FIELD_POSITIONS else 0, int(game_id), int(holder[0])),
            )
        new_pos2 = target_pos_for_p2
        new_pos1 = pos2 if pos2 != target_pos_for_p2 else "BENCH"
    else:
        new_pos1, new_pos2 = pos2, pos1

    new_st1 = 1 if new_pos1 in FIELD_POSITIONS else 0
    new_st2 = 1 if new_pos2 in FIELD_POSITIONS else 0

    c.execute(
        "UPDATE game_lineups SET batting_order=?, field_position=?, is_starter=? WHERE game_id=? AND player_id=?",
        (int(new_o1), new_pos1, new_st1, int(game_id), int(p1_id)),
    )
    c.execute(
        "UPDATE game_lineups SET batting_order=?, field_position=?, is_starter=? WHERE game_id=? AND player_id=?",
        (int(new_o2), new_pos2, new_st2, int(game_id), int(p2_id)),
    )
    conn.commit()
    conn.close()


def assign_position_without_lock(game_id, player_id, new_pos):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    old_pos = c.execute(
        "SELECT field_position FROM game_lineups WHERE game_id=? AND player_id=?",
        (int(game_id), int(player_id)),
    ).fetchone()
    if not old_pos:
        conn.close()
        return
    old_pos = old_pos[0]

    if new_pos in FIELD_POSITIONS:
        conflict = c.execute(
            "SELECT player_id FROM game_lineups WHERE game_id=? AND field_position=? AND player_id!=?",
            (int(game_id), new_pos, int(player_id)),
        ).fetchone()
        if conflict:
            fallback = old_pos if old_pos in FIELD_POSITIONS else "BENCH"
            c.execute(
                "UPDATE game_lineups SET field_position=?, is_starter=? WHERE game_id=? AND player_id=?",
                (fallback, 1 if fallback in FIELD_POSITIONS else 0, int(game_id), int(conflict[0])),
            )

    c.execute(
        "UPDATE game_lineups SET field_position=?, is_starter=? WHERE game_id=? AND player_id=?",
        (new_pos, 1 if new_pos in FIELD_POSITIONS else 0, int(game_id), int(player_id)),
    )
    conn.commit()
    conn.close()


def undo_last_batting(game_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    row = c.execute(
        """
        SELECT b.id, p.number, p.name, b.result
        FROM batting_logs b
        LEFT JOIN players p ON b.player_id = p.id
        WHERE b.game_id=?
        ORDER BY b.id DESC LIMIT 1
        """,
        (int(game_id),),
    ).fetchone()
    if row:
        c.execute("DELETE FROM batting_logs WHERE id=?", (row[0],))
        conn.commit()
    conn.close()
    return row


def calc_batting_stats(players_df, start_date=None, end_date=None, game_ids=None):
    if game_ids is not None:
        if len(game_ids) == 0:
            logs = pd.DataFrame(columns=["player_id", "result", "rbi"])
        else:
            ph = ",".join("?" * len(game_ids))
            logs = query_df(f"SELECT * FROM batting_logs WHERE game_id IN ({ph})", tuple(int(x) for x in game_ids))
    else:
        logs = query_df(
            "SELECT * FROM batting_logs WHERE game_date BETWEEN ? AND ?",
            (str(start_date), str(end_date)),
        )

    rows = []
    for _, p in players_df.iterrows():
        pid = int(p["player_id"] if "player_id" in p else p["id"])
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
            "player_id": pid,
            "棒次": int(p["batting_order"]) if "batting_order" in p else int(p["default_order"]),
            "背號": p["number"],
            "球員": p["name"],
            "守位": p["field_position"] if "field_position" in p else p["default_position"],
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


def calc_fielding_stats(players_df, start_date=None, end_date=None, game_ids=None):
    if game_ids is not None:
        if len(game_ids) == 0:
            logs = pd.DataFrame(columns=["player_id", "event"])
        else:
            ph = ",".join("?" * len(game_ids))
            logs = query_df(f"SELECT * FROM fielding_logs WHERE game_id IN ({ph})", tuple(int(x) for x in game_ids))
    else:
        logs = query_df(
            "SELECT * FROM fielding_logs WHERE game_date BETWEEN ? AND ?",
            (str(start_date), str(end_date)),
        )

    rows = []
    for _, p in players_df.iterrows():
        pid = int(p["player_id"] if "player_id" in p else p["id"])
        g = logs[logs["player_id"] == pid] if not logs.empty else pd.DataFrame()
        po = int((g["event"] == "PO").sum()) if len(g) else 0
        a = int((g["event"] == "A").sum()) if len(g) else 0
        e = int((g["event"] == "E").sum()) if len(g) else 0
        tc = po + a + e
        fpct = f"{(po + a) / tc:.3f}" if tc > 0 else "-"
        rows.append({
            "player_id": pid,
            "守位": p["field_position"] if "field_position" in p else p["default_position"],
            "背號": p["number"],
            "球員": p["name"],
            "TC": tc,
            "PO": po,
            "A": a,
            "E": e,
            "FPCT": fpct,
        })
    return pd.DataFrame(rows)


def render_field_svg(lineup_df):
    coords = json.loads("""
    {
        "P": [250, 325], "C": [250, 415],
        "1B": [345, 305], "2B": [300, 225],
        "SS": [200, 225], "3B": [155, 305],
        "LF": [105, 165], "SF": [195, 145],
        "CF": [250, 95], "RF": [395, 165]
    }
    """)
    pos_map = {
        row["field_position"]: f"{row['batting_order']}棒 {row['number']} {row['name']}"
        for _, row in lineup_df.iterrows()
        if row["field_position"] in coords
    }

    badges = []
    for pos, (x, y) in coords.items():
        label = pos_map.get(pos, "空缺")
        badges.append(
            f'<g transform="translate({x}, {y})">'
            f'<rect x="-54" y="-17" width="108" height="34" rx="17" fill="#0f172a" stroke="#f8fafc" stroke-width="2" opacity="0.96"/>'
            f'<text x="0" y="-2" text-anchor="middle" fill="#facc15" font-size="10" font-weight="bold" font-family="sans-serif">{pos}</text>'
            f'<text x="0" y="12" text-anchor="middle" fill="#ffffff" font-size="10.5" font-family="sans-serif">{label}</text>'
            f'</g>'
        )

    return (
        '<div style="display:flex; justify-content:center; background:#f8fafc; border-radius:16px; padding:10px; border:1px solid #e2e8f0;">'
        '<svg viewBox="0 0 500 460" width="100%" style="max-width:520px; height:auto;">'
        '<path d="M 250 435 L 35 220 A 305 305 0 0 1 465 220 Z" fill="#2e7d32" stroke="#ffffff" stroke-width="3"/>'
        '<path d="M 250 410 L 140 300 A 155 155 0 0 1 360 300 Z" fill="#c68642"/>'
        '<polygon points="250,385 180,315 250,245 320,315" fill="#388e3c"/>'
        '<rect x="243" y="388" width="14" height="14" fill="#ffffff" transform="rotate(45 250 395)"/>'
        '<rect x="330" y="298" width="14" height="14" fill="#ffffff" transform="rotate(45 337 305)"/>'
        '<rect x="243" y="220" width="14" height="14" fill="#ffffff" transform="rotate(45 250 227)"/>'
        '<rect x="156" y="298" width="14" height="14" fill="#ffffff" transform="rotate(45 163 305)"/>'
        '<circle cx="250" cy="315" r="14" fill="#c68642"/>'
        '<rect x="241" y="313" width="18" height="4" fill="#ffffff"/>'
        + "".join(badges)
        + "</svg></div>"
    )


init_db()
today = date.today()

if "active_game_id" not in st.session_state:
    g0 = query_df("SELECT id FROM games ORDER BY game_date DESC, id DESC LIMIT 1")
    st.session_state.active_game_id = int(g0.iloc[0]["id"]) if not g0.empty else 1
if "batter_idx" not in st.session_state:
    st.session_state.batter_idx = 0
if "swap_pick_a" not in st.session_state:
    st.session_state.swap_pick_a = None
if "swap_pick_b" not in st.session_state:
    st.session_state.swap_pick_b = None

st.title("⚾ 壘球戰術板 & 本場攻守記錄")

# ----------------------------
# 步驟 1：先選比賽日期 / 場次 / 對手
# ----------------------------
games_df = query_df("SELECT * FROM games ORDER BY game_date DESC, id DESC")
game_labels = {
    f"{r['game_date']}｜vs {r['opponent']}（{r['venue'] or '未填場地'}）#{int(r['id'])}": int(r["id"])
    for _, r in games_df.iterrows()
}
current_label = next((k for k, v in game_labels.items() if v == st.session_state.active_game_id), list(game_labels.keys())[0])

g_col1, g_col2 = st.columns([3, 1])
picked_label = g_col1.selectbox("1. 選擇本場比賽（日期 / 對手 / 場地）", list(game_labels.keys()), index=list(game_labels.keys()).index(current_label))
game_id = game_labels[picked_label]
st.session_state.active_game_id = game_id
ensure_game_lineup(game_id)

game_row = games_df[games_df["id"] == game_id].iloc[0]
game_date_str = game_row["game_date"]

with g_col2:
    with st.popover("➕ 新增比賽場次", use_container_width=True):
        ng_date = st.date_input("比賽日期", value=today, key="ng_date")
        ng_opp = st.text_input("對手名稱", key="ng_opp")
        ng_venue = st.text_input("球場/場地", key="ng_venue")
        if st.button("建立並切入本場", type="primary", use_container_width=True):
            if ng_opp.strip():
                exec_sql(
                    "INSERT INTO games (game_date, opponent, venue) VALUES (?, ?, ?)",
                    (str(ng_date), ng_opp.strip(), ng_venue.strip()),
                )
                new_id = int(query_df("SELECT last_insert_rowid() AS id").iloc[0]["id"])
                ensure_game_lineup(new_id)
                st.session_state.active_game_id = new_id
                st.rerun()

lineup_df = get_game_lineup_df(game_id)
game_bat_stats = calc_batting_stats(lineup_df, game_ids=[game_id])
game_fld_stats = calc_fielding_stats(lineup_df, game_ids=[game_id])

tab_game, tab_stats, tab_edit, tab_roster = st.tabs([
    "🏟️ 本場調度 & 記帳",
    "📊 統計區間與報表",
    "✏️ 本場紀錄修正",
    "👥 球員資料庫",
])

# ----------------------------
# Tab 1: 本場調度 & 記帳
# ----------------------------
with tab_game:
    col_order, col_field, col_score = st.columns([1.15, 1.45, 1.2])

    # 左：本場打擊棒次（Order）與單人守位指派
    with col_order:
        st.subheader("本場打擊棒次 (Order)")
        order_view = lineup_df[["batting_order", "number", "name", "field_position", "is_starter"]].merge(
            game_bat_stats[["player_id", "PA", "AVG", "OPS"]],
            left_index=False,
            right_index=False,
            how="left",
        )
        # 依 player_id 對齊
        stats_map = game_bat_stats.set_index("player_id")[["PA", "AVG", "OPS"]].to_dict("index")
        order_rows = []
        for _, r in lineup_df.iterrows():
            s = stats_map.get(int(r["player_id"]), {"PA": 0, "AVG": 0.0, "OPS": 0.0})
            order_rows.append({
                "棒次": int(r["batting_order"]),
                "背號": r["number"],
                "球員": r["name"],
                "守位": r["field_position"],
                "PA": s["PA"],
                "AVG": s["AVG"],
                "OPS": s["OPS"],
            })
        st.dataframe(pd.DataFrame(order_rows), hide_index=True, use_container_width=True)

        st.markdown("**快速指定單人守位（自動讓出原位，不卡死）**")
        p_choices = {f"{r['batting_order']}棒 {r['number']} {r['name']} ({r['field_position']})": int(r["player_id"]) for _, r in lineup_df.iterrows()}
        pick_p = st.selectbox("選擇球員", list(p_choices.keys()), key="assign_p")
        pick_pos = st.selectbox("指派守位", POS_CHOICES, key="assign_pos")
        if st.button("套用守位指派", use_container_width=True):
            assign_position_without_lock(game_id, p_choices[pick_p], pick_pos)
            st.rerun()

    # 中：視覺化球場 + 替補席圖卡互換（同步改 Order 與守位）
    with col_field:
        st.subheader("視覺化守備站位 (10人制)")
        components.html(render_field_svg(lineup_df), height=445)

        st.markdown("**圖卡互換區（先發 ↔ 替補 / 場上互調）**")
        sync_order = st.checkbox("互換時同步修改打擊棒次 (Order)", value=True)
        target_override = st.selectbox(
            "若將替補換上場，指定新守位（選「自動互換」則直接對調守位）",
            ["自動互換"] + FIELD_POSITIONS,
            key="swap_target_pos",
        )

        # 替補席圖卡列（可點選設為互換對象）
        bench_df = lineup_df[lineup_df["field_position"] == "BENCH"]
        if not bench_df.empty:
            st.caption("替補席圖卡（點擊可快速填入互換對象 B）：")
            b_cols = st.columns(min(4, len(bench_df)))
            for idx, (_, br) in enumerate(bench_df.iterrows()):
                col = b_cols[idx % len(b_cols)]
                if col.button(f"🪑 {br['number']} {br['name']}\n({br['batting_order']}棒)", key=f"bench_{br['player_id']}", use_container_width=True):
                    st.session_state.swap_pick_b = int(br["player_id"])
                    st.rerun()

        id_to_label = {int(r["player_id"]): f"{r['batting_order']}棒 {r['number']} {r['name']} [{r['field_position']}]" for _, r in lineup_df.iterrows()}
        all_pids = list(id_to_label.keys())

        if st.session_state.swap_pick_a not in all_pids and all_pids:
            st.session_state.swap_pick_a = all_pids[0]
        if st.session_state.swap_pick_b not in all_pids and len(all_pids) > 1:
            st.session_state.swap_pick_b = all_pids[1]

        sc1, sc2 = st.columns(2)
        pa = sc1.selectbox("圖卡 A（通常為場上/目標）", all_pids, index=all_pids.index(st.session_state.swap_pick_a), format_func=lambda x: id_to_label[x], key="sel_pa")
        pb = sc2.selectbox("圖卡 B（可為替補或另一位）", all_pids, index=all_pids.index(st.session_state.swap_pick_b), format_func=lambda x: id_to_label[x], key="sel_pb")
        st.session_state.swap_pick_a = pa
        st.session_state.swap_pick_b = pb

        if st.button("🔄 執行圖卡互換（更新 Order & 守位）", type="primary", use_container_width=True):
            t_pos = None if target_override == "自動互換" else target_override
            apply_player_swap(game_id, pa, pb, swap_order=sync_order, target_pos_for_p2=t_pos)
            st.toast("已完成本場圖卡互換")
            st.rerun()

    # 右：本場即時打席 & 守備記帳
    with col_score:
        st.subheader(f"本場即時記帳（{game_date_str}）")
        if lineup_df.empty:
            st.info("本場尚無名單")
        else:
            batter_pids = [int(r["player_id"]) for _, r in lineup_df.iterrows()]
            batter_labels = [f"{r['batting_order']}棒 {r['number']} {r['name']} ({r['field_position']})" for _, r in lineup_df.iterrows()]
            st.session_state.batter_idx = st.session_state.batter_idx % len(batter_pids)

            nav1, nav2, nav3 = st.columns([1, 4, 1])
            if nav1.button("⬅️", use_container_width=True):
                st.session_state.batter_idx = (st.session_state.batter_idx - 1) % len(batter_pids)
                st.rerun()
            sel_idx = nav2.selectbox(
                "目前打者",
                range(len(batter_pids)),
                index=st.session_state.batter_idx,
                format_func=lambda i: batter_labels[i],
                label_visibility="collapsed",
            )
            st.session_state.batter_idx = sel_idx
            if nav3.button("➡️", use_container_width=True):
                st.session_state.batter_idx = (st.session_state.batter_idx + 1) % len(batter_pids)
                st.rerun()

            auto_next = st.checkbox("記完自動跳下一棒", value=True)
            rbi_val = st.number_input("打點 (RBI)", min_value=0, max_value=4, value=0, step=1)
            note_val = st.text_input("備註（選填）", key="game_bat_note")

            def record_bat(res):
                exec_sql(
                    "INSERT INTO batting_logs (game_id, game_date, player_id, result, rbi, note) VALUES (?, ?, ?, ?, ?, ?)",
                    (game_id, game_date_str, batter_pids[st.session_state.batter_idx], res, int(rbi_val), note_val),
                )
                if auto_next:
                    st.session_state.batter_idx = (st.session_state.batter_idx + 1) % len(batter_pids)
                st.toast(f"已記錄：{res}")
                st.rerun()

            r1 = st.columns(5)
            for i, res in enumerate(["1B", "2B", "3B", "HR", "BB"]):
                if r1[i].button(res, use_container_width=True):
                    record_bat(res)
            r2 = st.columns(5)
            for i, res in enumerate(["HBP", "SO", "GO/FO", "SF", "ROE"]):
                if r2[i].button(res, use_container_width=True):
                    record_bat(res)

            if st.button("↩️ 復原本場上一筆打擊", use_container_width=True):
                removed = undo_last_batting(game_id)
                if removed:
                    st.toast(f"已復原：{removed[1]} {removed[2]}（{removed[3]}）")
                st.rerun()

            st.divider()
            st.subheader("本場守備事件")
            f_map = {f"{r['field_position']} - {r['number']} {r['name']}": int(r["player_id"]) for _, r in lineup_df.iterrows()}
            f_pick = st.selectbox("守備球員", list(f_map.keys()), key="game_fielder")
            fc = st.columns(3)
            for i, (lbl, code) in enumerate([("刺殺 PO", "PO"), ("助殺 A", "A"), ("失誤 E", "E")]):
                if fc[i].button(lbl, use_container_width=True):
                    exec_sql(
                        "INSERT INTO fielding_logs (game_id, game_date, player_id, event, note) VALUES (?, ?, ?, ?, ?)",
                        (game_id, game_date_str, f_map[f_pick], code, ""),
                    )
                    st.toast(f"已記錄：{f_pick} → {code}")
                    st.rerun()

            st.dataframe(game_fld_stats[["守位", "球員", "TC", "PO", "A", "E", "FPCT"]], hide_index=True, use_container_width=True)

# ----------------------------
# Tab 2: 獨立「統計區間與報表」頁面
# ----------------------------
with tab_stats:
    st.subheader("自選日期區間 / 多場次打擊與守備統計")
    q1, q2, q3, q4, q5 = st.columns([1, 1, 1, 1.3, 1.3])
    if "stats_range" not in st.session_state:
        st.session_state.stats_range = (date(today.year, 1, 1), today)

    if q1.button("本年度", use_container_width=True):
        st.session_state.stats_range = (date(today.year, 1, 1), today)
        st.rerun()
    if q2.button("近 30 天", use_container_width=True):
        st.session_state.stats_range = (today - timedelta(days=30), today)
        st.rerun()
    if q3.button("全部歷史", use_container_width=True):
        st.session_state.stats_range = (date(2000, 1, 1), today)
        st.rerun()

    s_start = q4.date_input("開始日期", value=st.session_state.stats_range[0], key="s_start")
    s_end = q5.date_input("結束日期", value=st.session_state.stats_range[1], key="s_end")
    if s_start > s_end:
        st.error("開始日期不能晚於結束日期")
        s_start, s_end = s_end, s_start
    st.session_state.stats_range = (s_start, s_end)

    players_master = query_df("SELECT id AS player_id, number, name, default_position, default_order FROM players ORDER BY default_order ASC")
    range_bat = calc_batting_stats(players_master, start_date=s_start, end_date=s_end)
    range_fld = calc_fielding_stats(players_master, start_date=s_start, end_date=s_end)

    st.markdown(f"**打擊率與進階統計（{s_start} ~ {s_end}）**")
    st.dataframe(range_bat.drop(columns=["player_id"]), hide_index=True, use_container_width=True)

    st.markdown(f"**守備統計（{s_start} ~ {s_end}）**")
    st.dataframe(range_fld.drop(columns=["player_id"]), hide_index=True, use_container_width=True)

    dl1, dl2 = st.columns(2)
    dl1.download_button(
        "下載區間打擊 CSV",
        data=range_bat.drop(columns=["player_id"]).to_csv(index=False).encode("utf-8-sig"),
        file_name=f"batting_{s_start}_{s_end}.csv",
        mime="text/csv",
        use_container_width=True,
    )
    try:
        with open(DB_PATH, "rb") as f:
            dl2.download_button(
                "下載 SQLite 備份 (.db)",
                data=f.read(),
                file_name=f"softball_backup_{today}.db",
                mime="application/octet-stream",
                use_container_width=True,
            )
    except FileNotFoundError:
        pass

# ----------------------------
# Tab 3: 本場紀錄修正
# ----------------------------
with tab_edit:
    st.subheader(f"本場打擊紀錄修正（場次 #{game_id}）")
    logs_df = query_df(
        """
        SELECT b.id, b.game_date, b.player_id, p.number, p.name, b.result, b.rbi, b.note
        FROM batting_logs b
        LEFT JOIN players p ON b.player_id = p.id
        WHERE b.game_id = ?
        ORDER BY b.id DESC
        """,
        (int(game_id),),
    )
    if logs_df.empty:
        st.info("本場尚無打擊紀錄")
    else:
        st.dataframe(logs_df, hide_index=True, use_container_width=True)
        target_id = st.selectbox("選擇要修改或刪除的紀錄 ID", logs_df["id"].tolist())
        row = logs_df[logs_df["id"] == target_id].iloc[0]

        all_p = query_df("SELECT id, number, name FROM players ORDER BY default_order ASC")
        p_map = {f"{r['number']} {r['name']}": int(r["id"]) for _, r in all_p.iterrows()}
        p_keys = list(p_map.keys())
        cur_key = next((k for k, v in p_map.items() if v == int(row["player_id"])), p_keys[0])

        with st.form("edit_game_bat"):
            c1, c2, c3, c4 = st.columns([2, 1.2, 1, 2])
            np_key = c1.selectbox("球員", p_keys, index=p_keys.index(cur_key))
            n_res = c2.selectbox("結果", BAT_RESULTS, index=BAT_RESULTS.index(row["result"]) if row["result"] in BAT_RESULTS else 0)
            n_rbi = c3.number_input("RBI", min_value=0, max_value=4, value=int(row["rbi"]))
            n_note = c4.text_input("備註", value=row["note"] or "")

            s1, s2 = st.columns(2)
            if s1.form_submit_button("儲存修改", type="primary", use_container_width=True):
                exec_sql(
                    "UPDATE batting_logs SET player_id=?, result=?, rbi=?, note=? WHERE id=?",
                    (p_map[np_key], n_res, int(n_rbi), n_note, int(target_id)),
                )
                st.rerun()
            if s2.form_submit_button("刪除紀錄", use_container_width=True):
                exec_sql("DELETE FROM batting_logs WHERE id=?", (int(target_id),))
                st.rerun()

# ----------------------------
# Tab 4: 球員資料庫
# ----------------------------
with tab_roster:
    st.subheader("新增球員至資料庫")
    with st.form("add_player", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        num = c1.text_input("背號（如 #25）")
        name = c2.text_input("姓名")
        dpos = c3.selectbox("預設守位", POS_CHOICES)
        dord = c4.number_input("預設棒次", min_value=1, max_value=30, value=13)
        if st.form_submit_button("新增", type="primary"):
            if num.strip() and name.strip():
                exec_sql(
                    "INSERT INTO players (number, name, default_position, default_order, active) VALUES (?, ?, ?, ?, 1)",
                    (num.strip(), name.strip(), dpos, int(dord)),
                )
                ensure_game_lineup(game_id)
                st.rerun()

    st.divider()
    st.subheader("編輯球員資料庫")
    players_db = query_df("SELECT id, number, name, default_position, default_order, active FROM players ORDER BY default_order ASC")
    edited = st.data_editor(
        players_db,
        hide_index=True,
        disabled=["id"],
        column_config={
            "default_position": st.column_config.SelectboxColumn("預設守位", options=POS_CHOICES, required=True),
            "active": st.column_config.CheckboxColumn("啟用"),
        },
        use_container_width=True,
    )
    if st.button("儲存資料庫變更", type="primary"):
        for _, r in edited.iterrows():
            exec_sql(
                "UPDATE players SET number=?, name=?, default_position=?, default_order=?, active=? WHERE id=?",
                (str(r["number"]).strip(), str(r["name"]).strip(), r["default_position"], int(r["default_order"]), int(bool(r["active"])), int(r["id"])),
            )
        ensure_game_lineup(game_id)
        st.rerun()

```
