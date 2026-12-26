"""race_result から予想の材料を計算し、MySQLの keiba.features に保存する。

使い方:
    python 02_make_features.py

材料には「そのレースより前の成績」と「レース前に分かる情報」だけを使う。
何度実行してもよい（features は毎回作り直す。race_result は変更しない）。
"""
import argparse
import getpass

import mysql.connector
import pandas as pd

DATABASE = "keiba"
BATCH_SIZE = 5000

# race_result から読む列
SOURCE_COLUMNS = [
    "race_horse_id", "race_id", "race_date", "horse_name", "age", "jockey",
    "distance", "frame_no", "carried_weight", "horse_weight", "weight_diff",
    "obstacle", "finish_pos", "win_odds",
    "race_condition", "grade", "surface", "course_name", "time_sec", "last_3f",
]
NUMBER_COLUMNS = [
    "age", "distance", "frame_no", "carried_weight", "horse_weight",
    "weight_diff", "finish_pos", "win_odds", "time_sec", "last_3f",
]

# クラスを強さの順に数値にする。昔の「500万下」などは今の呼び方の段階にそろえる
CLASS_LEVELS = [
    (0, "新馬"),
    (1, "未勝利|未出走"),
    (2, "1勝クラス|[345]00万下"),
    (3, "2勝クラス|[6789]00万下|1000万下"),
    (4, "3勝クラス|1[456]00万下"),
    (5, "オープン"),
]
GRADE_LEVELS = {"L": 5, "G": 6, "G3": 6, "G2": 7, "G1": 8,
                "J.G3": 6, "J.G2": 7, "J.G1": 8}

# features の列（名前, 型, 説明）
FEATURE_COLUMNS = [
    ("race_horse_id", "CHAR(14) NOT NULL", "レース馬番ID"),
    ("race_id", "CHAR(12) NOT NULL", "レースID"),
    ("race_date", "DATE NOT NULL", "レース日付"),
    ("is_jump", "TINYINT NOT NULL", "障害レースなら1"),
    ("field_size", "TINYINT NOT NULL", "出走頭数"),
    ("past_runs", "SMALLINT NOT NULL", "これまでの出走回数（0なら初出走）"),
    ("prev_finish", "TINYINT NULL", "前走の着順"),
    ("avg_finish_5", "DOUBLE NULL", "近5走の平均着順"),
    ("days_since_prev", "INT NULL", "前走からの日数"),
    ("distance", "SMALLINT NULL", "距離(m)"),
    ("distance_diff", "SMALLINT NULL", "前走との距離の差(m)"),
    ("is_turf", "TINYINT NOT NULL", "芝なら1、ダートなら0"),
    ("class_level", "TINYINT NULL", "クラス（0新馬 1未勝利 2〜4は1〜3勝クラス 5オープン 6〜8はG3〜G1）"),
    ("class_diff", "TINYINT NULL", "前走とのクラスの差（プラスなら昇級）"),
    ("prev_margin", "DOUBLE NULL", "前走の勝ち馬とのタイム差（秒、最大5）"),
    ("avg_margin_5", "DOUBLE NULL", "近5走の勝ち馬とのタイム差の平均"),
    ("prev_last3f_diff", "DOUBLE NULL", "前走の上がり3Fとレース平均の差（マイナスほど速い）"),
    ("avg_last3f_diff_5", "DOUBLE NULL", "近5走の上がり3Fとレース平均の差の平均"),
    ("surface_runs", "SMALLINT NOT NULL", "同じ芝・ダートでの過去の出走回数"),
    ("surface_top3_rate", "DOUBLE NULL", "同じ芝・ダートでの過去の3着以内率"),
    ("course_runs", "SMALLINT NOT NULL", "同じ競馬場での過去の出走回数"),
    ("course_top3_rate", "DOUBLE NULL", "同じ競馬場での過去の3着以内率"),
    ("jockey_rides_1y", "INT NOT NULL", "騎手の過去1年の騎乗数（当日は含まない）"),
    ("jockey_win_rate_1y", "DOUBLE NULL", "騎手の過去1年の勝率（当日は含まない）"),
    ("frame_no", "TINYINT NULL", "枠番"),
    ("carried_weight", "DOUBLE NULL", "斤量"),
    ("age", "TINYINT NULL", "馬齢（2000年以前も今の数え方にそろえた）"),
    ("horse_weight", "SMALLINT NULL", "馬体重"),
    ("weight_diff", "SMALLINT NULL", "馬体重の増減"),
    ("win", "TINYINT NOT NULL", "【答え】1着なら1。予想の材料には使わない"),
    ("win_odds", "DOUBLE NOT NULL", "確定オッズ。回収率の計算用"),
]


