-- 問い: 前走の着順によって、オッズの見込みと実際の勝率にずれがあるか
-- odds_pct は、単勝の差し引きを20%とみなした「オッズから見込まれる勝率」
USE keiba;

-- 1. 前走着順ごとの比較
--    前半(2010〜2016年)で調べ、日付を '2017-01-01' AND '2019-12-31' に変えて後半でも確かめる
SELECT CASE WHEN prev_finish = 1 THEN '1'
            WHEN prev_finish <= 3 THEN '2-3'
            WHEN prev_finish <= 5 THEN '4-5'
            WHEN prev_finish <= 9 THEN '6-9'
            ELSE '10+' END AS prev_grp,
       COUNT(*) AS horses,
       ROUND(AVG(win) * 100, 2) AS win_pct,
       ROUND(AVG(0.8 / win_odds) * 100, 2) AS odds_pct,
       ROUND(AVG(win * win_odds) * 100, 1) AS return_pct
FROM features
WHERE race_date BETWEEN '2010-01-01' AND '2016-12-31'
  AND is_jump = 0
  AND win_odds < 50
  AND prev_finish IS NOT NULL
GROUP BY prev_grp
ORDER BY MIN(prev_finish);

-- 2. 同じくらいのオッズの馬どうしで、前走2〜3着と6〜9着を比べる(2010〜2019年)
SELECT CASE WHEN win_odds < 3 THEN '1-3'
            WHEN win_odds < 5 THEN '3-5'
            WHEN win_odds < 10 THEN '5-10'
            WHEN win_odds < 20 THEN '10-20'
            ELSE '20-50' END AS odds_grp,
       CASE WHEN prev_finish <= 3 THEN '2-3' ELSE '6-9' END AS prev_grp,
       COUNT(*) AS horses,
       ROUND(AVG(win) * 100, 2) AS win_pct,
       ROUND(AVG(0.8 / win_odds) * 100, 2) AS odds_pct,
       ROUND(AVG(win) * 100 - AVG(0.8 / win_odds) * 100, 2) AS diff
FROM features
WHERE race_date BETWEEN '2010-01-01' AND '2019-12-31'
  AND is_jump = 0
  AND win_odds < 50
  AND (prev_finish IN (2, 3) OR prev_finish BETWEEN 6 AND 9)
GROUP BY odds_grp, prev_grp
ORDER BY MIN(win_odds), prev_grp;
