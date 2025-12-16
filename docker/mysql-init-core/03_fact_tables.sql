USE dwh_project;

-- FACT SAHAM HARIAN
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


-- FACT SAHAM TAHUNAN
CREATE TABLE IF NOT EXISTS fact_saham_tahunan (
  id_fakta_tahun BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_perusahaan INT NOT NULL,
  id_waktu INT NOT NULL,
  id_indeks INT DEFAULT NULL,
  id_politik INT DEFAULT NULL,
  open DOUBLE,
  close DOUBLE,
  harga_high DOUBLE,
  harga_low DOUBLE,
  volume BIGINT,
  return_tahunan DOUBLE,
  volatilitas DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_indeks) REFERENCES dim_indeks(id_indeks),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;

CREATE INDEX ix_fact_saham_tahunan_perusahaan_waktu ON fact_saham_tahunan(id_perusahaan, id_waktu);


-- FACT TRANSAKSI
CREATE TABLE IF NOT EXISTS fact_transaksi (
  id_transaksi BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_klien INT,
  id_perusahaan INT,
  id_waktu INT,
  tipe_transaksi VARCHAR(64) DEFAULT 'other',
  jumlah BIGINT,
  harga_satuan DOUBLE,
  total DOUBLE,
  metode_bayar VARCHAR(64),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_klien) REFERENCES dim_klien(id_klien),
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu)
) ENGINE=InnoDB;


-- FACT INVESTASI
CREATE TABLE IF NOT EXISTS fact_investasi (
  id_investasi BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_klien INT,
  id_waktu INT,
  id_politik INT,
  nominal_investasi DOUBLE,
  return_rate DOUBLE,
  durasi_bulan INT,
  jenis_investasi VARCHAR(64),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_klien) REFERENCES dim_klien(id_klien),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;


-- FACT KEUANGAN PERUSAHAAN
CREATE TABLE IF NOT EXISTS fact_keuangan_perusahaan (
  id_fakta_keuangan BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_perusahaan INT,
  id_waktu INT,
  id_politik INT,
  pendapatan_total DOUBLE,
  biaya_operasional DOUBLE,
  biaya_gaji DOUBLE,
  biaya_marketing DOUBLE,
  biaya_lainnya DOUBLE,
  laba_kotor DOUBLE,
  pajak DOUBLE,
  laba_bersih DOUBLE,
  margin_laba_pct DOUBLE,
  pengeluaran_total DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;
