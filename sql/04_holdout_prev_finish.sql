-- 最終確認: 前走着順の偏りは、まだ見ていない2020年1月〜2021年7月でも続くか
--
-- 結果を見る前に決めた基準（diff = 実際の勝率 − オッズの見込み）
--   A. 前走2〜3着の diff がマイナス
--   B. 前走6〜9着の diff がプラス
--   C. (6〜9着の diff) − (2〜3着の diff) が、偶然の幅（標準誤差の1.96倍）を超える
--
--   A・B・Cをすべて満たす → 確認できた
--   AとBだけを満たす      → 向きは同じだが、確認できたとは言えない
--   AかBを満たさない      → 確認できなかった
--
-- 1回だけ実行し、結果がどうであっても基準や条件を変えずに報告する。
USE keiba;

SELECT CASE WHEN prev_finish = 1 THEN '1'
            WHEN prev_finish <= 3 THEN '2-3'
            WHEN prev_finish <= 5 THEN '4-5'
            WHEN prev_finish <= 9 THEN '6-9'
            ELSE '10+' END AS prev_grp,
       COUNT(*) AS horses,
       ROUND(AVG(win) * 100, 2) AS win_pct,
       ROUND(AVG(0.8 / win_odds) * 100, 2) AS odds_pct,
       ROUND(AVG(win) * 100 - AVG(0.8 / win_odds) * 100, 2) AS diff,
       ROUND(AVG(win * win_odds) * 100, 1) AS return_pct
FROM features
WHERE race_date >= '2020-01-01'
  AND is_jump = 0
  AND win_odds < 50
  AND prev_finish IS NOT NULL
GROUP BY prev_grp
ORDER BY MIN(prev_finish);
