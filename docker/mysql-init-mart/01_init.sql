CREATE DATABASE IF NOT EXISTS dwh_project_mart;

CREATE USER IF NOT EXISTS 'etl_mart_writer'@'%' IDENTIFIED WITH caching_sha2_password BY 'etl_mart_pass';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP ON dwh_project_mart.* TO 'etl_mart_writer'@'%';

CREATE USER IF NOT EXISTS 'bi_reader'@'%' IDENTIFIED WITH caching_sha2_password BY 'bi_read_pass';
GRANT SELECT ON dwh_project_mart.* TO 'bi_reader'@'%';

FLUSH PRIVILEGES;
