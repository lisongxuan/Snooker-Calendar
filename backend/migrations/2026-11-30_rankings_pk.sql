-- 2026-11-30: rankings 主键迁移（position -> player_id）
--
-- 背景：
--   1) 上游 rankings 存在并列名次（实测 position=126 有两人），position 不能做主键；
--   2) 历史实现用 merge 留下了重复 player_id（实测 4223 占两行），改主键前必须先清理；
--   3) 球员可能被清出排名：本迁移只改表结构，不删 players；ICS 归档由代码负责。
--
-- 执行顺序（务必按序、单次执行）：
--   1. 备份现有 rankings 表（结构与数据）
--   2. 删除同一 player_id 的重复行（保留 position 较小的一条）
--   3. 主键改为 player_id，position 建普通索引（允许并列与跳号）
--
-- 回滚（如需）：
--   ALTER TABLE rankings DROP INDEX idx_rankings_position;
--   ALTER TABLE rankings DROP PRIMARY KEY, ADD PRIMARY KEY (position);
--   DELETE FROM rankings; INSERT INTO rankings SELECT * FROM rankings_bak_20261130;
--   （回滚前需先处理并列名次，否则 position 主键仍会冲突）

CREATE TABLE IF NOT EXISTS rankings_bak_20261130 LIKE rankings;
INSERT INTO rankings_bak_20261130 SELECT * FROM rankings;

DELETE r1 FROM rankings r1
INNER JOIN rankings r2
        ON r1.player_id = r2.player_id
       AND r1.position > r2.position;

ALTER TABLE rankings
    DROP PRIMARY KEY,
    ADD PRIMARY KEY (player_id),
    ADD INDEX idx_rankings_position (position);
