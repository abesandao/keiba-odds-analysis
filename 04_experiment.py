"""2017〜2019年の3年分で手法を比べ、表を results/ に、図を figures/ に保存する。

使い方:
    python 04_experiment.py

各年について、その年より前の9年間だけで学習する（ウォークフォワード検証）。
2020年以降は最終評価用に残してあるので、読み込んだ直後に捨てる。
"""
import argparse
import getpass
import importlib
from pathlib import Path

import matplotlib
import mysql.connector
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

base = importlib.import_module("03_train")  # 数字で始まるのでimport文では読めない

ROOT = Path(__file__).resolve().parent
YEARS = (2017, 2018, 2019)
TRAIN_YEARS = 9   # 学習に使う年数
BLEND_YEARS = 2   # そのうち、混ぜ方を決めるのに使う最後の年数
HOLDOUT_START = "2020-01-01"
BOOTSTRAP = 2000

# 基本の材料（最初に作った14個と、レース平均との差7個）
BASIC = base.FEATURES[:14] + [f"{c}_rel" for c in base.RELATIVE[:7]]

METHODS = [  # (名前, 確率の列)
    ("1番人気", "market_prob"),
    ("モデル（基本）", "basic_prob"),
    ("モデル（拡張）", "model_prob"),
    ("オッズ＋モデル", "win_prob"),
]
EV_LIMITS = (0.90, 0.95, 1.00)
BINS = [0, .01, .02, .04, .07, .1, .15, .2, .3, .4, 1]


def run_year(df, year):
    """yearのレースを、それより前のデータだけで予想する"""
    dates = df["race_date"].dt.year
    train = df[dates.between(year - TRAIN_YEARS, year - 1)]
    pred = df[dates == year].copy()

    early = train[train["race_date"].dt.year < year - BLEND_YEARS]
    late = train[train["race_date"].dt.year >= year - BLEND_YEARS].copy()
    late["model_prob"] = base.model_probability(early, late)
    weights = base.find_weights(late)

    pred["basic_prob"] = base.model_probability(train, pred, BASIC)
    pred["model_prob"] = base.model_probability(train, pred)
    pred["win_prob"] = base.blend(
        pred["market_prob"], pred["model_prob"], pred["race_id"], weights)
    pred["year"] = year
    return pred, weights


def interval(values, rng):
    """平均の95%信頼区間（レース単位のブートストラップ）"""
    values = np.asarray(values)
    means = [rng.choice(values, len(values)).mean() for _ in range(BOOTSTRAP)]
    return np.percentile(means, [2.5, 97.5])


def compare(pred, rng):
    """各レースで確率1位の単勝を買ったときの成績"""
    rows, returns, losses = [], {}, {}
    winners = pred[pred["win"] == 1]
    for name, col in METHODS:
        # 1番人気はオッズ最小の馬 = オッズの確率が最大の馬
        pick = pred.loc[pred.groupby("race_id")[col].idxmax()].set_index("race_id")
        returns[name] = pick["win"] * pick["win_odds"] * 100
        # 同着のレースは平均して1レース1つの値にする
        losses[name] = (-np.log(winners[col])).groupby(winners["race_id"]).mean()
        low, high = interval(returns[name], rng)
        rows.append({
            "手法": name, "レース数": len(pick),
            "勝率": pick["win"].mean() * 100,
            "回収率": returns[name].mean(), "回収率_下限": low, "回収率_上限": high,
            "対数損失": losses[name].mean(),
        })
        gap = returns[name] - returns["1番人気"]
        low, high = interval(gap, rng)
        rows[-1].update({"回収率の差": gap.mean(), "差_下限": low, "差_上限": high})
        gap = losses[name] - losses["1番人気"]
        low, high = interval(gap, rng)
        rows[-1].update({"対数損失の差": gap.mean(),
                         "損失差_下限": low, "損失差_上限": high})
    return pd.DataFrame(rows)


def expected_value_table(pred):
    rows = []
    for name, col in METHODS[1:]:
        value = pred[col] * pred["win_odds"]
        for limit in EV_LIMITS:
            bets = pred[value >= limit]
            rows.append({
                "手法": name, "期待値の下限": limit, "購入頭数": len(bets),
                "的中数": int(bets["win"].sum()),
                "回収率": (bets["win"] * bets["win_odds"]).mean() * 100,
            })
    return pd.DataFrame(rows)


def calibration_table(pred):
    rows = []
    for name, col in METHODS:
        for _, g in pred.groupby(pd.cut(pred[col], BINS), observed=True):
            rows.append({"手法": name, "頭数": len(g),
                         "予想した勝率": g[col].mean() * 100,
                         "実際の勝率": g["win"].mean() * 100})
    return pd.DataFrame(rows)


INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
BLUE, ORANGE = "#257de0", "#f47230"


def use_japanese_font():
    """日本語が入ったフォントを、PCにあるものから選ぶ"""
    installed = {f.name for f in font_manager.fontManager.ttflist}
    fonts = ["Yu Gothic", "Meiryo", "Hiragino Sans", "Noto Sans CJK JP"]
    plt.rcParams["font.family"] = [f for f in fonts if f in installed] or ["sans-serif"]


