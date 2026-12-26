"""レース結果のCSVをMySQLの keiba.race_result に取り込む。

使い方:
    python 01_load_race_result.py            初回の取り込み
    python 01_load_race_result.py --replace  テーブルを空にして入れ直す
"""
import argparse
import csv
import getpass
from itertools import islice
from pathlib import Path

import mysql.connector

BASE = Path(__file__).resolve().parent
CSV_PATH = BASE / "data" / "raw" / "19860105-20210731_race_result.csv"
SQL_PATH = BASE / "sql" / "01_create_tables.sql"
DATABASE = "keiba"
BATCH_SIZE = 2000


def text(v):
    return v or None


def integer(v):
    return int(v) if v else None


def decimal(v):
    # 小数はMySQL側のDECIMALに任せるので、文字のまま渡す
    return v.replace(",", "") if v else None


def seconds(v):
    """'1:34.3' を 94.3 に変換する"""
    if not v:
        return None
    minutes, _, sec = v.rpartition(":")
    return round(int(minutes or 0) * 60 + float(sec), 1)


# (MySQLの列名, CSVの列名, 変換方法)
COLUMNS = [
    ("race_horse_id", "レース馬番ID", text),
    ("race_id", "レースID", text),
    ("race_date", "レース日付", text),
    ("meeting_no", "開催回数", integer),
    ("course_code", "競馬場コード", text),
    ("course_name", "競馬場名", text),
    ("meeting_day", "開催日数", integer),
    ("race_condition", "競争条件", text),
    ("race_no", "レース番号", integer),
    ("grade_no", "重賞回次", text),
    ("race_name", "レース名", text),
    ("grade", "リステッド・重賞競走", text),
    ("obstacle", "障害区分", text),
    ("surface", "芝・ダート区分", text),
    ("surface2", "芝・ダート区分2", text),
    ("direction", "右左回り・直線区分", text),
    ("track_type", "内・外・襷区分", text),
    ("distance", "距離(m)", integer),
    ("weather", "天候", text),
    ("going", "馬場状態1", text),
    ("going2", "馬場状態2", text),
    ("start_time", "発走時刻", text),
    ("finish_pos", "着順", integer),
    ("finish_note", "着順注記", text),
    ("frame_no", "枠番", integer),
    ("horse_no", "馬番", integer),
    ("horse_name", "馬名", text),
    ("sex", "性別", text),
    ("age", "馬齢", integer),
    ("carried_weight", "斤量", decimal),
    ("jockey", "騎手", text),
    ("time_sec", "タイム", seconds),
    ("margin", "着差", text),
    ("corner1", "1コーナー", integer),
    ("corner2", "2コーナー", integer),
    ("corner3", "3コーナー", integer),
    ("corner4", "4コーナー", integer),
    ("last_3f", "上り", decimal),
    ("win_odds", "単勝", decimal),
    ("popularity", "人気", integer),
    ("horse_weight", "馬体重", integer),
    ("weight_diff", "場体重増減", integer),  # CSVの見出しが「場」になっている
    ("region", "東西・外国・地方区分", text),
    ("trainer", "調教師", text),
    ("owner", "馬主", text),
    ("prize", "賞金(万円)", decimal),
]
DB_COLUMNS = [c[0] for c in COLUMNS] + ["race_symbols"]
INSERT_SQL = "INSERT INTO race_result ({}) VALUES ({})".format(
    ", ".join(DB_COLUMNS), ", ".join(["%s"] * len(DB_COLUMNS))
)


def make_converter(header):
    """CSVの1行を、INSERTに渡すタプルへ変換する関数を作る"""
    plan = [(header.index(name), func) for _, name, func in COLUMNS]
    symbols = [i for i, name in enumerate(header) if name.startswith("レース記号/")]

    def convert(row):
        values = [func(row[i]) for i, func in plan]
        values.append("".join(row[i] for i in symbols) or None)
        return tuple(values)

    return convert


def insert_rows(conn, rows, progress=True):
    cur = conn.cursor()
    rows = iter(rows)
    total = 0
    while batch := list(islice(rows, BATCH_SIZE)):
        cur.executemany(INSERT_SQL, batch)
        conn.commit()
        total += len(batch)
        if progress and total % 100_000 == 0:
            print(f"  {total:,} 行", flush=True)
    cur.close()
    return total


def prepare_table(conn, replace):
    """データベースとテーブルを用意する。取り込んでよければTrueを返す"""
    cur = conn.cursor()
    cur.execute(f"CREATE DATABASE IF NOT EXISTS {DATABASE} CHARACTER SET utf8mb4")
    cur.execute(f"USE {DATABASE}")
    cur.execute(SQL_PATH.read_text(encoding="utf-8"))
    cur.execute("SELECT EXISTS(SELECT 1 FROM race_result)")
    has_rows = cur.fetchone()[0]
    if has_rows and replace:
        cur.execute("TRUNCATE TABLE race_result")
    cur.close()
    return replace or not has_rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=3306)
    parser.add_argument("--user", default="root")
    parser.add_argument("--replace", action="store_true", help="空にして入れ直す")
    args = parser.parse_args()

    password = getpass.getpass(f"MySQL {args.user} のパスワード（表示されません）: ")
    conn = mysql.connector.connect(
        host=args.host, port=args.port, user=args.user, password=password,
        charset="utf8mb4",
    )
    try:
        if not prepare_table(conn, args.replace):
            print("race_result にはすでにデータがあります。")
            print("入れ直すときは --replace を付けて実行してください。")
            return
        print("取り込みを始めます（約163万行）")
        with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            convert = make_converter(next(reader))
            total = insert_rows(conn, map(convert, reader))
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM race_result")
        count = cur.fetchone()[0]
        print(f"完了: CSV {total:,} 行 / MySQL {count:,} 行")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
