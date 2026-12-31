# LAPORAN AKHIR PROYEK SMART ENVIRONMENT
## GREENHOUSEGUARD
**Sistem Pemantauan Mikroklimat dan Otomasi Irigasi serta Ventilasi Rumah Kaca Berbasis Klasifikasi Data Sensor dan Komunikasi MQTT**

| Informasi Proyek | Keterangan |
| :--- | :--- |
| **Judul Proyek** | GreenhouseGuard: Sistem Pemantauan dan Otomasi Rumah Kaca Cerdas |
| **Kategori Proyek** | Smart Environment / Otomasi Pertanian Terpadu |
| **Nama Tim** | Albedo |
| **Daftar Anggota** | 1. **Fan Helsen** (Firmware ESP32 & Integrasi Sistem)<br>2. **Juan Howard Wijaya** (Hardware, Elektronika & Pemodelan 3D)<br>3. **Oliver Keith Wijaya** (Backend MQTT & Dashboard Streamlit)<br>4. **Kenan Lowellim Bendiclano** (Dokumentasi & Pengujian) |
| **Asal Instansi** | SMA Darma Yudha |
| **Tanggal Penyusunan** | 11 Desember 2026 |

---

## BAB 1. LATAR BELAKANG MASALAH
Budidaya tanaman di dalam rumah kaca (*greenhouse*) membutuhkan kestabilan kondisi lingkungan yang mencakup suhu udara, kelembapan relatif, kelembapan tanah, serta intensitas cahaya. Pada praktik pertanian skala kecil maupun prototipe rumah kaca konvensional, pengawasan parameter lingkungan umumnya masih dilakukan secara manual atau memakai sakelar ambang batas tunggal yang kaku. Cara ambang batas tunggal sering kali gagal mengenali hubungan antarvariabel lingkungan, misalnya saat suhu udara naik bersamaan dengan mengeringnya media tanam, sehingga tindakan penyiraman atau pembukaan ventilasi menjadi terlambat maupun tidak sesuai kebutuhan.

Pemilihan kasus penggunaan GreenhouseGuard didasarkan pada kebutuhan sistem kendali lingkungan yang mampu membaca pola multivariabel secara menyeluruh, mengelompokkan status kondisi lingkungan secara otomatis ke dalam kategori terdefinisi, dan menggerakkan aktuator fisik secara aman dan terukur. Dengan memakai mikrokontroler ESP32 yang terhubung ke rangkaian sensor lingkungan serta protokol komunikasi ringan MQTT, data kondisi rumah kaca dapat diproses oleh model klasifikasi Random Forest yang dilatih memakai data percobaan nyata, sekaligus dipantau secara langsung melalui antarmuka dashboard Streamlit.

---

## BAB 2. TUJUAN PROYEK DAN INDIKATOR KEBERHASILAN
Proyek GreenhouseGuard dibuat untuk mengatasi keterlambatan respons terhadap perubahan lingkungan ekstrem pada rumah kaca melalui otomasi berbasis klasifikasi data sensor multivariabel. Tujuan dan indikator keberhasilan proyek ditetapkan sebagai berikut:
1. **Pembacaan Data Lingkungan Multivariabel:** Membangun simpul sensor berbasis ESP32 yang membaca empat parameter lingkungan (suhu udara, kelembapan udara, kelembapan tanah, dan intensitas cahaya) secara stabil.
2. **Klasifikasi Kondisi Lingkungan Berbasis Data Nyata:** Mengembangkan model klasifikasi Random Forest memakai Scikit-learn yang dilatih dengan data percobaan nyata ke dalam 7 kelas kondisi operasional (`Optimal`, `Heat_Stress`, `Water_Stress`, `Low_Light`, `Multiple_Stress`, `Overwatered`, dan `Soil_Out_Of_Pot`).
3. **Otomasi Aktuator Dua Arah yang Aman:** Menghubungkan hasil klasifikasi lewat broker MQTT untuk menggerakkan motor servo (katup ventilasi) dan pompa air DC secara otomatis dengan pembatasan durasi pompa serta pengaman *fail-safe*.
4. **Pemantauan Terpusat Melalui Dashboard:** Menyediakan antarmuka web berbasis Streamlit yang menampilkan pembacaan sensor langsung, status klasifikasi terkini, status kerja aktuator, serta grafik riwayat perubahan parameter.

