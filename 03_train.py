"""features から各馬の勝つ確率を学習し、MySQLの keiba.predictions に保存する。

使い方:
    python 03_train.py

    2010〜2018年: 学習に使う（2017〜2018年は、オッズとの混ぜ方を決めるのにも使う）
    2019年      : 成績を見ながら調整する
    2020年以降  : 最後の答え合わせ用。予想は保存するが、成績はここでは表示しない
"""
import argparse
import getpass

import mysql.connector
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from sklearn.ensemble import HistGradientBoostingClassifier

DATABASE = "keiba"
TRAIN_START, TRAIN_END = "2010-01-01", "2018-12-31"
BLEND_START = "2017-01-01"  # ここからTRAIN_ENDまでで、オッズとの混ぜ方を決める
CHECK_START, CHECK_END = "2019-01-01", "2019-12-31"
BATCH_SIZE = 5000

# モデルの材料。オッズ(win_odds)と答え(win)は入れない（オッズは後で混ぜる）
FEATURES = [
    "field_size", "past_runs", "prev_finish", "avg_finish_5", "days_since_prev",
    "distance", "distance_diff", "jockey_rides_1y", "jockey_win_rate_1y",
    "frame_no", "carried_weight", "age", "horse_weight", "weight_diff",
    "is_turf", "class_level", "class_diff", "prev_margin", "avg_margin_5",
    "prev_last3f_diff", "avg_last3f_diff_5", "surface_runs", "surface_top3_rate",
    "course_runs", "course_top3_rate",
]
# 競馬は相手との比較なので、同じレースの平均との差も材料にする
RELATIVE = [
    "past_runs", "prev_finish", "avg_finish_5", "jockey_win_rate_1y",
    "carried_weight", "age", "horse_weight", "class_diff", "prev_margin",
    "avg_margin_5", "prev_last3f_diff", "avg_last3f_diff_5", "surface_top3_rate",
    "course_top3_rate",
]
INPUTS = FEATURES + [f"{c}_rel" for c in RELATIVE]
KEYS = ["race_horse_id", "race_id", "race_date", "win", "win_odds"]


def load_features(conn):
    cols = KEYS + FEATURES
    cur = conn.cursor()
    cur.execute(
        f"SELECT {', '.join(cols)} FROM features"
        " WHERE race_date >= %s AND is_jump = 0", (TRAIN_START,)
    )
    df = pd.DataFrame(cur.fetchall(), columns=cols)
    cur.close()
    return df


def prepare(df):
    df = df.copy()
    df["race_date"] = pd.to_datetime(df["race_date"])
    for col in FEATURES + ["win", "win_odds"]:
        df[col] = pd.to_numeric(df[col])
    df = df.sort_values(["race_date", "race_horse_id"], ignore_index=True)
    means = df.groupby("race_id")[RELATIVE].transform("mean")
    for col in RELATIVE:
        df[f"{col}_rel"] = df[col] - means[col]
    return df


def per_race(values, race_id):
    """1レースの合計が1になるようにそろえる"""
    return values / values.groupby(race_id).transform("sum")


def model_probability(train, target, inputs=INPUTS):
    """trainで学習し、targetの各馬の勝つ確率を返す"""
    model = HistGradientBoostingClassifier(
        learning_rate=0.05, max_iter=200, max_leaf_nodes=31,
        min_samples_leaf=200, early_stopping=False, random_state=0,
    )
    model.fit(train[inputs], train["win"])
    prob = pd.Series(model.predict_proba(target[inputs])[:, 1], index=target.index)
    return per_race(prob, target["race_id"])


def blend(market, model, race_id, weights):
    """オッズの確率とモデルの確率を混ぜる: オッズ^a × モデル^b をレース内でそろえる"""
    score = weights[0] * np.log(market) + weights[1] * np.log(model)
    score -= score.groupby(race_id).transform("max")
    return per_race(np.exp(score), race_id)


def find_weights(df):
    """勝ち馬に付く確率が最も高くなる混ぜ方 (a, b) を探す"""
    won = df["win"] == 1

    def loss(weights):
        prob = blend(df["market_prob"], df["model_prob"], df["race_id"], weights)
        return -np.log(prob[won]).mean()

    return minimize(loss, x0=[1.0, 0.0], method="Nelder-Mead").x