def load_races(conn):
    cur = conn.cursor()
    # オッズがない行は、出走していない馬（取消・除外）
    cur.execute(
        f"SELECT {', '.join(SOURCE_COLUMNS)} FROM race_result"
        " WHERE win_odds IS NOT NULL"
    )
    df = pd.DataFrame(cur.fetchall(), columns=SOURCE_COLUMNS)
    cur.close()
    return df


def class_level(df):
    level = pd.Series(float("nan"), index=df.index)
    for number, pattern in CLASS_LEVELS:
        # "1500万下" が "500万下" に当たらないよう、直前が数字のものは除く
        found = df["race_condition"].str.contains(
            rf"(?<!\d)(?:{pattern})", regex=True, na=False)
        level[found] = number
    return df["grade"].map(GRADE_LEVELS).astype(float).fillna(level)


def past_average(by_horse, col):
    """今回を含まない近5走の平均（値がない回は除く）"""
    past = [by_horse[col].shift(n) for n in range(1, 6)]
    return pd.concat(past, axis=1).mean(axis=1)


def make_features(df):
    df = df.copy()
    df["race_date"] = pd.to_datetime(df["race_date"])
    for col in NUMBER_COLUMNS:
        df[col] = pd.to_numeric(df[col])

    df["is_jump"] = df["obstacle"].notna().astype(int)
    df["win"] = (df["finish_pos"] == 1).astype(int)
    df["field_size"] = df.groupby("race_id")["race_id"].transform("size")

    df["is_turf"] = (df["surface"] == "芝").astype(int)
    df["class_level"] = class_level(df)
    df["top3"] = (df["finish_pos"] <= 3).astype(int)

    # レース結果から作る値。このまま材料にはせず、下で「前走以前」の分だけ使う
    winner_time = df["time_sec"].where(df["finish_pos"] == 1)
    winner_time = winner_time.groupby(df["race_id"]).transform("min")
    df["margin_sec"] = (df["time_sec"] - winner_time).clip(0, 5)
    # 障害レースの上がりは測り方が違い、30秒未満は記録の誤りなので使わない
    last_3f = df["last_3f"].where((df["is_jump"] == 0) & (df["last_3f"] >= 30))
    df["last3f_diff"] = last_3f - last_3f.groupby(df["race_id"]).transform("mean")

    # 2000年までの馬齢は今より1歳多い数え方なので、そろえる
    year = df["race_date"].dt.year
    df["age"] = df["age"] - (year <= 2000).astype(int)

    # 馬: 同名の別馬がいるので「馬名 + 生まれ年」で区別する
    df["birth_year"] = year - df["age"]
    df = df.sort_values(["race_date", "race_horse_id"], ignore_index=True)
    horse = [df["horse_name"], df["birth_year"]]
    by_horse = df.groupby(horse)
    df["past_runs"] = by_horse.cumcount()
    df["prev_finish"] = by_horse["finish_pos"].shift(1)
    df["days_since_prev"] = (df["race_date"] - by_horse["race_date"].shift(1)).dt.days
    df["distance_diff"] = df["distance"] - by_horse["distance"].shift(1)
    df["avg_finish_5"] = past_average(by_horse, "finish_pos")
    df["class_diff"] = df["class_level"] - by_horse["class_level"].shift(1)
    df["prev_margin"] = by_horse["margin_sec"].shift(1)
    df["avg_margin_5"] = past_average(by_horse, "margin_sec")
    df["prev_last3f_diff"] = by_horse["last3f_diff"].shift(1)
    df["avg_last3f_diff_5"] = past_average(by_horse, "last3f_diff")

    # 同じ条件での実績: 今回までの合計から今回の分を引く
    for name, keys in [("surface", ["is_jump", "is_turf"]),
                       ("course", ["course_name"])]:
        same = df.groupby(horse + [df[k] for k in keys])
        runs = same.cumcount()
        top3 = same["top3"].cumsum() - df["top3"]
        df[f"{name}_runs"] = runs
        df[f"{name}_top3_rate"] = top3 / runs.where(runs > 0)

    # 騎手: 日ごとに集計し、当日を除く過去365日を合計する
    daily = (
        df.groupby(["jockey", "race_date"])["win"]
        .agg(rides="size", wins="sum")
        .reset_index()
    )
    rolled = (
        daily.set_index("race_date")
        .groupby("jockey")[["rides", "wins"]]
        .rolling("365D", closed="left")
        .sum()
        .fillna(0)
        .reset_index()
    )
    rolled["jockey_rides_1y"] = rolled["rides"].round().astype(int)
    rolled["jockey_win_rate_1y"] = rolled["wins"] / rolled["rides"].where(
        rolled["rides"] > 0
    )
    df = df.merge(
        rolled[["jockey", "race_date", "jockey_rides_1y", "jockey_win_rate_1y"]],
        on=["jockey", "race_date"], how="left", validate="many_to_one",
    )
    return df[[c[0] for c in FEATURE_COLUMNS]]