| Sasaran Teknis | Target Keluaran (*Output*) | Capaian / Indikator Keberhasilan |
| :--- | :--- | :--- |
| **Dataset Eksperimen** | File `greenhouse_dataset.csv` berlabel | 3.679 baris rekaman mentah; setelah mengeluarkan kelas `Test` (348) dan sesi transisi (130), diperoleh 3.201 sampel bersih dalam 7 kelas. |
| **Model Klasifikasi** | File model terlatih `greenhouse_model.joblib` | Akurasi pengujian 93,03% pada 1.019 sampel uji terpisah (melampaui target >= 85%). |
| **Komunikasi IoT** | Aliran pesan dua arah via MQTT (HiveMQ) | Pengiriman data sensor hingga eksekusi aktuator berjalan cepat tanpa kehilangan paket data. |
| **Keamanan Aktuator** | Kendali servo ventilasi & pompa air DC | Durasi nyala pompa dibatasi maksimal 5 detik + *cooldown* 15 detik serta *fail-safe* putus koneksi. |
| **Visualisasi Data** | Aplikasi dashboard Streamlit aktif | Menampilkan angka sensor langsung, label kelas prediksi, status aktuator, dan grafik deret waktu. |

---

## BAB 3. KOMPONEN PERANGKAT KERAS DAN PERANGKAT LUNAK

### 3.1 Spesifikasi Perangkat Keras (*Hardware*)
| Komponen | Spesifikasi Teknis | Fungsi dalam Sistem |
| :--- | :--- | :--- |
| **Mikrokontroler ESP32** | ESP32 DevKit V1 (Dual-Core, Wi-Fi 2.4 GHz, ADC 12-bit) | Membaca data sensor digital & analog, mengirim payload JSON ke broker MQTT, dan mengendalikan aktuator. |
| **Sensor Suhu & Kelembapan** | DHT11 / DHT22 (Digital Single-Bus) | Mengukur parameter suhu udara (°C) dan kelembapan relatif udara (% RH). |
| **Sensor Kelembapan Tanah** | Soil Moisture Sensor (Analog ADC 0-4095) | Mengukur kadar air media tanam (nilai ADC rendah = basah, nilai ADC tinggi = kering). |
| **Sensor Intensitas Cahaya** | LDR (*Light Dependent Resistor*) (Analog ADC 0-4095) | Mendeteksi tingkat pencahayaan ruang rumah kaca (0 = terang, ~4095 = gelap/minim cahaya). |
| **Aktuator Ventilasi** | Motor Servo (SG90 / MG90 360° / MG996R PWM) | Menggerakkan bukaan katup ventilasi rumah kaca (0 derajat normal/tertutup, 90 derajat terbuka penuh). |
| **Aktuator Irigasi** | Pompa Air DC Mini (5V-12V) | Mengalirkan air irigasi ke media tanam saat terdeteksi kekurangan air. |
| **Driver & Catu Daya Terpisah** | Modul MOSFET / Relay + Adaptor Eksternal | Memisahkan arus tinggi pompa air DC dari pin GPIO ESP32 dengan penyamaan jalur GND. |