def style(ax):
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0)
    ax.set_axisbelow(True)


def plot_returns(table, path):
    fig, ax = plt.subplots(figsize=(8, 3.4), layout="constrained")
    y = np.arange(len(table))[::-1]
    ax.hlines(y, table["回収率_下限"], table["回収率_上限"], color=BLUE, lw=2)
    ax.plot(table["回収率"], y, "o", color=BLUE, ms=9, mec="white", mew=2)
    for yi, value in zip(y, table["回収率"]):
        ax.annotate(f"{value:.1f}%", (value, yi), xytext=(0, 9),
                    textcoords="offset points", ha="center", color=INK)
    ax.axvline(100, color=MUTED, lw=1, ls="--")
    ax.annotate("損益ゼロ", (100, 1), xycoords=("data", "axes fraction"),
                xytext=(-5, -4), textcoords="offset points",
                ha="right", va="top", color=MUTED)
    ax.set_yticks(y, table["手法"], color=INK)
    ax.set_ylim(-0.6, len(table) - 0.3)
    ax.set_xlim(65, 102)
    ax.set_xlabel("単勝回収率（%）  点は平均、線は95%信頼区間", color=MUTED)
    ax.grid(axis="x", color=GRID, lw=0.8)
    style(ax)
    ax.set_title("各レースの予想1位を買った場合の回収率（2017〜2019年）",
                 loc="left", color=INK, fontsize=12)
    fig.savefig(path, dpi=160)
    plt.close(fig)


def plot_calibration(table, path):
    fig, ax = plt.subplots(figsize=(6, 5.4), layout="constrained")
    top = table[["予想した勝率", "実際の勝率"]].max().max() * 1.08
    ax.plot([0, top], [0, top], color=MUTED, lw=1, ls="--", label="完全に正確な場合")
    for name, label, color, marker in [
        ("1番人気", "オッズから逆算", BLUE, "o"),
        ("モデル（拡張）", "モデル（拡張）", ORANGE, "s"),
    ]:
        part = table[table["手法"] == name]
        ax.plot(part["予想した勝率"], part["実際の勝率"], color=color, lw=2,
                marker=marker, ms=8, mec="white", mew=1.5, label=label)
    ax.set(xlim=(0, top), ylim=(0, top), aspect="equal")
    ax.set_xlabel("予想した勝率（%）", color=MUTED)
    ax.set_ylabel("実際の勝率（%）", color=MUTED)
    ax.grid(color=GRID, lw=0.8)
    style(ax)
    ax.legend(frameon=False, loc="upper left", labelcolor=INK)
    ax.set_title("予想した勝率と実際の勝率（2017〜2019年）",
                 loc="left", color=INK, fontsize=12)
    fig.savefig(path, dpi=160)
    plt.close(fig)


def run(df, root=ROOT):
    df = base.prepare(df[pd.to_datetime(df["race_date"]) < HOLDOUT_START])
    df["market_prob"] = base.per_race(1 / df["win_odds"], df["race_id"])
    preds, weights = [], []
    for year in YEARS:
        print(f"  {year}年を予想中", flush=True)
        pred, w = run_year(df, year)
        preds.append(pred)
        weights.append({"年": year, "オッズの重み": w[0], "モデルの重み": w[1]})
    pred = pd.concat(preds, ignore_index=True)

    rng = np.random.default_rng(0)
    parts = [("全体", pred)] + [(str(y), pred[pred["year"] == y]) for y in YEARS]
    by_year = []
    for label, part in parts:
        table = compare(part, rng)
        table.insert(0, "期間", label)
        by_year.append(table)
    tables = {
        "comparison": pd.concat(by_year, ignore_index=True),
        "blend_weights": pd.DataFrame(weights),
        "expected_value": expected_value_table(pred),
        "calibration": calibration_table(pred),
    }
    results, figures = root / "results", root / "figures"
    results.mkdir(exist_ok=True)
    figures.mkdir(exist_ok=True)
    for name, table in tables.items():
        table.round(4).to_csv(results / f"{name}.csv", index=False, encoding="utf-8-sig")

    use_japanese_font()
    plot_returns(by_year[0], figures / "return_rate.png")
    plot_calibration(tables["calibration"], figures / "calibration.png")
    return tables


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=3306)
    parser.add_argument("--user", default="root")
    args = parser.parse_args()

    password = getpass.getpass(f"MySQL {args.user} のパスワード（表示されません）: ")
    conn = mysql.connector.connect(
        host=args.host, port=args.port, user=args.user, password=password,
        database=base.DATABASE, charset="utf8mb4",
    )
    try:
        print("1/2 features を読み込み中", flush=True)
        base.TRAIN_START = f"{min(YEARS) - TRAIN_YEARS}-01-01"
        df = base.load_features(conn)
    finally:
        conn.close()
    print("2/2 実験中", flush=True)
    tables = run(df)
    print(tables["comparison"].round(2).to_string(index=False))
    print("完了: results/ と figures/ に保存しました")


if __name__ == "__main__":
    main()
