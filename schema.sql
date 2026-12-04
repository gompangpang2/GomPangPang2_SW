-- 곰팡팡이 DB 초기화: mysql -u root -p < schema.sql
CREATE DATABASE IF NOT EXISTS gompang DEFAULT CHARACTER SET utf8mb4;
USE gompang;

CREATE TABLE IF NOT EXISTS users (
  id            INT AUTO_INCREMENT PRIMARY KEY,
  username      VARCHAR(30)  NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 센서 측정값 (노드가 TCP로 보낸 값)
CREATE TABLE IF NOT EXISTS measurements (
  id          BIGINT AUTO_INCREMENT PRIMARY KEY,
  node        VARCHAR(30) NOT NULL,
  temperature FLOAT       NOT NULL,
  humidity    FLOAT       NOT NULL,
  weight      FLOAT       NULL,      -- 제습제 무게(g), 로드셀 없으면 NULL
  tvoc        FLOAT       NULL,      -- 공기질 TVOC(ppb), SGP30 없으면 NULL
  measured_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_node_time (node, measured_at)
);

-- 가상 집 게임 (기존 DB는 이 파일을 다시 실행하면 새 테이블만 추가됨)
CREATE TABLE IF NOT EXISTS players (
  user_id INT PRIMARY KEY,
  xp      INT NOT NULL DEFAULT 0,
  coins   INT NOT NULL DEFAULT 0
);

-- 사용자별 미션의 마지막 상태
CREATE TABLE IF NOT EXISTS missions (
  user_id    INT         NOT NULL,
  mission    VARCHAR(20) NOT NULL,
  state      VARCHAR(10) NOT NULL,   -- 'running' | 'done'
  started_at DATETIME    NULL,
  done_at    DATETIME    NULL,
  baseline   FLOAT       NULL,       -- 환기 시작 때 실내 습도
  baseline_tvoc FLOAT    NULL,       -- 환기 시작 때 실내 TVOC
  PRIMARY KEY (user_id, mission)
);

-- 노드별 제습제 상태
CREATE TABLE IF NOT EXISTS desiccants (
  node        VARCHAR(30) PRIMARY KEY,
  base_weight FLOAT       NOT NULL,
  last_weight FLOAT       NOT NULL,
  replaced_at DATETIME    NULL
);

CREATE TABLE IF NOT EXISTS furniture (
  user_id INT         NOT NULL,
  item    VARCHAR(20) NOT NULL,
  PRIMARY KEY (user_id, item)
);

CREATE TABLE IF NOT EXISTS furniture_placements (
  user_id INT          NOT NULL,
  item    VARCHAR(20)  NOT NULL,
  x       DECIMAL(5,2) NOT NULL,
  floor   DECIMAL(5,2) NOT NULL,
  PRIMARY KEY (user_id, item)
);
