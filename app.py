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
MAX_ORDER_SLOTS = 12
EP_SLOTS = ["EP1", "EP2"]
ALL_ORDER_SLOTS = [str(i) for i in range(1, MAX_ORDER_SLOTS + 1)] + EP_SLOTS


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
            order_slot TEXT NOT NULL DEFAULT 'BENCH',
            field_position TEXT NOT NULL DEFAULT 'BENCH',
            is_starter INTEGER NOT NULL DEFAULT 1,
            UNIQUE(game_id, player_id)
        )
    """)
    # 舊資料庫相容遷移
    cols = [r[1] for r in c.execute("PRAGMA table_info(game_lineups)").fetchall()]
    if "order_slot" not in cols:
        c.execute("ALTER TABLE game_lineups ADD COLUMN order_slot TEXT NOT NULL DEFAULT 'BENCH'")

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
            ("#24", "陳傑憲", "CF", 1, 1),
            ("#98", "陳晨威", "LF", 2, 1),
            ("#77", "林安可", "RF", 3, 1),
            ("#4", "吉力吉撈・鞏冠", "1B", 4, 1),
            ("#35", "潘傑楷", "3B", 5, 1),
            ("#90", "江坤宇", "SS", 6, 1),
            ("#25", "李凱威", "2B", 7, 1),
            ("#27", "林家正", "C", 8, 1),
            ("#14", "邱智呈", "SF", 9, 1),
            ("#45", "林昱珉", "P", 10, 1),
            ("#85", "朱育賢", "EP", 11, 1),
            ("#12", "曾頌恩", "EP", 12, 1),
            ("#5", "林子偉", "BENCH", 13, 1),
            ("#18", "張育成", "BENCH", 14, 1),
            ("#60", "曾峻岳", "BENCH", 15, 1),
            ("#69", "黃子鵬", "BENCH", 16, 1),
            ("#95", "戴培峰", "BENCH", 17, 1),
            ("#83", "林立", "BENCH", 18, 1),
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
        ensure_game_lineup(gid, conn=conn)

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


def slot_to_num(slot):
    if slot in [str(i) for i in range(1, MAX_ORDER_SLOTS + 1)]:
        return int(slot)
    if slot == "EP1":
        return 91
    if slot == "EP2":
        return 92
    return 999


def ensure_game_lineup(game_id, conn=None):
    own_conn = conn is None
    if own_conn:
        conn = sqlite3.connect(DB_PATH)
    c = conn.cursor() if hasattr(conn, "cursor") else conn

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
    used_slots = {
        r[0]
        for r in c.execute(
            "SELECT order_slot FROM game_lineups WHERE game_id=? AND order_slot IN ({})".format(
                ",".join("?" * len(ALL_ORDER_SLOTS))
            ),
            (int(game_id), *ALL_ORDER_SLOTS),
        ).fetchall()
    }

    for pid, def_pos, def_order in players:
        if pid in existing:
            continue
        if def_pos in FIELD_POSITIONS and def_pos not in used_pos:
            fpos = def_pos
            used_pos.add(fpos)
            starter = 1
        else:
            fpos = "BENCH"
            starter = 0

        # 預設 1~10 棒進棒次槽位，EP1/EP2 預設留空讓使用者點選指定
        preferred_slot = str(def_order) if 1 <= int(def_order) <= 10 else None
        if preferred_slot and preferred_slot not in used_slots:
            slot = preferred_slot
            used_slots.add(slot)
        else:
            slot = "BENCH"

        c.execute(
            """
            INSERT INTO game_lineups (game_id, player_id, batting_order, order_slot, field_position, is_starter)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (int(game_id), int(pid), slot_to_num(slot), slot, fpos, starter),
        )

    if own_conn:
        conn.commit()
        conn.close()


def get_game_lineup_df(game_id):
    return query_df(
        """
        SELECT gl.id AS lineup_id, gl.game_id, gl.player_id, gl.batting_order,
               gl.order_slot, gl.field_position, gl.is_starter, p.number, p.name, p.default_position
        FROM game_lineups gl
        JOIN players p ON gl.player_id = p.id
        WHERE gl.game_id = ? AND p.active = 1
        ORDER BY gl.batting_order ASC, gl.player_id ASC
        """,
        (int(game_id),),
    )


