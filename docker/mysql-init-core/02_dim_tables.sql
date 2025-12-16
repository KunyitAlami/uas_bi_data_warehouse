USE dwh_project;

-- DIM WAKTU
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

-- DIM PERUSAHAAN
CREATE TABLE IF NOT EXISTS dim_perusahaan (
  id_perusahaan INT AUTO_INCREMENT PRIMARY KEY,
  kode_saham VARCHAR(16) NOT NULL,
  nama_perusahaan VARCHAR(255),
  sektor VARCHAR(128),
  kategori_indeks VARCHAR(64),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_perusahaan_kode (kode_saham)
) ENGINE=InnoDB;

-- DIM KLIEN
CREATE TABLE IF NOT EXISTS dim_klien (
  id_klien INT AUTO_INCREMENT PRIMARY KEY,
  id_klien_raw VARCHAR(64),
  nama VARCHAR(255),
  tipe_klien VARCHAR(64),
  lokasi VARCHAR(128),
  email VARCHAR(255),
  telepon VARCHAR(64),
  loyalitas_score FLOAT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_klien_idraw (id_klien_raw)
) ENGINE=InnoDB;


-- DIM POLITIK
CREATE TABLE IF NOT EXISTS dim_politik (
  id_politik INT AUTO_INCREMENT PRIMARY KEY,
  tahun SMALLINT,
  era VARCHAR(128),
  faktor_politik VARCHAR(255),
  description TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_politik_tahun (tahun)
) ENGINE=InnoDB;

-- DIM INDEKS
CREATE TABLE IF NOT EXISTS dim_indeks (
  id_indeks INT AUTO_INCREMENT PRIMARY KEY,
  nama_indeks VARCHAR(64) NOT NULL,
  deskripsi VARCHAR(255),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_indeks_nama (nama_indeks)
) ENGINE=InnoDB;
