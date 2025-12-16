CREATE DATABASE IF NOT EXISTS dwh_project;
CREATE DATABASE IF NOT EXISTS dwh_project_cleansing;
CREATE DATABASE IF NOT EXISTS airflow_db;

CREATE USER IF NOT EXISTS 'etl_core_writer'@'%' IDENTIFIED BY 'etl_core_pass';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX ON dwh_project.* TO 'etl_core_writer'@'%';

CREATE USER IF NOT EXISTS 'etl_cleansing_writer'@'%' IDENTIFIED BY 'etl_clean_pass';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP ON dwh_project_cleansing.* TO 'etl_cleansing_writer'@'%';

CREATE USER IF NOT EXISTS 'airflow_user'@'%' IDENTIFIED BY 'airflow_pass';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP ON airflow_db.* TO 'airflow_user'@'%';

CREATE USER IF NOT EXISTS 'bi_reader'@'%' IDENTIFIED BY 'bi_read_pass';
FLUSH PRIVILEGES;