def place_player_into_slot(game_id, player_id, target_slot):
    """將 player_id 放入 target_slot（1~12, EP1, EP2, BENCH）；若原槽位有人，原人退回 BENCH（不碰守位）。"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    cur_row = c.execute(
        "SELECT order_slot FROM game_lineups WHERE game_id=? AND player_id=?",
        (int(game_id), int(player_id)),
    ).fetchone()
    if not cur_row:
        conn.close()
        return
    old_slot = cur_row[0]

    if target_slot == "BENCH":
        c.execute(
            "UPDATE game_lineups SET order_slot='BENCH', batting_order=999 WHERE game_id=? AND player_id=?",
            (int(game_id), int(player_id)),
        )
        conn.commit()
        conn.close()
        return

    holder = c.execute(
        "SELECT player_id FROM game_lineups WHERE game_id=? AND order_slot=? AND player_id!=?",
        (int(game_id), target_slot, int(player_id)),
    ).fetchone()

    if holder:
        h_pid = int(holder[0])
        if old_slot in ALL_ORDER_SLOTS:
            c.execute(
                "UPDATE game_lineups SET order_slot=?, batting_order=? WHERE game_id=? AND player_id=?",
                (old_slot, slot_to_num(old_slot), int(game_id), h_pid),
            )
        else:
            c.execute(
                "UPDATE game_lineups SET order_slot='BENCH', batting_order=999 WHERE game_id=? AND player_id=?",
                (int(game_id), h_pid),
            )

    c.execute(
        "UPDATE game_lineups SET order_slot=?, batting_order=? WHERE game_id=? AND player_id=?",
        (target_slot, slot_to_num(target_slot), int(game_id), int(player_id)),
    )
    conn.commit()
    conn.close()


def clear_slot(game_id, target_slot):
    exec_sql(
        "UPDATE game_lineups SET order_slot='BENCH', batting_order=999 WHERE game_id=? AND order_slot=?",
        (int(game_id), target_slot),
    )


def assign_position_without_lock(game_id, player_id, new_pos):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    old = c.execute(
        "SELECT field_position FROM game_lineups WHERE game_id=? AND player_id=?",
        (int(game_id), int(player_id)),
    ).fetchone()
    if not old:
        conn.close()
        return
    old_pos = old[0]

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


def sub_bench_in_field(game_id, bench_pid, target_pos):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    holder = c.execute(
        "SELECT player_id FROM game_lineups WHERE game_id=? AND field_position=? AND player_id!=?",
        (int(game_id), target_pos, int(bench_pid)),
    ).fetchone()
    if holder:
        c.execute(
            "UPDATE game_lineups SET field_position='BENCH', is_starter=0 WHERE game_id=? AND player_id=?",
            (int(game_id), int(holder[0])),
        )
    c.execute(
        "UPDATE game_lineups SET field_position=?, is_starter=1 WHERE game_id=? AND player_id=?",
        (target_pos, int(game_id), int(bench_pid)),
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
            "棒次": p.get("order_slot", p.get("batting_order", p.get("default_order"))),
            "背號": p["number"],
            "球員": p["name"],
            "守位": p.get("field_position", p.get("default_position")),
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
            "守位": p.get("field_position", p.get("default_position")),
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
        row["field_position"]: f"{row['order_slot']} {row['number']} {row['name']}"
        for _, row in lineup_df.iterrows()
        if row["field_position"] in coords
    }

    badges = []
    for pos, (x, y) in coords.items():
        label = pos_map.get(pos, "空缺")
        badges.append(
            f'<g transform="translate({x}, {y})">'
            f'<rect x="-56" y="-17" width="112" height="34" rx="17" fill="#0f172a" stroke="#f8fafc" stroke-width="2" opacity="0.96"/>'
            f'<text x="0" y="-2" text-anchor="middle" fill="#facc15" font-size="10" font-weight="bold" font-family="sans-serif">{pos}</text>'
            f'<text x="0" y="12" text-anchor="middle" fill="#ffffff" font-size="10" font-family="sans-serif">{label}</text>'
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
if "selected_player_for_order" not in st.session_state:
    st.session_state.selected_player_for_order = None
if "selected_bench_field_pid" not in st.session_state:
    st.session_state.selected_bench_field_pid = None

st.title("壘球戰術板 & 本場攻守記錄")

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
    with st.popover("新增比賽場次", use_container_width=True):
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

lineup_df = get_game_lineup_df(game_id).reset_index(drop=True)
game_bat_stats = calc_batting_stats(lineup_df, game_ids=[game_id])
game_fld_stats = calc_fielding_stats(lineup_df, game_ids=[game_id])
stats_map = game_bat_stats.set_index("player_id")[["PA", "AVG", "OPS"]].to_dict("index")
pid_to_row = {int(r["player_id"]): r for _, r in lineup_df.iterrows()}

tab_game, tab_stats, tab_edit, tab_roster = st.tabs([
    "本場調度 & 記帳",
    "統計區間與報表",
    "本場紀錄修正",
    "球員資料庫",
])

with tab_game:
    col_order, col_field, col_score = st.columns([1.25, 1.35, 1.15])

    # 左：棒次槽位（1~12 + 預設留空的 EP1/EP2）＋替補圖卡池
    with col_order:
        st.subheader("打擊棒次槽位（含 EP 空位）")
        sel_pid = st.session_state.selected_player_for_order
        if sel_pid in pid_to_row:
            sr = pid_to_row[sel_pid]
            c_info, c_clr = st.columns([3, 1])
            c_info.info(f"已選圖卡：{sr['number']} {sr['name']}（現況：{sr['order_slot']}）→ 點下方棒次/EP 位放入")
            if c_clr.button("取消", use_container_width=True):
                st.session_state.selected_player_for_order = None
                st.rerun()
        else:
            st.caption("先點選下方「替補圖卡」或任一棒次選手，再點棒次/EP 位即可替換；點兩位棒次選手可對調。")

        slot_owner = {r["order_slot"]: r for _, r in lineup_df.iterrows() if r["order_slot"] in ALL_ORDER_SLOTS}

        def render_slot_row(slot_name, label_prefix):
            owner = slot_owner.get(slot_name)
            c_slot, c_x = st.columns([5, 1])
            if owner is not None:
                opid = int(owner["player_id"])
                s = stats_map.get(opid, {"AVG": 0.0})
                mark = "✅ " if sel_pid == opid else ""
                btn_txt = f"{mark}{label_prefix}｜{owner['number']} {owner['name']} [{owner['field_position']}]  AVG {s['AVG']:.3f}"
                if c_slot.button(btn_txt, key=f"slot_{slot_name}", use_container_width=True):
                    if sel_pid is None:
                        st.session_state.selected_player_for_order = opid
                    elif sel_pid == opid:
                        st.session_state.selected_player_for_order = None
                    else:
                        place_player_into_slot(game_id, sel_pid, slot_name)
                        st.session_state.selected_player_for_order = None
                    st.rerun()
                if c_x.button("退", key=f"clr_{slot_name}", help="退回替補圖卡池"):
                    clear_slot(game_id, slot_name)
                    if sel_pid == opid:
                        st.session_state.selected_player_for_order = None
                    st.rerun()
            else:
                empty_txt = f"➕ {label_prefix}（空缺 — 點此放入）" if sel_pid is not None else f"⬜ {label_prefix}（空缺）"
                if c_slot.button(empty_txt, key=f"slot_{slot_name}", use_container_width=True):
                    if sel_pid is not None:
                        place_player_into_slot(game_id, sel_pid, slot_name)
                        st.session_state.selected_player_for_order = None
                        st.rerun()

        for i in range(1, MAX_ORDER_SLOTS + 1):
            render_slot_row(str(i), f"{i}棒")

        st.markdown("**EP 擴充棒次位（預設可留空）**")
        for ep in EP_SLOTS:
            render_slot_row(ep, ep)

        st.divider()
        st.markdown("**替補圖卡池（其餘球員・點一下選取）**")
        bench_order_df = lineup_df[~lineup_df["order_slot"].isin(ALL_ORDER_SLOTS)]
        if bench_order_df.empty:
            st.caption("目前所有球員皆已排入棒次或 EP。")
        else:
            b_cols = st.columns(3)
            for idx, (_, br) in enumerate(bench_order_df.iterrows()):
                bpid = int(br["player_id"])
                mark = "✅ " if sel_pid == bpid else ""
                if b_cols[idx % 3].button(
                    f"{mark}{br['number']} {br['name']}\n({br['field_position']})",
                    key=f"ord_bench_{bpid}",
                    use_container_width=True,
                ):
                    st.session_state.selected_player_for_order = None if sel_pid == bpid else bpid
                    st.rerun()

    # 中：守備位置視覺化 + 替補守備換上
    with col_field:
        st.subheader("守備位置視覺化 (10人制)")
        components.html(render_field_svg(lineup_df), height=430)

        st.markdown("**守備替補席（獨立調守位，不影響棒次）**")
        bench_field_df = lineup_df[lineup_df["field_position"] == "BENCH"]
        if bench_field_df.empty:
            st.caption("目前守備替補席為空。")
        else:
            bf_cols = st.columns(min(4, len(bench_field_df)))
            for idx, (_, br) in enumerate(bench_field_df.iterrows()):
                bpid = int(br["player_id"])
                mark = "✅ " if st.session_state.selected_bench_field_pid == bpid else "🪑 "
                if bf_cols[idx % len(bf_cols)].button(
                    f"{mark}{br['number']} {br['name']}",
                    key=f"bf_{bpid}",
                    use_container_width=True,
                ):
                    st.session_state.selected_bench_field_pid = bpid
                    st.rerun()

            sel_bf = st.session_state.selected_bench_field_pid
            if sel_bf not in set(bench_field_df["player_id"].astype(int)):
                sel_bf = int(bench_field_df.iloc[0]["player_id"])
                st.session_state.selected_bench_field_pid = sel_bf
            bf_row = bench_field_df[bench_field_df["player_id"] == sel_bf].iloc[0]

            sc1, sc2 = st.columns([2.2, 1.2])
            target_fpos = sc1.selectbox(f"將 {bf_row['number']} {bf_row['name']} 換上守位", FIELD_POSITIONS, key="bf_target_pos")
            if sc2.button("確認守備替補", type="primary", use_container_width=True):
                sub_bench_in_field(game_id, sel_bf, target_fpos)
                st.session_state.selected_bench_field_pid = None
                st.rerun()

        st.markdown("**單人守位指派（自動讓出原位）**")
        p_map = {f"{r['order_slot']} {r['number']} {r['name']} ({r['field_position']})": int(r["player_id"]) for _, r in lineup_df.iterrows()}
        fc1, fc2, fc3 = st.columns([2.2, 1.2, 1])
        fp_a = fc1.selectbox("球員", list(p_map.keys()), key="fp_a")
        fp_pos = fc2.selectbox("守位", POS_CHOICES, key="fp_pos")
        if fc3.button("指派", use_container_width=True):
            assign_position_without_lock(game_id, p_map[fp_a], fp_pos)
            st.rerun()

    # 右：本場即時打席 & 守備記帳
    with col_score:
        st.subheader(f"本場即時記帳（{game_date_str}）")
        active_batters = lineup_df[lineup_df["order_slot"].isin(ALL_ORDER_SLOTS)].reset_index(drop=True)
        if active_batters.empty:
            st.info("請先在左側棒次槽位排入打者")
        else:
            batter_pids = [int(r["player_id"]) for _, r in active_batters.iterrows()]
            batter_labels = [f"{r['order_slot']} {r['number']} {r['name']} ({r['field_position']})" for _, r in active_batters.iterrows()]
            st.session_state.batter_idx = st.session_state.batter_idx % len(batter_pids)

            nav1, nav2, nav3 = st.columns([1, 4, 1])
            if nav1.button("上一棒", use_container_width=True):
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
            if nav3.button("下一棒", use_container_width=True):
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

            if st.button("復原本場上一筆打擊", use_container_width=True):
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

with tab_roster:
    st.subheader("新增球員至資料庫")
    with st.form("add_player", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        num = c1.text_input("背號（如 #25）")
        name = c2.text_input("姓名")
        dpos = c3.selectbox("預設守位", POS_CHOICES)
        dord = c4.number_input("預設棒次", min_value=1, max_value=30, value=19)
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