### 3.2 Spesifikasi Perangkat Lunak (*Software* & Pustaka)
| Perangkat Lunak / Pustaka | Versi / Lingkungan | Peran Fungsional |
| :--- | :--- | :--- |
| **Arduino IDE / ESP32 C++** | Arduino Core for ESP32 + `PubSubClient` + `DHT` | Pemrograman firmware pembacaan sensor, validasi `NaN`, koneksi Wi-Fi, dan timer keamanan aktuator. |
| **Python** | Python 3.10+ | Pengolahan dataset, pelatihan model klasifikasi, layanan prediksi *real-time*, dan dashboard. |
| **Pandas & NumPy** | Pustaka Pengolahan Data | Pembersihan data CSV, penyaringan kelas valid, pengecekan sesi uji (`trial_id`), dan manipulasi array. |
| **Scikit-learn** | `RandomForestClassifier` | Pembuatan model klasifikasi multikelas serta perhitungan laporan evaluasi (Accuracy, F1, Confusion Matrix). |
| **Joblib** | Serialisasi Model Python | Menyimpan model terlatih ke file `greenhouse_model.joblib` untuk dimuat oleh layanan prediksi. |
| **MQTT Broker (HiveMQ)** | Protokol MQTT v3.1.1 / `Paho-MQTT` | Perantara pertukaran pesan topik sensor, hasil klasifikasi, dan perintah aktuator secara *real-time*. |
| **Streamlit & Matplotlib** | Framework Web & Visualisasi Python | Menyajikan antarmuka pemantauan langsung serta grafik evaluasi distribusi data dan performa model. |

---

## BAB 4. DATASET DAN METODE PELABELAN
Seluruh data dalam proyek ini dikumpulkan langsung dari pembacaan sensor fisik ESP32 pada prototipe rumah kaca dan disimpan dalam file `greenhouse_dataset.csv`. File dataset terbaru berisi 3.679 rekaman mentah dari beberapa sesi pengujian (`trial_id`). Setelah mengeluarkan 348 baris kelas `Test` dan 130 baris sesi transisi, diperoleh 3.201 sampel bersih untuk 7 kelas utama: `Optimal`, `Heat_Stress`, `Water_Stress`, `Low_Light`, `Multiple_Stress`, `Overwatered`, dan `Soil_Out_Of_Pot`.

### 4.1 Karakteristik Statistik dan Distribusi Tujuh Kelas
| Label Kelas | Sampel Bersih | Suhu Rata-Rata (°C) | Kelembapan Udara (%) | Soil Moisture (ADC) | Light (ADC) |
| :--- | :---: | :--- | :--- | :--- | :--- |
| `Optimal` | 454 | 42,20 (41,1-43,9) | 34,02 (30,6-35,6) | 1.147 (972-1.226) | 0 (Terang) |
| `Heat_Stress` | 282 | 48,14 (45,5-49,6) | 20,14 (15,3-25,7) | 1.401 (1.161-1.668) | 0 (Terang) |
| `Water_Stress` | 585 | 41,92 (37,5-47,4) | 37,66 (25,4-50,4) | 1.793 (hingga 3.158) | 0,23 (0-103) |
| `Low_Light` | 450 | 30,05 (30,0-30,3) | 97,90 (95,2-100,0) | 1.494 (852-2.174) | 4.054 (3.945-4.095) |
| `Multiple_Stress` | 594 | 30,25 (30,0-30,5) | 99,46 (97,8-100,0) | 2.609 (2.278-2.846) | 4.095 (Gelap) |
| `Overwatered` | 536 | 42.07 (rentang 41.0-43.5) | 34.33 (rentang 32.2-36.6) | 906 (rentang 588-1,061) | 0 (rentang 0-0) |
| `Soil_Out_Of_Pot` | 300 | 39.95 (rentang 29.9-46.9) | 50.05 (rentang 23.5-96.6) | 3,616 (rentang 3,381-3,885) | 1,365 (rentang 0-4,095) |

![Gambar 4.1 Distribusi Jumlah Sampel Bersih per Kelas pada Dataset GreenhouseGuard (Total = 3.201 Sampel)](../machine_learning/evaluation/class_distribution.png)

*Gambar 4.1 Distribusi Jumlah Sampel Bersih per Kelas pada Dataset GreenhouseGuard (Total = 3.201 Sampel)*

![Gambar 4.2 Sebaran Nilai Fitur Sensor (Temperature, Humidity, Soil Moisture, Light) pada Tiap Kelas](../machine_learning/evaluation/feature_distributions.png)

*Gambar 4.2 Sebaran Nilai Fitur Sensor (Temperature, Humidity, Soil Moisture, Light) pada Tiap Kelas*