def train_and_predict(df):
    df = df.copy()
    # オッズの逆数をそろえると「みんなが考える勝つ確率」になる
    df["market_prob"] = per_race(1 / df["win_odds"], df["race_id"])
    train = df[df["race_date"].between(TRAIN_START, TRAIN_END)]

    # 混ぜ方は、モデルが学習に使っていない年で決める
    early = train[train["race_date"] < BLEND_START]
    late = train[train["race_date"] >= BLEND_START].copy()
    late["model_prob"] = model_probability(early, late)
    weights = find_weights(late)
    print(f"  混ぜ方: オッズ {weights[0]:.2f} / モデル {weights[1]:.2f}", flush=True)

    # 学習期間の全部で学習し直して、その後のレースを予想する
    pred = df[df["race_date"] > TRAIN_END].copy()
    pred["model_prob"] = model_probability(train, pred)
    pred["win_prob"] = blend(
        pred["market_prob"], pred["model_prob"], pred["race_id"], weights
    )
    pred["expected_value"] = pred["win_prob"] * pred["win_odds"]
    return pred[KEYS + ["market_prob", "model_prob", "win_prob", "expected_value"]]


def result_line(name, bets):
    if bets.empty:
        return f"{name}: 該当なし"
    back = (bets["win"] * bets["win_odds"]).mean() * 100
    return (f"{name}: {len(bets):,}頭  勝率 {bets['win'].mean() * 100:.1f}%"
            f"  回収率 {back:.1f}%")


def show_check(pred):
    check = pred[pred["race_date"].between(CHECK_START, CHECK_END)]
    if check.empty:
        print("2019年のデータがありません")
        return
    by_race = check.groupby("race_id")
    print("\n--- 2019年の成績（単勝を100円ずつ買った場合）---")
    print(result_line("1番人気を買う        ", check.loc[by_race["win_odds"].idxmin()]))
    print(result_line("モデルだけの1位を買う", check.loc[by_race["model_prob"].idxmax()]))
    print(result_line("混ぜた予想1位を買う  ", check.loc[by_race["win_prob"].idxmax()]))
    print(result_line("全部の馬を買う       ", check))
    for limit in (0.9, 1.0, 1.1, 1.2):
        bets = check[check["expected_value"] >= limit]
        print(result_line(f"期待値{limit}以上を買う  ", bets))


def save_predictions(conn, pred):
    cur = conn.cursor()
    # 別名のテーブルに書き、全部入ってから入れ替える
    cur.execute("DROP TABLE IF EXISTS predictions_new")
    cur.execute("""
        CREATE TABLE predictions_new (
          race_horse_id  CHAR(14) NOT NULL PRIMARY KEY COMMENT 'レース馬番ID',
          race_id        CHAR(12) NOT NULL COMMENT 'レースID',
          race_date      DATE     NOT NULL COMMENT 'レース日付',
          win            TINYINT  NOT NULL COMMENT '【答え】1着なら1',
          win_odds       DOUBLE   NOT NULL COMMENT '確定オッズ',
          market_prob    DOUBLE   NOT NULL COMMENT 'オッズから逆算した勝つ確率',
          model_prob     DOUBLE   NOT NULL COMMENT 'モデルだけで予想した勝つ確率',
          win_prob       DOUBLE   NOT NULL COMMENT '両方を混ぜた勝つ確率',
          expected_value DOUBLE   NOT NULL COMMENT '期待値（確率×オッズ）',
          KEY idx_race (race_id),
          KEY idx_date (race_date)
        ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""")
    out = pred.assign(race_date=pred["race_date"].dt.strftime("%Y-%m-%d"))
    names = list(out.columns)
    sql = "INSERT INTO predictions_new ({}) VALUES ({})".format(
        ", ".join(names), ", ".join(["%s"] * len(names))
    )
    rows = out.astype(object).values.tolist()
    for start in range(0, len(rows), BATCH_SIZE):
        cur.executemany(sql, rows[start:start + BATCH_SIZE])
        conn.commit()
    cur.execute("DROP TABLE IF EXISTS predictions")
    cur.execute("RENAME TABLE predictions_new TO predictions")
    cur.close()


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
        print("1/3 features を読み込み中", flush=True)
        df = prepare(load_features(conn))
        print(f"2/3 学習中（全体 {len(df):,} 行）", flush=True)
        pred = train_and_predict(df)
        print("3/3 predictions に保存中", flush=True)
        save_predictions(conn, pred)
        print(f"完了: 予想 {len(pred):,} 行")
        show_check(pred)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
