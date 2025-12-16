
CREATE DATABASE IF NOT EXISTS dwh_project;
USE dwh_project;

-- DIMENSIONS
CREATE TABLE IF NOT EXISTS dim_waktu (
  id_waktu INT AUTO_INCREMENT PRIMARY KEY,
  tanggal DATE NOT NULL,
  hari VARCHAR(10),
  bulan TINYINT,
  tahun SMALLINT,
  kuartal TINYINT,
  is_weekend BOOLEAN,
  is_holiday BOOLEAN DEFAULT FALSE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE UNIQUE INDEX ux_dim_waktu_tanggal ON dim_waktu(tanggal);

CREATE TABLE IF NOT EXISTS dim_perusahaan (
  id_perusahaan INT AUTO_INCREMENT PRIMARY KEY,
  kode_saham VARCHAR(16) NOT NULL,
  nama_perusahaan VARCHAR(255),
  sektor VARCHAR(128),
  kategori_indeks VARCHAR(64),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_perusahaan_kode (kode_saham)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_klien (
  id_klien INT AUTO_INCREMENT PRIMARY KEY,
  id_klien_raw VARCHAR(64), -- id asli dari source
  nama VARCHAR(255),
  tipe_klien VARCHAR(64),
  lokasi VARCHAR(128),
  email VARCHAR(255),
  wa_number VARCHAR(64),
  loyalitas_score INT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_klien_idraw (id_klien_raw)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_politik (
  id_politik INT AUTO_INCREMENT PRIMARY KEY,
  tahun SMALLINT,
  era VARCHAR(128),
  faktor_politik VARCHAR(255),
  description TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_politik_tahun (tahun)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_indeks (
  id_indeks INT AUTO_INCREMENT PRIMARY KEY,
  nama_indeks VARCHAR(64) NOT NULL,
  deskripsi VARCHAR(255),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_indeks_nama (nama_indeks)
) ENGINE=InnoDB;


-- FACTS
CREATE TABLE IF NOT EXISTS fact_saham_harian (
  id_fakta BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_perusahaan INT NOT NULL,
  id_waktu INT NOT NULL,
  id_indeks INT DEFAULT NULL,
  harga_open DOUBLE,
  harga_high DOUBLE,
  harga_low DOUBLE,
  harga_close DOUBLE,
  volume BIGINT,
  return_harian DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_indeks) REFERENCES dim_indeks(id_indeks)
) ENGINE=InnoDB;

CREATE INDEX ix_fact_saham_harian_perusahaan_waktu ON fact_saham_harian(id_perusahaan, id_waktu);

CREATE TABLE IF NOT EXISTS fact_saham_tahunan (
  id_fakta_tahun BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_perusahaan INT NOT NULL,
  id_waktu INT NOT NULL,
  id_indeks INT DEFAULT NULL,
  id_politik INT DEFAULT NULL,
  open DOUBLE,
  close DOUBLE,
  volume BIGINT,
  return_tahunan DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_indeks) REFERENCES dim_indeks(id_indeks),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;

CREATE INDEX ix_fact_saham_tahunan_perusahaan_waktu ON fact_saham_tahunan(id_perusahaan, id_waktu);

CREATE TABLE IF NOT EXISTS fact_transaksi (
  id_transaksi BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_klien INT,
  id_perusahaan INT,
  id_waktu INT,
  tipe_transaksi ENUM('buy','sell','other') DEFAULT 'other',
  jumlah BIGINT,
  harga_satuan DOUBLE,
  total DOUBLE,
  metode_bayar VARCHAR(64),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_klien) REFERENCES dim_klien(id_klien),
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu)
) ENGINE=InnoDB;

CREATE INDEX ix_fact_transaksi_klien_perusahaan_waktu ON fact_transaksi(id_klien, id_perusahaan, id_waktu);

CREATE TABLE IF NOT EXISTS fact_investasi (
  id_investasi BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_klien INT,
  id_waktu INT,
  id_politik INT,
  nominal_investasi DOUBLE,
  return_rate DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_klien) REFERENCES dim_klien(id_klien),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS fact_keuangan_perusahaan (
  id_fakta_keuangan BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_perusahaan INT,
  id_waktu INT,
  id_politik INT,
  pendapatan_total DOUBLE,
  pengeluaran_total DOUBLE,
  laba_bersih DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;