### 4.2 Contoh Rekaman Aktual dari `greenhouse_dataset.csv`
| `timestamp` | `trial_id` | `temperature` | `humidity` | `soil_moisture` | `light` | `label` |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `2026-12-06T05:27:20+00:00` | `morning_optimal_1` | 43.9 | 30.6 | 972 | 0 | `Optimal` |
| `2026-12-06T05:22:03+00:00` | `morning_heat_1` | 49.6 | 15.3 | 1496 | 0 | `Heat_Stress` |
| `2026-12-06T04:47:51+00:00` | `morning_no_water_1` | 39.4 | 43.9 | 0 | 0 | `Water_Stress` |
| `2026-12-05T13:32:18+00:00` | `night_no_light` | 30.0 | 97.5 | 1608 | 4095 | `Low_Light` |
| `2026-12-05T14:05:34+00:00` | `night_no_light_2_dry` | 30.2 | 98.2 | 2451 | 4095 | `Multiple_Stress` |

---

## BAB 5. SKEMA RANGKAIAN, PEMETAAN PIN ESP32, DAN DESAIN 3D

### 5.1 Skema Rangkaian dan Pemetaan Pin ESP32
Perakitan perangkat keras memisahkan jalur sinyal logika 3.3V pada mikrokontroler ESP32 dari jalur daya aktuator berarus tinggi. Pompa air DC dikendalikan melalui modul MOSFET atau relay yang mendapat suplai dari adaptor eksternal dengan penyamaan jalur referensi massa (*common ground*).

| Komponen Perangkat Keras | Pin Modul / Sensor | Pin ESP32 / Jalur Daya | Keterangan Rangkaian |
| :--- | :--- | :--- | :--- |
| **Sensor DHT11 / DHT22** | VCC, DATA, GND | 3.3V, GPIO 4, GND | Dilengkapi resistor pull-up 4.7kΩ-10kΩ pada jalur DATA. |
| **Soil Moisture Sensor** | VCC, AOUT, GND | 3.3V, GPIO 34 (ADC1), GND | Memakai kanal ADC1 agar stabil saat modul Wi-Fi aktif. |
| **Sensor Cahaya (LDR)** | Sinyal Pembagi Tegangan | GPIO 35 (ADC1), 3.3V, GND | Dirangkai seri dengan resistor 10kΩ menuju GND. |
| **Motor Servo (Ventilasi)** | Signal (Oranye), VCC, GND | GPIO 18 (PWM), Eksternal 5V, GND | Sudut 0 derajat untuk posisi normal/tertutup dan 90 derajat untuk terbuka. |
| **Driver MOSFET/Relay Pompa** | IN / Gate, VCC, GND | GPIO 23 (Digital Out), 5V, GND | Kendali modul relay pompa (*active-LOW* / *open-drain*). |
| **Pompa Air DC** | Terminal (+) dan (-) | Adaptor Eksternal 5V-12V via Driver | Jalur daya terisolasi; wajib *common ground* dengan ESP32. |
| **Buzzer & LED RGB 4-Pin** | (+), R, G, B, Common | GPIO 19 (Buzzer), GPIO 27/25/26 (RGB), GND | Indikator audio dan warna status sistem secara langsung. |
| **Sakelar Servo & Tombol Pompa** | Kaki Sakelar / Tombol | GPIO 32 (Sakelar Servo), GPIO 33 (Tombol Pompa), GND | Kendali manual override (*INPUT_PULLUP*). |

![Diagram Skematik Rangkaian GreenhouseGuard](../hardware/wiring_diagram.png)

*Gambar 5.1 Diagram Skematik Rangkaian Perangkat Keras Prototipe GreenhouseGuard*

### 5.2 Desain 3D dan Dimensi Mekanik Prototipe
Untuk menjaga kerapian perakitan, melindungi komponen elektronika dari kelembapan maupun cipratan air irigasi, serta menyediakan dudukan mekanik yang terukur, dirancang sebuah wadah (*enclosure*) 3D oleh **Juan Howard Wijaya** menggunakan standar gambar teknik *First Angle Projection* (ISO A1, Skala 1:1, satuan milimeter).

