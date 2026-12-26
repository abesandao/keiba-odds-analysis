-- 問い: 内枠(1〜4枠)と外枠(5〜8枠)で、回収率に差があるか
-- 前半(2010〜2016年)で調べ、日付を '2017-01-01' AND '2019-12-31' に変えて後半でも確かめる
USE keiba;

-- 1. 枠番ごとの成績
SELECT frame_no,
       COUNT(*) AS horses,
       ROUND(AVG(win) * 100, 1) AS win_pct,
       ROUND(AVG(win * win_odds) * 100, 1) AS return_pct
FROM features
WHERE race_date BETWEEN '2010-01-01' AND '2016-12-31'
  AND is_jump = 0
GROUP BY frame_no
ORDER BY frame_no;

-- 2. 競馬場と芝・ダートごとの、内枠と外枠の比較
--    大穴1頭で数字が揺れないよう、50倍未満の馬に絞る
SELECT r.course_name,
       f.is_turf,
       COUNT(*) AS horses,
       ROUND(AVG(CASE WHEN f.frame_no <= 4 THEN f.win END) * 100, 1) AS in_win,
       ROUND(AVG(CASE WHEN f.frame_no >= 5 THEN f.win END) * 100, 1) AS out_win,
       ROUND(AVG(CASE WHEN f.frame_no <= 4 THEN f.win * f.win_odds END) * 100, 1) AS in_ret,
       ROUND(AVG(CASE WHEN f.frame_no >= 5 THEN f.win * f.win_odds END) * 100, 1) AS out_ret
FROM features f
JOIN race_result r ON r.race_horse_id = f.race_horse_id
WHERE f.race_date BETWEEN '2010-01-01' AND '2016-12-31'
  AND f.is_jump = 0
  AND f.win_odds < 50
GROUP BY r.course_name, f.is_turf
ORDER BY r.course_name, f.is_turf;
