下面幫你把前面提到的修正事項一次整合進完整可執行的 `app.py`：

* **場次管理（`games` 表）**：支援建立/切換場次（避免雙重賽或盃賽混在一起），同時保留全域日期區間篩選。
* **打擊/守備語意釐清**：打擊按鈕改為 `ROE`（失誤上壘），守位重複檢查排除 `EP`，`TC == 0` 時守備率顯示 `-`。
* **場邊操作優化**：記完一筆打席後可選擇**自動跳下一棒**，並提供 **「↩️ 復原上一筆打擊紀錄」**。
* **紀錄修正升級**：打擊紀錄修改表單支援**改球員、日期、結果、RBI、備註**，也支援刪除。
* **資料庫備份**：報表分頁提供一鍵下載 `softball_tracker.db` 備份檔與 CSV。

### `app.py`（完整版）

```python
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
        "2B": (300, 225),
        "SS": (200, 225),
        "3B": (155, 305),
        "LF": (105, 165),
        "SF": (195, 145),
        "CF": (250, 95),
        "RF": (395, 165),
    }
    pos_map = {row["position"]: f"{row['number']} {row['name']}" for _, row in df.iterrows()}

    badges = ""
    for pos, (x, y) in coords.items():
        label = pos_map.get(pos, "空缺")
        badges += f"""
        <g transform="translate({x}, {y})">
            <rect x="-46" y="-16" width="92" height="32" rx="16" fill="#1e293b" stroke="#f8fafc" stroke-width="2" opacity="0.95"/>
            <text x="0" y="-2" text-anchor="middle" fill="#facc15" font-size="10" font-weight="bold" font-family="sans-serif">{pos}</text>
            <text x="0" y="11" text-anchor="middle" fill="#ffffff" font-size="11" font-family="sans-serif">{label}</text>
        </g>
        """

    return f"""
    <div style="display:flex; justify-content:center; background:#f8fafc; border-radius:16px; padding:12px; border:1px solid #e2e8f0;">
    <svg viewBox="0 0 500 460" width="100%" style="max-width:520px; height:auto;">
        <path d="M 250 435 L 35 220 A 305 305 0 0 1 465 220 Z" fill="#2e7d32" stroke="#ffffff" stroke-width="3"/>
        <path d="M 250 410 L 140 300 A 155 155 0 0 1 360 300 Z" fill="#c68642"/>
        <polygon points="250,385 180,315 250,245 320,315" fill="#388e3c"/>
        <rect x="243" y="388" width="14" height="14" fill="#ffffff" transform="rotate(45 250 395)"/>
        <rect x="330" y="298" width="14" height="14" fill="#ffffff" transform="rotate(45 337 305)"/>
        <rect x="243" y="220" width="14" height="14" fill="#ffffff" transform="rotate(45 250 227)"/>
        <rect x="156" y="298" width="14" height="14" fill="#ffffff" transform="rotate(45 163 305)"/>
        <circle cx="250" cy="315" r="14" fill="#c68642"/>
        <rect x="241" y="313" width="18" height="4" fill="#ffffff"/>
        {badges}
    </svg>
    </div>
    """


# ----------------------------
# 2. 主畫面與全域篩選
# ----------------------------
init_db()
st.title("⚾ 壘球戰術板 & 攻守數據記錄")

today = date.today()
if "date_range" not in st.session_state:
    st.session_state.date_range = (date(today.year, 1, 1), today)
if "batter_idx" not in st.session_state:
    st.session_state.batter_idx = 0

games_df = query_df("SELECT * FROM games ORDER BY game_date DESC, id DESC")
game_choices = {"全部場次（依日期區間）": None}
for _, g in games_df.iterrows():
    game_choices[f"#{g['id']} {g['game_date']} vs {g['opponent']}"] = int(g["id"])

with st.expander("📅 場次與統計區間設定", expanded=True):
    top_g1, top_g2 = st.columns([2, 1])
    selected_game_label = top_g1.selectbox("統計模式 / 單場篩選", list(game_choices.keys()))
    selected_game_id = game_choices[selected_game_label]

    with top_g2:
        with st.popover("➕ 新增比賽場次"):
            new_g_date = st.date_input("日期", value=today, key="new_g_date")
            new_opp = st.text_input("對手名稱", key="new_opp")
            new_venue = st.text_input("球場", key="new_venue")
            if st.button("建立場次", type="primary"):
                if new_opp.strip():
                    exec_sql(
                        "INSERT INTO games (game_date, opponent, venue) VALUES (?, ?, ?)",
                        (str(new_g_date), new_opp.strip(), new_venue.strip()),
                    )
                    st.rerun()

    if selected_game_id is None:
        q1, q2, q3, q4, q5 = st.columns([1, 1, 1, 1.3, 1.3])
        if q1.button("本年度", use_container_width=True):
            st.session_state.date_range = (date(today.year, 1, 1), today)
            st.rerun()
        if q2.button("近 30 天", use_container_width=True):
            st.session_state.date_range = (today - timedelta(days=30), today)
            st.rerun()
        if q3.button("全部紀錄", use_container_width=True):
            st.session_state.date_range = (date(2000, 1, 1), today)
            st.rerun()

        start_d = q4.date_input("開始日期", value=st.session_state.date_range[0])
        end_d = q5.date_input("結束日期", value=st.session_state.date_range[1])
        if start_d > end_d:
            st.error("開始日期不能晚於結束日期")
            start_d, end_d = end_d, start_d
        st.session_state.date_range = (start_d, end_d)
    else:
        g_row = games_df[games_df["id"] == selected_game_id].iloc[0]
        start_d = end_d = date.fromisoformat(g_row["game_date"])
        st.caption(f"目前檢視單場：{g_row['game_date']} vs {g_row['opponent']}（{g_row['venue'] or '未填球場'}）")

players_all = query_df("SELECT * FROM players ORDER BY batting_order ASC, id ASC")
players_active = players_all[players_all["active"] == 1].copy().reset_index(drop=True)

bat_df = calc_batting_stats(players_active, start_d, end_d, selected_game_id)
fld_df = calc_fielding_stats(players_active, start_d, end_d, selected_game_id)

tab_board, tab_stats, tab_edit_logs, tab_roster = st.tabs([
    "🏟️ 戰術板 & 即時記帳",
    "📊 區間/單場報表",
    "✏️ 修改/刪除紀錄",
    "👥 球員資料庫",
])

# ----------------------------
# Tab 1: 戰術板 & 即時記帳
# ----------------------------
with tab_board:
    col_left, col_center, col_right = st.columns([1.15, 1.35, 1.25])

    with col_left:
        st.subheader("打擊棒次")
        st.dataframe(
            bat_df[["棒次", "背號", "球員", "守位", "PA", "AVG", "OPS"]],
            hide_index=True,
            use_container_width=True,
        )

        if len(players_active) >= 2:
            st.markdown("**快速互換棒次**")
            options = {f"{r['batting_order']}棒 {r['number']} {r['name']}": int(r["id"]) for _, r in players_active.iterrows()}
            c1, c2 = st.columns(2)
            b1 = c1.selectbox("球員 A", list(options.keys()), key="b1")
            b2 = c2.selectbox("球員 B", list(options.keys()), index=1, key="b2")
            if st.button("互換棒次", use_container_width=True):
                if options[b1] != options[b2]:
                    swap_batting_order(options[b1], options[b2])
                    st.rerun()

    with col_center:
        st.subheader("守備位置視覺化 (10人制)")
        non_ep = players_active[players_active["position"] != "EP"]
        dup_pos = non_ep["position"].value_counts()
        dup_pos = dup_pos[dup_pos > 1]
        if not dup_pos.empty:
            st.warning(f"守位重複：{', '.join(dup_pos.index.tolist())}")

        components.html(render_field_svg(players_active), height=455)

        if len(players_active) >= 2:
            pos_options = {f"{r['position']} - {r['number']} {r['name']}": int(r["id"]) for _, r in players_active.iterrows()}
            s1, s2 = st.columns(2)
            p1 = s1.selectbox("守位 A", list(pos_options.keys()), key="p1")
            p2 = s2.selectbox("守位 B", list(pos_options.keys()), index=1, key="p2")
            if st.button("執行換位", type="primary", use_container_width=True):
                if pos_options[p1] != pos_options[p2]:
                    swap_positions(pos_options[p1], pos_options[p2])
                    st.rerun()

    with col_right:
        st.subheader("即時打席記錄")
        if players_active.empty:
            st.info("目前沒有啟用中的球員")
        else:
            batter_labels = [f"{r['batting_order']}棒 {r['number']} {r['name']}" for _, r in players_active.iterrows()]
            batter_ids = [int(r["id"]) for _, r in players_active.iterrows()]
            pos_options = {f"{r['position']} - {r['number']} {r['name']}": int(r["id"]) for _, r in players_active.iterrows()}

            st.session_state.batter_idx = st.session_state.batter_idx % len(batter_labels)

            log_game_options = {f"#{g['id']} {g['game_date']} vs {g['opponent']}": (int(g["id"]), g["game_date"]) for _, g in games_df.iterrows()}
            chosen_game_label = st.selectbox("記錄所屬場次", list(log_game_options.keys()), key="log_game")
            log_gid, log_gdate = log_game_options[chosen_game_label]

            c_nav1, c_nav2, c_nav3 = st.columns([1, 3, 1])
            if c_nav1.button("⬅️", use_container_width=True, help="上一棒"):
                st.session_state.batter_idx = (st.session_state.batter_idx - 1) % len(batter_labels)
                st.rerun()
            selected_idx = c_nav2.selectbox(
                "目前打者",
                range(len(batter_labels)),
                index=st.session_state.batter_idx,
                format_func=lambda i: batter_labels[i],
                label_visibility="collapsed",
            )
            st.session_state.batter_idx = selected_idx
            if c_nav3.button("➡️", use_container_width=True, help="下一棒"):
                st.session_state.batter_idx = (st.session_state.batter_idx + 1) % len(batter_labels)
                st.rerun()

            auto_advance = st.checkbox("記完自動跳下一棒", value=True)
            rbi_val = st.number_input("打點 (RBI)", min_value=0, max_value=4, value=0, step=1)
            note_val = st.text_input("備註（選填）", key="bat_note")

            def record_bat(res):
                exec_sql(
                    "INSERT INTO batting_logs (game_id, game_date, player_id, result, rbi, note) VALUES (?, ?, ?, ?, ?, ?)",
                    (log_gid, log_gdate, batter_ids[st.session_state.batter_idx], res, int(rbi_val), note_val),
                )
                if auto_advance:
                    st.session_state.batter_idx = (st.session_state.batter_idx + 1) % len(batter_labels)
                st.toast(f"已記錄 {res}")
                st.rerun()

            cols_r1 = st.columns(5)
            for i, res in enumerate(["1B", "2B", "3B", "HR", "BB"]):
                if cols_r1[i].button(res, use_container_width=True):
                    record_bat(res)

            cols_r2 = st.columns(5)
            for i, res in enumerate(["HBP", "SO", "GO/FO", "SF", "ROE"]):
                if cols_r2[i].button(res, use_container_width=True):
                    record_bat(res)

            if st.button("↩️ 復原上一筆打擊紀錄", use_container_width=True):
                removed = undo_last_batting()
                if removed:
                    st.toast(f"已復原：{removed[1]} {removed[2]}（{removed[3]}）")
                st.rerun()

            st.divider()
            st.subheader("守備事件記錄")
            fielder_label = st.selectbox("選擇守備球員", list(pos_options.keys()), key="fielder")
            f_cols = st.columns(3)
            for i, (lbl, code) in enumerate([("刺殺 PO", "PO"), ("助殺 A", "A"), ("失誤 E", "E")]):
                if f_cols[i].button(lbl, use_container_width=True):
                    exec_sql(
                        "INSERT INTO fielding_logs (game_id, game_date, player_id, event, note) VALUES (?, ?, ?, ?, ?)",
                        (log_gid, log_gdate, pos_options[fielder_label], code, ""),
                    )
                    st.toast(f"已記錄 {fielder_label} → {code}")
                    st.rerun()

# ----------------------------
# Tab 2: 區間/單場報表 & 備份
# ----------------------------
with tab_stats:
    st.subheader("打擊數據統計")
    st.dataframe(bat_df.drop(columns=["id"]), hide_index=True, use_container_width=True)

    c_dl1, c_dl2 = st.columns(2)
    c_dl1.download_button(
        "下載打擊統計 CSV",
        data=bat_df.drop(columns=["id"]).to_csv(index=False).encode("utf-8-sig"),
        file_name=f"batting_stats_{start_d}_{end_d}.csv",
        mime="text/csv",
        use_container_width=True,
    )
    try:
        with open(DB_PATH, "rb") as f:
            c_dl2.download_button(
                "下載 SQLite 資料庫備份 (.db)",
                data=f.read(),
                file_name=f"softball_tracker_backup_{today}.db",
                mime="application/octet-stream",
                use_container_width=True,
            )
    except FileNotFoundError:
        pass

    st.divider()
    st.subheader("守備數據統計")
    st.dataframe(fld_df.drop(columns=["id"]), hide_index=True, use_container_width=True)

# ----------------------------
# Tab 3: 修改 / 刪除紀錄
# ----------------------------
with tab_edit_logs:
    st.subheader("打擊紀錄修正（可改球員、日期、結果、RBI）")
    bat_logs = query_df("""
        SELECT b.id, b.game_id, b.game_date, b.player_id, p.number, p.name, b.result, b.rbi, b.note
        FROM batting_logs b
        LEFT JOIN players p ON b.player_id = p.id
        ORDER BY b.id DESC
        LIMIT 200
    """)
    if bat_logs.empty:
        st.info("目前尚無打擊紀錄")
    else:
        st.dataframe(
            bat_logs[["id", "game_id", "game_date", "number", "name", "result", "rbi", "note"]],
            hide_index=True,
            use_container_width=True,
        )
        target_id = st.selectbox("選擇打擊紀錄 ID", bat_logs["id"].tolist())
        row = bat_logs[bat_logs["id"] == target_id].iloc[0]

        player_map = {f"{r['number']} {r['name']}": int(r["id"]) for _, r in players_all.iterrows()}
        player_keys = list(player_map.keys())
        current_p_key = next((k for k, v in player_map.items() if v == int(row["player_id"])), player_keys[0])

        with st.form("edit_batting_form"):
            c1, c2, c3, c4, c5 = st.columns([1.6, 1.2, 1.1, 0.9, 2])
            new_player = c1.selectbox("球員", player_keys, index=player_keys.index(current_p_key))
            new_date = c2.date_input("日期", value=date.fromisoformat(row["game_date"]))
            new_res = c3.selectbox(
                "結果",
                BAT_RESULTS,
                index=BAT_RESULTS.index(row["result"]) if row["result"] in BAT_RESULTS else 0,
            )
            new_rbi = c4.number_input("RBI", min_value=0, max_value=4, value=int(row["rbi"]))
            new_note = c5.text_input("備註", value=row["note"] or "")

            col_save, col_del = st.columns(2)
            if col_save.form_submit_button("儲存修改", type="primary", use_container_width=True):
                exec_sql(
                    "UPDATE batting_logs SET player_id=?, game_date=?, result=?, rbi=?, note=? WHERE id=?",
                    (player_map[new_player], str(new_date), new_res, int(new_rbi), new_note, int(target_id)),
                )
                st.success(f"已更新打擊紀錄 #{target_id}")
                st.rerun()
            if col_del.form_submit_button("刪除此筆紀錄", use_container_width=True):
                exec_sql("DELETE FROM batting_logs WHERE id=?", (int(target_id),))
                st.warning(f"已刪除打擊紀錄 #{target_id}")
                st.rerun()

    st.divider()
    st.subheader("守備紀錄刪除")
    fld_logs = query_df("""
        SELECT f.id, f.game_id, f.game_date, p.number, p.name, f.event
        FROM fielding_logs f
        LEFT JOIN players p ON f.player_id = p.id
        ORDER BY f.id DESC
        LIMIT 200
    """)
    if not fld_logs.empty:
        st.dataframe(fld_logs, hide_index=True, use_container_width=True)
        fid = st.selectbox("選擇守備紀錄 ID", fld_logs["id"].tolist())
        if st.button("刪除守備紀錄"):
            exec_sql("DELETE FROM fielding_logs WHERE id=?", (int(fid),))
            st.rerun()

# ----------------------------
# Tab 4: 球員資料庫編輯
# ----------------------------
with tab_roster:
    st.subheader("新增球員")
    with st.form("add_player_form", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        num = c1.text_input("背號（如 #25）")
        name = c2.text_input("姓名")
        pos = c3.selectbox("預設守位", POS_CHOICES)
        order = c4.number_input("棒次", min_value=1, max_value=20, value=len(players_all) + 1)
        if st.form_submit_button("新增到資料庫", type="primary"):
            if num.strip() and name.strip():
                exec_sql(
                    "INSERT INTO players (number, name, position, batting_order, active) VALUES (?, ?, ?, ?, 1)",
                    (num.strip(), name.strip(), pos, int(order)),
                )
                st.success(f"已新增 {num} {name}")
                st.rerun()
            else:
                st.error("請填寫背號與姓名")

    st.divider()
    st.subheader("編輯現有球員")
    edited_roster = st.data_editor(
        players_all[["id", "number", "name", "position", "batting_order", "active"]],
        hide_index=True,
        disabled=["id"],
        column_config={
            "position": st.column_config.SelectboxColumn("守位", options=POS_CHOICES, required=True),
            "active": st.column_config.CheckboxColumn("上場名單"),
        },
        use_container_width=True,
    )
    if st.button("儲存球員資料庫變更", type="primary"):
        for _, r in edited_roster.iterrows():
            exec_sql(
                "UPDATE players SET number=?, name=?, position=?, batting_order=?, active=? WHERE id=?",
                (
                    str(r["number"]).strip(),
                    str(r["name"]).strip(),
                    r["position"],
                    int(r["batting_order"]),
                    int(bool(r["active"])),
                    int(r["id"]),
                ),
            )
        st.success("球員資料庫已更新")
        st.rerun()

```