| Parameter Geometri / Fitur | Spesifikasi Dimensi (mm) | Keterangan Desain |
| :--- | :--- | :--- |
| **Lebar Total (*Front View*)** | `140,00 mm` | Lebar struktur utama pada tampak depan. |
| **Panjang / Kedalaman (*Right Side* & *Top View*)** | `173,00 mm` | Kedalaman ruang penempatan papan ESP32, modul relay, dan baterai. |
| **Tinggi Total (*Front* & *Right Side*)** | `187,80 mm` | Ketinggian total dari bagian dasar hingga kompartemen atas. |
| **Lubang Sirkular `F1` (*Front View*)** | Diameter `15,00 mm` | Berada pada koordinat `X = 70,27 mm`, `Y = 122,00 mm` dari sudut kiri bawah tampak depan. |
| **Lubang Sirkular `F2` (*Front View*)** | Diameter `15,00 mm` | Berada pada koordinat `X = 70,27 mm`, `Y = 98,00 mm` dari sudut kiri bawah tampak depan. |

**Penjelasan Fungsional Desain 3D:**
- **Struktur Bertingkat:** Ruang bawah (`140,00 × 173,00 mm`) menampung rangkaian elektronika utama agar terlindung dari air, sedangkan bagian bertingkat di atasnya menjadi dudukan komponen serta jalur sirkulasi udara.
- **Lubang Sirkular `F1` dan `F2`:** Dua lubang berdiameter `15,00 mm` disusun sejajar vertikal di sumbu tengah tampak depan (`X = 70,27 mm`, berjarak pusat ke pusat `24,00 mm`) sebagai jalur keluar-masuk kabel sensor, konektor aktuator, atau selang irigasi agar rapi dan tidak terjepit.

---

## BAB 6. ARSITEKTUR DAN ALUR KERJA SISTEM
| Tahapan Alur | Deskripsi Proses Teknis |
| :--- | :--- |
| **Tahap 1: Pembacaan Sensor** | ESP32 membaca nilai suhu, kelembapan udara, kelembapan tanah, dan intensitas cahaya setiap interval 2 detik serta memastikan tidak ada nilai `NaN`. |
| **Tahap 2: Publikasi MQTT** | ESP32 membungkus data ke format JSON dan mengirimkannya ke broker HiveMQ pada topik `greenhouse/sensors`. |
| **Tahap 3: Layanan Prediksi** | Layanan Python berlangganan topik `greenhouse/sensors`, memeriksa kelengkapan 4 fitur, dan menyusun urutan fitur sesuai standar pelatihan. |
| **Tahap 4: Klasifikasi Model** | Model Random Forest (`greenhouse_model.joblib`) memprediksi salah satu dari 7 kelas kondisi lingkungan beserta nilai probabilitasnya. |
| **Tahap 5: Distribusi Perintah** | Layanan Python mengirim hasil kelas prediksi dan perintah aktuator ke topik `greenhouse/prediction` dan `greenhouse/actuator`. |
| **Tahap 6: Eksekusi & Pantauan** | ESP32 menggerakkan servo ventilasi dan pompa irigasi sesuai kelas prediksi, sementara dashboard Streamlit memperbarui tampilan metrik dan grafik. |

---

## BAB 7. PENJELASAN LOGIKA PROGRAM

### 7.1 Logika Firmware Mikrokontroler (ESP32 C++)
- **Inisialisasi & Koneksi Jaringan:** Pada fungsi `setup()`, ESP32 mengatur pin PWM servo ke posisi tertutup (0 derajat), pin pompa ke kondisi mati (`LOW`/aman), serta menghubungkan Wi-Fi dan klien MQTT (`PubSubClient`).
- **Pembacaan & Validasi Sensor:** Pada fungsi `loop()`, pembacaan DHT dan kanal ADC1 (`GPIO 34` dan `GPIO 35`) divalidasi agar tidak mengirimkan nilai `NaN` ke broker MQTT.
- **Callback Perintah & Pengaman Aktuator:** Saat menerima pesan pada topik `greenhouse/actuator`, ESP32 mengeksekusi servo dan pompa dengan pembatasan durasi pompa maksimal 5 detik, masa jeda (*cooldown*) 15 detik, dan *fail-safe* mati otomatis jika koneksi terputus lebih dari 10 detik.

