CREATE DATABASE IF NOT EXISTS dwh_project_olap;

CREATE USER IF NOT EXISTS 'etl_olap_writer'@'%' IDENTIFIED BY 'etl_olap_pass';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP ON dwh_project_olap.* TO 'etl_olap_writer'@'%';

CREATE USER IF NOT EXISTS 'bi_reader'@'%' IDENTIFIED BY 'bi_read_pass';
GRANT SELECT ON dwh_project_olap.* TO 'bi_reader'@'%';

FLUSH PRIVILEGES;