def save_features(conn, features):
    cur = conn.cursor()
    cols = ",\n".join(f"{n} {t} COMMENT '{c}'" for n, t, c in FEATURE_COLUMNS)
    # 別名のテーブルに書き、全部入ってから入れ替える
    cur.execute("DROP TABLE IF EXISTS features_new")
    cur.execute(
        f"CREATE TABLE features_new ({cols},"
        " PRIMARY KEY (race_horse_id), KEY idx_race (race_id),"
        " KEY idx_date (race_date)) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin"
    )
    names = [c[0] for c in FEATURE_COLUMNS]
    sql = "INSERT INTO features_new ({}) VALUES ({})".format(
        ", ".join(names), ", ".join(["%s"] * len(names))
    )
    for start in range(0, len(features), BATCH_SIZE):
        part = features.iloc[start:start + BATCH_SIZE].copy()
        part["race_date"] = part["race_date"].dt.strftime("%Y-%m-%d")
        part = part.astype(object).where(part.notna(), None)
        cur.executemany(sql, part.values.tolist())
        conn.commit()
        done = start + len(part)
        if done % 100_000 == 0:
            print(f"  {done:,} 行", flush=True)
    cur.execute("DROP TABLE IF EXISTS features")
    cur.execute("RENAME TABLE features_new TO features")
    cur.execute("SELECT COUNT(*) FROM features")
    count = cur.fetchone()[0]
    cur.close()
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=3306)
    parser.add_argument("--user", default="root")
    args = parser.parse_args()

    password = getpass.getpass(f"MySQL {args.user} のパスワード（表示されません）: ")
    conn = mysql.connector.connect(
        host=args.host, port=args.port, user=args.user, password=password,
        database=DATABASE, charset="utf8mb4",
    )
    try:
        print("1/3 race_result を読み込み中", flush=True)
        races = load_races(conn)
        print(f"2/3 材料を計算中（{len(races):,} 行）", flush=True)
        features = make_features(races)
        print("3/3 features に保存中", flush=True)
        count = save_features(conn, features)
        print(f"完了: 計算 {len(features):,} 行 / MySQL {count:,} 行")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