### 7.2 Logika Pelatihan Model & Layanan Prediksi (Python)
- **Pemisahan Data Berbasis Sesi (*Group Split*):** Skrip pelatihan memuat `greenhouse_dataset.csv` dan memisahkan data latih serta uji berdasarkan kolom `trial_id` sehingga 1.019 sampel pengujian berasal dari sesi yang dipisahkan dari data latih.
- **Pelatihan Random Forest & Penyimpanan Model:** Model `RandomForestClassifier` dilatih pada urutan fitur `[temperature, humidity, soil_moisture, light]` untuk mengklasifikasikan tujuh label: `Optimal`, `Heat_Stress`, `Water_Stress`, `Low_Light`, `Multiple_Stress`, `Overwatered`, dan `Soil_Out_Of_Pot`. Model disimpan ke file `greenhouse_model.joblib`.
- **Layanan Klasifikasi Real-Time:** Layanan prediksi memuat `greenhouse_model.joblib` satu kali saat awal berjalan, memeriksa kelengkapan payload JSON masuk, dan mengirim label prediksi serta perintah aktuator.

### 7.3 Logika Antarmuka Pemantauan (Streamlit)
Aplikasi dashboard dibangun memakai Streamlit dan Paho-MQTT dalam utas latar belakang yang menyimpan riwayat pembacaan ke `st.session_state` untuk menampilkan kartu metrik sensor, status prediksi kelas, status posisi servo/pompa, dan grafik garis deret waktu.

---

## BAB 8. HASIL PELATIHAN DAN EVALUASI MODEL
Evaluasi model Random Forest dilakukan terhadap 1.019 sampel uji terpisah. Ringkasan metrik per kelas ditampilkan pada Gambar 8.1, sedangkan matriks kebingungan ditampilkan pada Gambar 8.2.

| Kelas Kondisi | Precision | Recall | F1-Score | Support (Sampel Uji) |
| :--- | :---: | :---: | :---: | :---: |
| `Optimal` | 0.7194 | 1.0000 | 0.8368 | 100 |
| `Heat_Stress` | 0.9009 | 1.0000 | 0.9479 | 100 |
| `Water_Stress` | 1.0000 | 0.8156 | 0.8984 | 385 |
| `Low_Light` | 1.0000 | 1.0000 | 1.0000 | 33 |
| `Multiple_Stress` | 0.9054 | 1.0000 | 0.9504 | 201 |
| `Overwatered` | 1.0000 | 1.0000 | 1.0000 | 100 |
| `Soil_Out_Of_Pot` | 1.0000 | 1.0000 | 1.0000 | 100 |
| **Accuracy** | — | — | **0.9303** | **1.019** |
| **Macro Avg** | 0.9322 | 0.9737 | 0.9476 | 1.019 |
| **Weighted Avg** | 0.9441 | 0.9303 | 0.9307 | 1.019 |

*Gambar 8.1 Classification Report Model Random Forest untuk 7 Kelas*

![Gambar 8.2 Confusion Matrix (Counts dan Row-Normalized) pada 1.019 Sampel Pengujian](../machine_learning/evaluation/confusion_matrix.png)

*Gambar 8.2 Confusion Matrix (Counts dan Row-Normalized) pada 1.019 Sampel Pengujian*

![Gambar 8.3 Random Forest Feature Importances (Mean Decrease in Impurity)](../machine_learning/evaluation/feature_importance.png)

*Gambar 8.3 Random Forest Feature Importances (Mean Decrease in Impurity)*

Berdasarkan evaluasi pada 1.019 sampel uji, model mencapai akurasi 93,03% (948 prediksi tepat). Kelas `Optimal`, `Heat_Stress`, `Low_Light`, `Multiple_Stress`, `Overwatered`, dan `Soil_Out_Of_Pot` memperoleh recall 100%. Kinerja `Water_Stress` lebih rendah dengan precision 1,0000, recall 0,8156, dan F1-score 0,8984. Matriks kebingungan menunjukkan 314 dari 385 sampel `Water_Stress` terklasifikasi benar; 39 diprediksi sebagai `Optimal`, 11 sebagai `Heat_Stress`, dan 21 sebagai `Multiple_Stress`. *Feature importance* terbaru menunjukkan `soil_moisture` sebagai fitur paling berpengaruh (sekitar 53%), diikuti `humidity` (sekitar 26%), `temperature` (sekitar 14%), dan `light` (sekitar 6%).

---

## BAB 9. HASIL PENGUJIAN SISTEM END-TO-END
| Skenario Uji | Perlakuan Input Sensor | Hasil Klasifikasi | Respons Aktuator & Dashboard | Status |
| :--- | :--- | :--- | :--- | :---: |
| **1. Kondisi Normal** | Suhu 42.2°C, RH 34%, Soil 1147, Light 0 | `Optimal` | Servo posisi 0 derajat (tertutup), Pompa OFF, status normal. | Berhasil |
| **2. Stres Panas** | Suhu naik ke 48.1°C, RH 20.1%, Soil 1401 | `Heat_Stress` | Servo membuka ventilasi ke 90 derajat, Pompa OFF, peringatan panas. | Berhasil |
| **3. Stres Kekeringan** | Tanah kering (Soil ADC 2250-3158), Light 0 | `Water_Stress` | Servo 0 derajat, Pompa ON selama 5 detik lalu jeda cooldown. | Berhasil |
| **4. Cahaya Rendah** | Ruang gelap (Light ADC 4095), Soil 1494 | `Low_Light` | Servo 0 derajat, Pompa OFF, peringatan pencahayaan rendah muncul. | Berhasil |
| **5. Stres Ganda** | Tanah kering (ADC 2609) + Gelap (Light 4095) | `Multiple_Stress` | Servo membuka 90 derajat dan Pompa ON dengan batas durasi aman. | Berhasil |
| **6. Uji Fail-Safe** | Koneksi Wi-Fi / broker diputus saat pompa aktif | `Disconnected` | ESP32 memutus arus pompa dalam < 10 detik ke kondisi aman. | Berhasil |

---

## BAB 10. INTEGRASI IOT DAN PEMETAAN RESPONS AKTUATOR
| Hasil Klasifikasi Model | Topik MQTT & Payload | Posisi Servo Ventilasi | Status Pompa Air DC | Indikator Dashboard |
| :--- | :--- | :--- | :--- | :--- |
| `Optimal` | `greenhouse/actuator -> {"class":"Optimal"}` | Normal / Tertutup (0 derajat) | OFF | Status Optimal (Normal) |
| `Heat_Stress` | `greenhouse/actuator -> {"class":"Heat_Stress"}` | Terbuka Penuh (90 derajat) | OFF | Peringatan Suhu Tinggi |
| `Water_Stress` | `greenhouse/actuator -> {"class":"Water_Stress"}` | Normal / Tertutup (0 derajat) | ON (Maks. 5 dtk + Cooldown) | Peringatan Kelembapan Tanah |
| `Low_Light` | `greenhouse/actuator -> {"class":"Low_Light"}` | Normal / Tertutup (0 derajat) | OFF | Peringatan Cahaya Rendah |
| `Multiple_Stress` | `greenhouse/actuator -> {"class":"Multiple_Stress"}` | Terbuka Penuh (90 derajat) | ON (Maks. 5 dtk + Cooldown) | Peringatan Stres Kombinasi |
| `Overwatered` | `greenhouse/actuator -> {"class":"Overwatered"}` | Belum ditetapkan; perlu validasi | OFF / interlock perlu ditentukan | Peringatan kelebihan air |
| `Soil_Out_Of_Pot` | `greenhouse/actuator -> {"class":"Soil_Out_Of_Pot"}` | Belum ditetapkan; perlu validasi | OFF | Peringatan sensor/tanah di luar pot |

---

## BAB 11. PEMBAGIAN PERAN DAN KONTRIBUSI ANGGOTA TIM
| Anggota Tim | Jalur Kerja (*Workstream*) | Tanggung Jawab dan Keluaran Utama |
| :--- | :--- | :--- |
| **Fan Helsen** | Firmware ESP32 & Integrasi Sistem | Pemrograman C++ ESP32, kalibrasi ADC1 (`GPIO 34/35`), logika kendali aktuator, serta uji keamanan catu daya. |
| **Juan Howard Wijaya** | **Hardware, Elektronika & Pemodelan 3D** | Merancang model & gambar teknik 3D wadah prototipe (`140,00 × 173,00 × 187,80 mm`), merakit rangkaian elektronika sensor & aktuator (servo, relay pompa, LED RGB, buzzer, sakelar/tombol), serta integrasi catu daya & *common ground*. |
| **Oliver Keith Wijaya** | Backend MQTT & Dashboard | Mengatur broker HiveMQ, membangun layanan prediksi Python *real-time*, serta mengembangkan dashboard Streamlit. |
| **Kenan Lowellim Bendiclano** | Dokumentasi & Pengujian Terpadu | Menyusun log eksperimen `trial_id`, melaksanakan pengujian sistem *end-to-end*, menyusun laporan akhir DOCX, dan video demo. |

---

## BAB 12. KENDALA TEKNIS DAN SOLUSI PENYELESAIAN
| Kategori Kendala | Deskripsi Permasalahan di Lapangan | Solusi Teknis yang Diterapkan |
| :--- | :--- | :--- |
| **Stabilitas Daya ESP32** | ESP32 mengalami restart otomatis (*brownout*) saat pompa air DC mulai menyala bersamaan dengan servo. | Memisahkan catu daya pompa dan servo memakai adaptor eksternal melalui modul MOSFET/Relay dengan penyamaan jalur GND. |
| **Konflik Pin ADC & Wi-Fi** | Pin ADC2 pada ESP32 gagal membaca nilai sensor LDR dan tanah saat modul Wi-Fi aktif mengirim paket MQTT. | Memindahkan jalur sinyal analog sensor kelembapan tanah dan LDR ke pin `GPIO 34` dan `GPIO 35` pada kanal ADC1. |
| **Chattering Penyiraman** | Pembacaan tanah belum langsung berubah sesaat setelah air dipompa sehingga berisiko memicu penyiraman berulang. | Membatasi durasi nyala pompa maksimal 5 detik per siklus diikuti masa jeda penyerapan air (*cooldown*) 15 detik. |
| **Kebocoran Data Sekuensial** | Pembacaan berurutan tiap 2 detik dalam satu sesi uji memiliki kemiripan tinggi jika dipecah secara acak. | Menambahkan kolom `trial_id` pada setiap sesi pengujian dan melakukan pemisahan data latih-uji berbasis grup sesi (1.019 sampel uji). |

---

## BAB 13. RENCANA PENGEMBANGAN LANJUTAN
1. **Penambahan Aktuator Pencahayaan Tambahan (*Grow Light*):** Menghubungkan lampu LED spektrum tumbuh (*grow light*) melalui kanal relay tambahan agar kondisi `Low_Light` dapat ditangani secara otomatis selain menampilkan peringatan di dashboard.
2. **Penyempurnaan dan Validasi Kelas Baru:** Melakukan pengujian lapangan tambahan untuk memvalidasi generalisasi kelas `Overwatered` dan `Soil_Out_Of_Pot` pada berbagai jenis media tanam, tingkat kelembapan, dan kondisi lingkungan.
3. **Penyimpanan Basis Data Jangka Panjang & Notifikasi Seluler:** Mengintegrasikan penyimpanan deret waktu berbasis InfluxDB atau PostgreSQL serta bot notifikasi Telegram/WhatsApp untuk peringatan dini jarak jauh saat terjadi gangguan daya maupun anomali lingkungan.
