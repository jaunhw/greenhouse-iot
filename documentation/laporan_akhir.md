# LAPORAN AKHIR PROYEK SMART ENVIRONMENT (STAGE 4 — FINAL INTEGRATION)
## GREENHOUSEGUARD
**Sistem Pemantauan Mikroklimat, Otomasi Irigasi & Ventilasi Rumah Kaca Berbasis Klasifikasi Machine Learning, Komunikasi MQTT TLS, Dashboard PWA, dan Asisten Suara Gemini AI**

---

## 1. IDENTITAS PROYEK (COVER)

| Informasi Proyek | Keterangan |
| :--- | :--- |
| **Judul Proyek** | **GreenhouseGuard**: Sistem Pemantauan Mikroklimat dan Otomasi Rumah Kaca Cerdas Berbasis IoT, *Random Forest*, PWA, dan Gemini AI |
| **Kategori Proyek** | *Smart Environment* / Otomasi Pertanian Presisi Terpadu |
| **Program** | Samsung Innovation Campus (SIC) Batch 8 — Selection Phase 4 (Innovation Launch) |
| **Nama Tim** | **Albedo** |
| **Daftar Anggota Tim** | 1. **Fan Helsen** — *Firmware ESP32, Kalibrasi Sensor & Integrasi Sistem*<br>2. **Juan Howard Wijaya** — *Hardware, Elektronika, Catu Daya & Pemodelan 3D*<br>3. **Oliver Keith Wijaya** — *Dataset, Pemodelan ML, Backend MQTT, Dashboard PWA & Integrasi AI*<br>4. **Kenan Lowellim Bendiclano** — *Dokumentasi Teknis, Manajemen Eksperimen & Pengujian Terpadu* |
| **Asal Instansi** | SMA Darma Yudha |
| **Tanggal Penyusunan** | 31 Desember 2026 |

---

## 2. PROBLEM DEFINITION & BACKGROUND

### 2.1 Latar Belakang Masalah Nyata
Budidaya tanaman di dalam rumah kaca (*greenhouse*) menuntut kestabilan mikroklimat yang mencakup empat parameter utama: **suhu udara**, **kelembapan relatif udara**, **kelembapan media tanam (tanah)**, serta **intensitas cahaya**. Ketidakstabilan pada salah satu atau kombinasi parameter tersebut secara langsung menghambat proses fotosintesis, mengganggu transpirasi, menyebabkan layu permanen (*water stress*), hingga memicu busuk akar (*overwatering*).

Pada praktik pertanian skala kecil, rumah kaca hobi, maupun prototipe konvensional yang umum dijumpai di lapangan, terdapat empat permasalahan mendasar:
1. **Ketergantungan pada Pemantauan Manual:** Petani atau pengelola harus memeriksa suhu dan kondisi tanah secara fisik berkali-kali dalam sehari. Ketika pengelola sedang berada di luar lokasi, perubahan cuaca ekstrem (misalnya panas terik mendadak) tidak terdeteksi tepat waktu.
2. **Kelemahan Aturan Ambang Batas Tunggal (*Rule-Based If-Else* Kaku):** Sistem otomasi murah umumnya hanya memakai satu ambang batas statis (misalnya *"jika suhu > 35°C, buka ventilasi"*). Pendekatan ini gagal memahami interaksi multivariabel: suhu 42°C dengan kelembapan tanah yang masih basah dan cahaya penuh memiliki kebutuhan penanganan yang sangat berbeda dibandingkan suhu yang sama ketika tanah sudah kering atau ketika sensor tercabut dari pot.
3. **Risiko Kegagalan Hardware & *Over-Watering*:** Tanpa pembatasan waktu penyiraman, *cooldown* penyerapan air, dan mekanisme pengaman putus koneksi (*fail-safe*), pompa air DC berpotensi menyala terus-menerus saat pembacaan sensor tertunda atau koneksi internet terputus.
4. **Kesenjangan Antarmuka bagi Pengguna Awam:** Sebagian besar prototipe IoT hanya menampilkan angka mentah (seperti nilai ADC `2450`) tanpa menjelaskan arti kondisi tersebut bagi tanaman ataupun memberikan saran perawatan yang mudah dipahami lewat perangkat seluler (*mobile*).

### 2.2 Urgensi & Alasan Pemilihan Use-Case
Pemilihan kasus penggunaan **GreenhouseGuard** didasarkan pada kebutuhan sistem kendali lingkungan yang **cerdas secara multivariabel**, **aman secara fisik**, dan **mudah diakses dari jarak jauh**. Dengan menggabungkan mikrokontroler **ESP32**, model klasifikasi ***Random Forest*** yang dilatih dari data percobaan nyata (bukan *if-else* manual), protokol **MQTT over TLS (EMQX Cloud)**, aplikasi web **Progressive Web App (PWA)**, **Bot Telegram**, serta **Asisten Suara Gemini AI**, GreenhouseGuard menjembatani teknologi pertanian presisi agar dapat diterapkan secara terjangkau di skala prototipe maupun rumah kaca nyata.

### 2.3 Tujuan Proyek & Indikator Keberhasilan
| Sasaran Teknis | Target Keluaran (*Output*) | Capaian / Indikator Keberhasilan |
| :--- | :--- | :--- |
| **Akuisisi Data Multivariabel** | Simpul sensor ESP32 + penyimpanan *offline* `LittleFS` | Pembacaan 4 parameter stabil tiap 2 detik memakai kanal ADC1 bebas konflik Wi-Fi. |
| **Dataset Eksperimen Nyata** | File `dataset/greenhouse_dataset.csv` | 3.679 rekaman mentah; setelah pembersihan diperoleh **3.201 sampel bersih** dalam **7 kelas**. |
| **Model Klasifikasi ML** | `machine_learning/greenhouse_model.pkl` | Akurasi uji **93,03%** pada **1.019 sampel uji** terpisah berbasis `trial_id` (melampaui target ≥ 85%). |
| **Komunikasi IoT Terenkripsi** | Broker EMQX Cloud (Port `8883` TLS) | Pertukaran pesan JSON dua arah dengan konfigurasi terpusat `mqtt_config.json`. |
| **Keamanan Aktuator & Daya** | Arsitektur catu daya 12V → Dual 5V Buck + *Safety Guard* | Batas pompa maks. **10 detik** + *cooldown* **20 detik**, *open-drain* relay, serta *fail-safe* 20 detik. |
| **Aksesibilitas & Interaksi AI** | Dashboard PWA + Gemini Direct Audio/TTS + Telegram Bot | Dapat di-install di HP Android/iOS, mendukung 5 pertanyaan cepat, suara, dan notifikasi otomatis. |

---

## 3. SOLUTION OVERVIEW & INNOVATION MAPPING

**GreenhouseGuard** adalah sistem pemantauan dan otomasi rumah kaca cerdas *end-to-end* yang memadukan tiga lapisan teknologi:

1. **Lapisan *Edge Hardware* (ESP32 + Extender + Aktuator + Catu Daya Terpadu):**
   Mengumpulkan 4 data sensor secara *real-time*, mengeksekusi kendali katup ventilasi (**Servo MG90 360°**), pompa irigasi (**Pompa 12V**), dan pendinginan (**Kipas 12V**) melalui modul relay *active-LOW*, serta menyediakan sakelar/tombol kendali manual darurat.
2. **Lapisan *Machine Learning & Safety Bridge* (Python + Scikit-learn + MQTT TLS):**
   Model **`RandomForestClassifier`** mengklasifikasikan kombinasi 4 sensor ke dalam **7 kelas kondisi** (`Optimal`, `Heat_Stress`, `Water_Stress`, `Low_Light`, `Multiple_Stress`, `Overwatered`, dan `Soil_Out_Of_Pot`). Keputusan model tidak langsung dikirim mentah ke hardware, melainkan melewati **`ActuatorSafetyGuard`** yang menerapkan *stability window* (mencegah reaksi akibat lonjakan sesaat), *rate limiting*, batas durasi pompa, dan *cooldown*.
3. **Lapisan *User Experience, PWA & Multimodal AI* (Streamlit PWA + Gemini + Telegram):**
   - **Dashboard PWA (`dashboard/app.py`):** Antarmuka responsif bergaya *dark-emerald glassmorphism* dengan **login 2 peran (`User` & `Admin`)**, *Crop Profiles* (*Selada*, *Cabai*, *Tomat*, *Umum*), grafik tren historis, dan *Built-in Simulation Mode*.
   - **Asisten Suara Gemini (`backend/llm_assistant.py`):** Mendukung **5 template pertanyaan cepat**, **Direct Audio** (rekaman suara dikirim langsung ke Gemini tanpa STT terpisah), riwayat percakapan, serta keluaran suara **TTS (`gTTS`)** ke browser HP maupun speaker perangkat (**MAX98357A + Speaker 8Ω 3W**).
   - **Bot Telegram (`backend/telegram_bot.py`):** Memberikan perintah `/status`, `/alert_on`, `/alert_off`, dan tanya-jawab Gemini AI langsung dari aplikasi chat.

---

## 4. SYSTEM ARCHITECTURE

Alur komunikasi dan pemrosesan data pada **GreenhouseGuard** berjalan secara *end-to-end* dan terpisah secara modular:

```text
+-------------------------------------------------------------------------+
| 1. EDGE NODE (ESP32 + Extender, 12V -> Dual 5V Buck Power Bus)          |
|  [DHT11/22 GPIO4] [Soil ADC1 GPIO34] [LDR ADC1 GPIO35]                  |
|  [Sakelar Servo GPIO32] [Tombol Pompa GPIO33] [Tombol User GPIO21]      |
+-----------------------------------+-------------------------------------+
                                    | JSON Telemetry (tiap 2 detik)
                                    | Topik: greenhouse/sensors (TLS 8883)
                                    v
+-------------------------------------------------------------------------+
| 2. CLOUD MQTT BROKER (EMQX Cloud: g5f12583.ala.asia-southeast1.emqxsl.com)|
+--------+--------------------------+---------------------------+---------+
         |                          |                           |
         v                          v                           v
+--------------------+   +-----------------------+   +--------------------+
| 3. PYTHON ML BRIDGE|   | 4. DASHBOARD PWA      |   | 5. TELEGRAM BOT    |
| (mqtt_bridge.py)   |   | (Streamlit Cloud)     |   | (telegram_bot.py)  |
| - Validasi batas   |   | - Login Admin / User  |   | - /status          |
| - RandomForest ML  |   | - Live Cards & Charts |   | - /alert_on /off   |
| - SafetyGuard      |   | - Crop Profiles       |   | - Gemini AI Chat   |
|                    |   | - Built-in Simulator  |   |                    |
| Publikasi ke:      |   | - Gemini Direct Audio |   |                    |
| - greenhouse/      |   | - TTS (HP & MAX98357A)|   |                    |
|   prediction       |   +-----------------------+   +--------------------+
| - greenhouse/      |
|   actuator         |
| - greenhouse/health|
+---------+----------+
          | Perintah Aktuator Aman (JSON)
          v
+-------------------------------------------------------------------------+
| 6. EKSEKUSI FISIK & FAIL-SAFE DI ESP32                                  |
|  [Servo MG90 GPIO18] [Relay Pompa 12V GPIO23] [Relay Kipas 12V GPIO16]  |
|  [Buzzer GPIO19] + Watchdog 20 detik -> Safe Fallback (Pompa OFF)       |
+-------------------------------------------------------------------------+
```

**Konfigurasi Terpusat (`mqtt_config.json` & `backend/mqtt_config.py`):**
Seluruh layanan Python (`mqtt_bridge.py`, `dashboard/app.py`, `telegram_bot.py`, `simulate_esp32.py`) membaca konfigurasi broker, port (`8883`), `use_tls`, kredensial, serta topik MQTT dari satu file `mqtt_config.json` (atau `st.secrets` di Streamlit Cloud). Sementara itu, `backend/mqtt_config.py` secara otomatis menghasilkan file C++ `firmware/greenhouse_esp32/mqtt_secrets.h` agar ESP32 dan backend tidak pernah mengalami ketidakcocokan alamat broker maupun topik.

---

## 5. HARDWARE & SOFTWARE COMPONENTS

### 5.1 Daftar Komponen Perangkat Keras (*Hardware*) & Pemetaan Pin ESP32

| Komponen Perangkat Keras | Spesifikasi Teknis | Pin ESP32 / Jalur Daya | Fungsi & Keterangan Rangkaian |
| :--- | :--- | :--- | :--- |
| **Mikrokontroler Utama** | ESP32 DevKit V1 + *Expansion/Extender Board* | `5V` / `VIN` (dari **Buck #2**), `GND` | Membaca sensor, koneksi Wi-Fi `KUANTAN` & MQTT TLS, serta mengendalikan aktuator. |
| **Sensor Suhu & Kelembapan** | DHT11 / DHT22 (Digital Single-Bus) | **GPIO 4**, `3,3V`, `GND` | Mengukur suhu udara (`°C`) dan kelembapan relatif udara (`% RH`) dengan validasi `NaN`. |
| **Sensor Kelembapan Tanah** | Capacitive Soil Moisture Sensor (Analog 12-bit) | **GPIO 34** (*ADC1*), `3,3V`, `GND` | Menggunakan kanal **ADC1** (*input-only*) karena kanal ADC2 konflik saat Wi-Fi aktif. |
| **Sensor Intensitas Cahaya** | LDR + Resistor Pembagi Tegangan `10kΩ` | **GPIO 35** (*ADC1*), `3,3V`, `GND` | Mengukur intensitas cahaya (`0` = terang, `4095` = gelap) pada kanal **ADC1**. |
| **Aktuator Ventilasi** | Motor Servo MG90 360° (*Continuous Rotation*) | **GPIO 18** (*PWM*), `5V` (**Buck #1**), `GND` | Membuka katup ventilasi (`90° CCW`) saat panas dan menutup kembali (`90° CW`). |
| **Aktuator Irigasi** | Pompa Air DC `12V` | Relay **IN1** → **GPIO 23**, Load `12V` (`COM`–`NO`) | Mengalirkan air saat terdeteksi `Water_Stress` / `Multiple_Stress`. |
| **Aktuator Pendingin** | Kipas DC `12V` | Relay **IN2** → **GPIO 16**, Load `12V` (`COM`–`NO`) | Membantu sirkulasi udara dan penurunan suhu/kelembapan berlebih. |
| **Driver Aktuator** | Modul Relay 5V (2-Ch / 4-Ch *Active-LOW*) | `VCC` → `5V` (**Buck #1**), `GND` → `Common GND` | Isolasi beban `12V`; dikendalikan dengan teknik *open-drain* pada pin GPIO ESP32. |
| **Indikator Audio** | Buzzer Aktif `3,3V–5V` | **GPIO 19**, `GND` | Memberi bunyi bip saat koneksi berhasil, tombol ditekan, atau galat sensor. |
| **Sakelar Manual Servo** | Sakelar Toggle Latching 2-Pin | **GPIO 32**, `GND` (`INPUT_PULLUP`) | Posisi ON (`LOW`) memaksa pintu ventilasi tetap terbuka secara manual. |
| **Tombol Manual Pompa** | Pushbutton Taktil 4-Pin (Kaki Diagonal) | **GPIO 33**, `GND` (`INPUT_PULLUP`) | Tekan sesaat untuk menyalakan/mematikan pompa secara manual (tetap patuh batas 10 dtk). |
| **Tombol Interaksi User** | Pushbutton Taktil 4-Pin (Kaki Diagonal) | **GPIO 21**, `GND` (`INPUT_PULLUP`) | Pemicu cepat (*Push-to-Talk* / permintaan status suara) dari unit fisik. |
| **Sistem Audio Output** | Amplifier I2S **MAX98357A** + Speaker `8Ω 3W` | Di **Raspberry Pi** (`GPIO 18/19/21`) atau **ESP32** (`GPIO 25/26/27`) | Memutar keluaran suara TTS dari Gemini AI secara fisik di dekat prototipe. |

### 5.2 Arsitektur Catu Daya Terpadu (*Single-Source 12V Power Bus*)
Pada tahap awal prototipe, sistem masih memakai tiga tempat baterai terpisah (3 sel 18650 untuk pompa, 2 sel untuk servo, dan 1 sel untuk ESP32). Konfigurasi lama tersebut menyulitkan pengisian daya, membuat kabel berantakan, dan menyebabkan **servo MG90 menerima `7,4V–8,4V`** (melebihi batas aman `4,8V–6,0V`).

Untuk Stage 4, sistem catu daya ditingkatkan menjadi **Single-Source Power Bus**:
- **Sumber Utama Tunggal:** **1× Adaptor `12V 3A–5A`** (melalui *Female DC Jack 5,5×2,1 mm* terminal baut) untuk demo indoor yang stabil, atau **1× Paket Baterai 3S 18650 (`11,1V–12,6V`) + BMS 3S** untuk operasi portabel, dilengkapi **1 Sakelar Utama (*Master Switch*)**.
- **Jalur `12V` Langsung:** Mengalirkan daya langsung menuju terminal `COM` Relay 1 (**Pompa `12V`**) dan Relay 2 (**Kipas `12V`**).
- **Buck Converter #1 (`LM2596` / `MP1584EN` `12V → 5,0V`):** Khusus menyuplai **Servo MG90** dan **VCC Modul Relay `5V`** agar servo bekerja tepat pada tegangan nominal `5,0V`.
- **Buck Converter #2 (`LM2596` / `MP1584EN` `12V → 5,0V`):** Khusus menyuplai **ESP32 Extender (`5V` / `VIN`)** agar lonjakan arus saat servo atau pompa menyala tidak pernah menyebabkan *brownout* (ESP32 *restart* atau Wi-Fi putus).
- **Common Ground:** Seluruh kutub negatif (`GND`) dari sumber `12V`, Buck #1, Buck #2, Modul Relay, Servo, dan ESP32 dihubungkan ke satu rel massa bersama. *(Saat mengunggah kode lewat USB laptop, suplai Buck #2 dimatikan terlebih dahulu lewat Master Switch).*

### 5.3 Daftar Perangkat Lunak, Tools & Pustaka
| Perangkat Lunak / Pustaka | Versi / Lingkungan | Peran Fungsional |
| :--- | :--- | :--- |
| **Arduino IDE + ESP32 Core** | C++ (`PubSubClient`, `ArduinoJson`, `ESP32Servo`, `DHT`, `LittleFS`, `Preferences`) | Firmware *edge* untuk akuisisi data, pencatatan *offline*, keamanan aktuator, dan MQTT TLS. |
| **Python** | Python `3.10+` (Virtual Environment `.venv`) | Pelatihan ML, layanan inferensi, simulator, *serial logger*, bot Telegram, dan dashboard. |
| **Scikit-learn, Pandas, NumPy, Joblib** | `scikit-learn>=1.5.0`, `pandas>=2.0.0`, `joblib>=1.3.0` | Pembersihan dataset, pemisahan grup `trial_id`, pelatihan `RandomForestClassifier`, dan ekspor `.pkl`. |
| **Paho-MQTT & EMQX Cloud** | `paho-mqtt>=2.0.0` (Port `8883` TLS) | Komunikasi *publish-subscribe* dua arah berkeamanan TLS antara ESP32, Python, dan Dashboard. |
| **Streamlit & PWA Assets** | `streamlit>=1.35.0`, `manifest.json`, `sw.js` | Aplikasi web pemantauan *real-time* yang dapat di-install di HP (*Progressive Web App*). |
| **Google GenAI & gTTS** | `google-genai>=1.0.0` (`gemini-3.5-flash-lite`), `gTTS>=2.5.0` | Asisten AI multimodal (*Text* + *Direct Audio*) dan konversi jawaban menjadi audio MP3. |
| **TinkerCAD** | CAD Berbasis Web | Perancangan *3D enclosure* dan ekspor file `.stl` / gambar teknik ISO A1. |

---

## 6. AI INTEGRATION & DECISION LOGIC

### 6.1 Pengumpulan Dataset Nyata & Metode Pelabelan (`data_collection.ino` + `serial_logger.py`)
Seluruh data latih berasal dari **pembacaan fisik sensor ESP32** di berbagai kondisi uji (`trial_id`), bukan data sintetis. Untuk mendukung pengambilan data baik saat terhubung ke laptop maupun saat ditinggalkan di luar ruangan memakai baterai, tim mengembangkan sistem pengumpulan data mode ganda:
- **Firmware `firmware/data_collection/data_collection.ino`:** Membaca rata-rata 10 sampel ADC (mengurangi *noise* sensor analog) dan mengirim baris CSV ke USB Serial (`115200` baud), sekaligus menyimpannya ke memori flash internal ESP32 (**`LittleFS` `/log.csv`**). Parameter `trial_id` dan `label` disimpan di memori non-volatil (**`Preferences` / NVS**) agar tidak hilang ketika ESP32 dipindah ke baterai.
- **Skrip `firmware/data_collection/serial_logger.py`:** Mendukung mode *live logging* serta perintah `--dump --clear-after-dump` untuk mengunduh rekaman *offline* dari flash ESP32 ke `dataset/greenhouse_dataset.csv` dengan validasi skema dan format waktu ISO-8601.

Dari **3.679 rekaman mentah**, dilakukan pembersihan teraudit (`cleaning_log.json`): mengeluarkan **348 baris** kelas `Test` dan **130 baris** sesi transisi, sehingga menghasilkan **3.201 sampel bersih** pada **7 kelas**:

| Label Kelas | Sampel Bersih | Suhu Rata-Rata (°C) | Kelembapan Udara (%) | Soil Moisture (ADC) | Light (ADC) |
| :--- | :---: | :--- | :--- | :--- | :--- |
| `Optimal` | 454 | 42,20 (41,1–43,9) | 34,02 (30,6–35,6) | 1.147 (972–1.226) | 0 (Terang) |
| `Heat_Stress` | 282 | 48,14 (45,5–49,6) | 20,14 (15,3–25,7) | 1.401 (1.161–1.668) | 0 (Terang) |
| `Water_Stress` | 585 | 41,92 (37,5–47,4) | 37,66 (25,4–50,4) | 1.793 (hingga 3.158) | 0,23 (0–103) |
| `Low_Light` | 450 | 30,05 (30,0–30,3) | 97,90 (95,2–100,0) | 1.494 (852–2.174) | 4.054 (3.945–4.095) |
| `Multiple_Stress` | 594 | 30,25 (30,0–30,5) | 99,46 (97,8–100,0) | 2.609 (2.278–2.846) | 4.095 (Gelap) |
| `Overwatered` | 536 | 42,07 (41,0–43,5) | 34,33 (32,2–36,6) | 906 (588–1.061) | 0 (0–0) |
| `Soil_Out_Of_Pot` | 300 | 39,95 (29,9–46,9) | 50,05 (23,5–96,6) | 3.616 (3.381–3.885) | 1.365 (0–4.095) |

![Gambar 6.1 Distribusi Jumlah Sampel Bersih per Kelas pada Dataset GreenhouseGuard](../machine_learning/evaluation/class_distribution.png)

*Gambar 6.1 Distribusi Jumlah Sampel Bersih per Kelas pada Dataset GreenhouseGuard (Total = 3.201 Sampel)*

![Gambar 6.2 Sebaran Nilai Fitur Sensor pada Tiap Kelas](../machine_learning/evaluation/feature_distributions.png)

*Gambar 6.2 Sebaran Nilai Fitur Sensor (`temperature`, `humidity`, `soil_moisture`, `light`) pada Tiap Kelas*

### 6.2 Pelatihan Model, Anti-Leakage Split & Evaluasi (`training.ipynb`)
Karena sensor membaca data setiap 2 detik, pembacaan yang berdekatan dalam satu sesi percobaan sangat mirip. Jika dataset dipecah secara acak (*random split*), model akan "menghafal" pola sesi (*data leakage*). Oleh karena itu, `training.ipynb` menggunakan **`GroupShuffleSplit` dan `StratifiedGroupKFold` berbasis `trial_id`**, sehingga **1.019 sampel uji** berasal dari sesi yang terpisah sepenuhnya dari data latih.

Model **`RandomForestClassifier`** dilatih pada urutan fitur tetap `[temperature, humidity, soil_moisture, light]` dan menghasilkan metrik evaluasi berikut:

| Kelas Kondisi | Precision | Recall | F1-Score | Support (Sampel Uji) |
| :--- | :---: | :---: | :---: | :---: |
| `Optimal` | 0,7194 | 1,0000 | 0,8368 | 100 |
| `Heat_Stress` | 0,9009 | 1,0000 | 0,9479 | 100 |
| `Water_Stress` | 1,0000 | 0,8156 | 0,8984 | 385 |
| `Low_Light` | 1,0000 | 1,0000 | 1,0000 | 33 |
| `Multiple_Stress` | 0,9054 | 1,0000 | 0,9504 | 201 |
| `Overwatered` | 1,0000 | 1,0000 | 1,0000 | 100 |
| `Soil_Out_Of_Pot` | 1,0000 | 1,0000 | 1,0000 | 100 |
| **Accuracy** | — | — | **0,9303** | **1.019** |
| **Macro Avg** | 0,9322 | 0,9737 | 0,9476 | 1.019 |
| **Weighted Avg** | 0,9441 | 0,9303 | 0,9307 | 1.019 |

![Gambar 6.3 Confusion Matrix Model Random Forest](../machine_learning/evaluation/confusion_matrix.png)

*Gambar 6.3 Confusion Matrix (Counts dan Row-Normalized) pada 1.019 Sampel Pengujian*

![Gambar 6.4 Feature Importance Model Random Forest](../machine_learning/evaluation/feature_importance.png)

*Gambar 6.4 Random Forest Feature Importances (`Mean Decrease in Impurity`)*

**Analisis Evaluasi:**
- Akurasi keseluruhan mencapai **93,03%** (948 prediksi tepat dari 1.019 sampel). Enam kelas mencapai *recall* **100%**.
- `Water_Stress` memiliki *precision* `1,0000` namun *recall* `0,8156` (314 benar; 39 diprediksi sebagai `Optimal`, 11 sebagai `Heat_Stress`, 21 sebagai `Multiple_Stress` pada batas transisi kekeringan).
- Kontribusi fitur menunjukkan **`soil_moisture` (~53%)** sebagai penentu utama, diikuti **`humidity` (~26%)**, **`temperature` (~14%)**, dan **`light` (~6%)**.

### 6.3 Logika Keputusan ML & `ActuatorSafetyGuard` (`inference.py` & `mqtt_bridge.py`)
Seluruh aksi aktuator diputuskan oleh keluaran model ML, **bukan `if-else` ambang batas manual**, kemudian diamankan oleh `ActuatorSafetyGuard`:
1. **Validasi Fisik (`SENSOR_BOUNDS`):** Menolak nilai `NaN`, tak hingga, `temperature` di luar `[-20, 80]°C`, `humidity` di luar `[0, 100]%`, atau `soil_moisture` di luar `[0, 4095]`.
2. **Pemetaan Aksi ML (`ACTUATOR_RESPONSE_MAP`):**
   - `Optimal` / `Low_Light` → Ventilasi `NORMAL` (`0°`), Pompa `OFF`.
   - `Heat_Stress` → Ventilasi `OPEN` (`90° CCW`), Pompa `OFF` (+ Kipas `ON`).
   - `Water_Stress` → Ventilasi `NORMAL`, Pompa `ON`.
   - `Multiple_Stress` → Ventilasi `OPEN`, Pompa `ON` (+ Kipas `ON`).
   - `Overwatered` / `Soil_Out_Of_Pot` → Pompa dikunci `OFF` (*interlock* keamanan).
3. **Lapisan Pengaman (`ActuatorSafetyGuard`):**
   - *Prediction Stability Window:* Membutuhkan `N` prediksi berturut-turut yang konsisten sebelum mengubah aktuator agar tidak terpicu *noise* sesaat.
   - *Command Rate Limiting:* Jeda minimal antar pembaruan perintah rutin (`5 detik`), tetapi **pemutusan darurat pompa (`ON -> OFF`) selalu dieksekusi seketika**.
   - *Pump Duration & Cooldown:* Pompa dibatasi maksimal `10 detik` menyala terus-menerus, diikuti *cooldown* `20 detik` agar air sempat meresap ke tanah.
   - *Stale Sensor Fallback:* Jika data sensor berhenti > `15 detik`, sistem otomatis mengirim `SAFE_FALLBACK` (pompa `OFF`).

---

## 7. PROTOTYPE IMPLEMENTATION

### 7.1 Implementasi Firmware ESP32 (`greenhouse_esp32.ino`)
1. **Koneksi Wi-Fi & MQTT TLS (`WiFiClientSecure`):** Memuat kredensial dari `mqtt_secrets.h` dan terhubung ke EMQX Cloud port `8883` dengan mekanisme *auto-reconnect* non-blocking tiap `5 detik`.
2. **Kendali Relay *Open-Drain* (`writePumpPin`):** Pada pengujian awal, modul relay *active-LOW* `5V` tetap terkunci menyala saat diberi sinyal `3,3V` (`HIGH`) dari ESP32 karena selisih `5V - 3,3V = 1,7V` masih memicu optocoupler. Solusinya, pin `GPIO 23` diatur menjadi `pinMode(PUMP_PIN, INPUT)` (mengambang/putus arus) untuk **OFF** dan `OUTPUT LOW` untuk **ON**.
3. **Kendali Servo 360° & Pencegahan *Drift*:** Untuk membuka katup ventilasi `90° CCW`, servo digerakkan dengan pulsa `1500 + SPEED_OFFSET` dengan *soft-stop ramp* agar pintu tidak membanting, lalu `ventServo.detach()` mencegah getaran acak saat diam.
4. **Kendali Manual Lokal (*Debounced 50 ms*):**
   - **Sakelar Servo (`GPIO 32`):** Bersifat *latching*—saat ON (`LOW`), variabel `manualServoOverride` mengunci pintu tetap terbuka dan tidak ditutup oleh perintah MQTT sampai sakelar dikembalikan ke OFF.
   - **Tombol Pompa (`GPIO 33`):** Bersifat *momentary toggle* untuk menyalakan/mematikan pompa secara manual dengan tetap mematuhi batas `MAX_PUMP_ON_MS` (`10 detik`).
5. **Local Safety Watchdog:** Jika ESP32 kehilangan koneksi Wi-Fi/MQTT atau tidak menerima pembaruan perintah selama `20 detik`, `enterSafeFallback()` langsung mematikan pompa dan menutup ventilasi (kecuali sedang di-*override* sakelar manual).

### 7.2 Diagram Skematik Rangkaian Perangkat Keras
![Diagram Skematik Rangkaian GreenhouseGuard](../hardware/wiring_diagram.png)

*Gambar 7.1 Diagram Skematik Rangkaian Perangkat Keras Prototipe GreenhouseGuard*

*(Catatan: Lampirkan foto aktual perakitan kabel & modul di dalam prototipe fisik pada bagian ini sebelum pencetakan final.)*

---

## 8. TESTING, BUG LOG & OPTIMIZATION

### 8.1 Tabel Pengujian Fungsionalitas End-to-End
| Skenario Uji | Input / Kondisi Uji | Hasil Prediksi ML | Respons Aktuator & Sistem | Status |
| :--- | :--- | :--- | :--- | :---: |
| **1. Kondisi Optimal** | Suhu `42,2°C`, RH `34%`, Soil `1147`, Light `0` | `Optimal` | Ventilasi `NORMAL` (`0°`), Pompa `OFF`, status hijau di dashboard. | **Berhasil** |
| **2. Stres Panas** | Suhu `48,1°C`, RH `20,1%`, Soil `1401`, Light `0` | `Heat_Stress` | Servo membuka `90° CCW`, Kipas `ON`, Pompa `OFF`, alert Telegram terkirim. | **Berhasil** |
| **3. Stres Kekeringan** | Tanah kering (ADC `2400`), Light `0` | `Water_Stress` | Ventilasi `NORMAL`, Pompa `ON` maks. `10 dtk` lalu `cooldown` `20 dtk`. | **Berhasil** |
| **4. Cahaya Rendah** | Ruang gelap (Light ADC `4054`), Soil `1494` | `Low_Light` | Ventilasi `NORMAL`, Pompa `OFF`, peringatan cahaya rendah tampil di dashboard. | **Berhasil** |
| **5. Stres Ganda** | Tanah kering (`2609`) + Gelap (`4095`) | `Multiple_Stress` | Servo membuka `90° CCW` + Pompa `ON` aman + notifikasi darurat. | **Berhasil** |
| **6. Kelebihan Air & Probe Lepas** | Soil `906` (`Overwatered`) / `3616` (`Soil_Out_Of_Pot`) | Sesuai kelas | Pompa terkunci `OFF` (*safety interlock*) mencegah genangan / kering palsu. | **Berhasil** |
| **7. Uji Fail-Safe & Offline** | Memutus Wi-Fi / mematikan `mqtt_bridge.py` | `SAFE_FALLBACK` | ESP32 memutus arus pompa ke kondisi aman dalam `< 20 dtk`. | **Berhasil** |
| **8. Uji Simulator & Gemini AI** | Simulasi 7 skenario + 5 Template + Direct Audio + TTS | Sesuai skenario | Dashboard & Bot Telegram merespons real-time; Gemini menjawab & bersuara. | **Berhasil** |

### 8.2 Bug Log & Penyelesaian Masalah Lapangan
| ID | Masalah (*Issue*) | Kemungkinan Penyebab (*Possible Cause*) | Solusi yang Diterapkan (*Fix*) |
| :--- | :--- | :--- | :--- |
| **B-01** | Sensor Soil & LDR gagal terbaca saat Wi-Fi aktif | Pin **ADC2** pada ESP32 diblokir oleh driver Wi-Fi. | Memindahkan sinyal analog ke **GPIO 34** dan **GPIO 35** pada kanal **ADC1**. |
| **B-02** | ESP32 *brownout / restart* saat pompa & servo menyala | Lonjakan arus awal aktuator menjatuhkan tegangan rel `5V` bersama. | Memisahkan catu daya menjadi **12V Bus → Dual 5V Buck** (Buck #1 Servo/Relay, Buck #2 ESP32). |
| **B-03** | Relay *active-LOW* `5V` tetap menyala & tidak bisa mati lewat tombol | Tegangan `HIGH` ESP32 (`3,3V`) masih menyisakan beda potensial `1,7V` terhadap `VCC 5V`. | Mengubah kendali `GPIO 23` ke mode ***open-drain*** (`INPUT` = OFF, `OUTPUT LOW` = ON). |
| **B-04** | Servo 360° MG90 berputar acak / bergetar saat diam | PWM *jitter* saat idle dan tegangan baterai 2S (`7,4V`) melebihi rating `6V`. | Menurunkan suplai servo ke **`5,0V`** (Buck #1) dan memanggil `ventServo.detach()` setelah berhenti. |
| **B-05** | Error kompilasi Arduino: `'ButtonState' was not declared` | Preprocessor Arduino IDE memindahkan prototipe fungsi di atas definisi `struct`. | Mengubah parameter `updateDebouncedState(int idx)` menjadi indeks integer array. |
| **B-06** | Gemini API mengembalikan `404 NOT_FOUND` (`gemini-2.5-flash`) | Model `gemini-2.5-flash` dihentikan untuk pengguna baru pada SDK terbaru. | Memperbarui default model di `llm_assistant.py` ke **`gemini-3.5-flash-lite`**. |
| **B-07** | Streamlit Cloud error `ImportError: cannot import name 'CROP_PROFILES'` | Tidak ada `backend/__init__.py` & cache `sys.modules` saat hot-reload cloud. | Menambahkan `backend/__init__.py`, *resilient imports*, dan melakukan *Reboot app*. |

### 8.3 Evaluasi Optimasi (*Before – After Optimization*)
| Parameter | Kondisi Sebelum (*Before*) | Kondisi Sesudah Optimasi (*After*) | Dampak Terukur |
| :--- | :--- | :--- | :--- |
| **Accuracy & Kebocoran Data** | Pemisahan acak berisiko *data leakage*; model awal masih 5 kelas. | *Group split* ketat berbasis `trial_id` dengan **7 kelas** (3.201 sampel bersih). | Akurasi uji objektif **93,03%** pada 1.019 sampel terpisah. |
| **Stabilitas Daya & Sinyal** | 3 baterai terpisah; ESP32 sering *reset* & servo kelebihan tegangan (`7,4V`). | **Single-Source 12V + Dual 5V Buck** + *open-drain* relay + `10x` rata-rata ADC. | Zero *brownout*, pembacaan ADC halus, relay & servo patuh perintah. |
| **Efisiensi & Modularitas Kode** | Kredensial MQTT tersebar & *hardcoded* di 4 file berbeda. | Konfigurasi terpusat `mqtt_config.json` + generator `mqtt_secrets.h` + modul `llm_assistant.py`. | Perubahan broker/Wi-Fi cukup di 1 file; kode mudah dirawat. |
| **Keamanan & Latensi Komunikasi** | Broker publik tanpa TLS & tanpa *watchdog* di ESP32. | **EMQX Cloud TLS (Port 8883)** + *ActuatorSafetyGuard* + *Watchdog* lokal `20 dtk`. | Komunikasi terenkripsi dan pompa aman meski internet putus. |

---

## 9. SYSTEM FEASIBILITY & SCALABILITY

### 9.1 Kelayakan Teknologi (*System Feasibility*)
Seluruh komponen yang digunakan pada **GreenhouseGuard** bersifat *off-the-shelf* (mudah dibeli di toko elektronika lokal/marketplace), berbiaya rendah, dan memakai ekosistem perangkat lunak sumber terbuka (*Arduino Core*, *Python*, *Scikit-learn*, *Streamlit*) serta layanan *Free Tier* (*EMQX Cloud*, *Streamlit Community Cloud*, *Gemini API*, *Telegram Bot API*).

### 9.2 Estimasi Rincian Biaya Tambahan (Di Luar Kit Utama Stage 4)
Sesuai batasan panduan Stage 4 (maksimum biaya tambahan **Rp1.000.000,- per tim**), berikut rincian komponen tambahan yang digunakan:

| Komponen Tambahan | Qty | Estimasi Harga (IDR) |
| :--- | :---: | :---: |
| Amplifier Audio I2S **MAX98357A** + Speaker `8Ω 3W` | 1 set | Rp45.000 |
| **Buck Converter** `LM2596` / `MP1584EN` (`12V → 5V`) | 2 pcs | Rp30.000 |
| **Adaptor `12V 3A`** + **Female DC Jack 5,5×2,1 mm** | 1 set | Rp48.000 |
| **Modul Relay 5V** (Tambahan untuk Kipas `12V` / 4-Ch) | 1 pcs | Rp38.000 |
| **Kipas DC `12V`** + **Pompa Air `12V`** + **Servo MG90** *(jika di luar kit)* | 1 set | Rp95.000 |
| **Sakelar Toggle**, **Pushbutton 4-Pin**, **BMS 3S**, **Kabel & Terminal** | 1 paket | Rp44.000 |
| *(Opsional)* **Raspberry Pi Zero 2 W + MicroSD 32GB + USB Mic** *(untuk audio standalone)* | 1 set | Rp450.000 |
| **Total Estimasi Biaya Tambahan** *(Tanpa Pi / Dengan Pi)* | — | **Rp300.000** / **Rp750.000** *(Masih < Rp1.000.000,-)* |

### 9.3 Potensi Pengembangan Skala (*Scalability*)
1. **Multi-Node Zona Rumah Kaca:** Arsitektur MQTT memungkinkan penambahan puluhan node ESP32 (`esp32-zona-02`, `esp32-zona-03`) ke satu *inference bridge* dan satu dashboard yang sama cukup dengan membedakan `device_id` di payload JSON.
2. **Transisi ke Rumah Kaca Komersial:** Untuk skala pertanian komersial, relay `10A` pada jalur DC dapat diganti dengan kontaktor AC/pompa bertekanan tinggi dan sensor industri berstandar RS-485/Modbus tanpa mengubah logika inti ML maupun dashboard PWA.

---

## 10. 3D ENCLOSURE DESIGN (TINKERCAD)

Untuk melindungi papan ESP32, *extender*, modul relay, dan *buck converter* dari kelembapan tinggi serta cipratan air irigasi, dirancang sebuah *3D enclosure* (wadah pelindung mekanik) mengacu pada gambar teknik standar *First Angle Projection* (ISO A1, skala `1:1`, satuan milimeter) oleh **Juan Howard Wijaya** (selanjutnya difinalisasi dan diekspor ke format **`.stl`** melalui **TinkerCAD**).

| Parameter Geometri / Fitur | Spesifikasi Dimensi (mm) | Fungsi pada Desain Mekanik |
| :--- | :---: | :--- |
| **Lebar Total (*Front View*)** | `140,00 mm` | Lebar bodi utama penampung ESP32 extender, relay, dan buck converter. |
| **Panjang / Kedalaman (*Top & Right Side*)** | `173,00 mm` | Kedalaman ruang agar kabel jumper dan terminal daya tidak tertekuk tajam. |
| **Tinggi Total (*Front & Right Side*)** | `187,80 mm` | Ketinggian total struktur dasar hingga kompartemen bagian atas. |
| **Lubang Sirkular `F1` (*Front View*)** | `Ø 15,00 mm` (`X=70,27`, `Y=122,00`) | Jalur keluar-masuk kabel sensor (DHT, Soil, LDR) agar rapi dan terpisah. |
| **Lubang Sirkular `F2` (*Front View*)** | `Ø 15,00 mm` (`X=70,27`, `Y=98,00`) | Jalur selang air/kabel aktuator (Pompa 12V, Kipas 12V, Servo) agar tidak terjepit. |

**Pemenuhan 6 Kriteria Desain Enclosure Stage 4:**
1. **Dimension:** Ruang dalam (`140 × 173 mm`) dihitung agar ESP32 extender, modul relay, dan dua buck converter memiliki kelonggaran pemasangan yang pas.
2. **Ventilation:** Desain memiliki bukaan atas (*Top View*) dan ruang sirkulasi agar panas dari regulator daya dan ESP32 tidak terperangkap di dalam casing.
3. **Component Placement:** Struktur kompartemen bertingkat memisahkan ruang elektronika kering di bagian bawah dari jalur mekanik/selang di bagian atas.
4. **Accessibility:** Port USB ESP32, jack adaptor `12V`, sakelar manual servo (`GPIO 32`), tombol pompa (`GPIO 33`), dan tombol interaksi user (`GPIO 21`) diposisikan di sisi yang mudah dijangkau tanpa membongkar casing.
5. **Sensor Placement:** Sensor DHT11/22 dan LDR ditempatkan menjorok keluar / menghadap area terbuka rumah kaca agar pembacaan suhu, kelembapan, dan cahaya tidak terhalang dinding casing.
6. **Assembly:** Casing dirancang modular sehingga komponen mudah dipasang dan dilepas saat perawatan maupun penggantian kabel.

*(Catatan: Sisipkan tangkapan layar desain 3D di TinkerCAD serta foto prototipe fisik yang sudah terpasang di dalam casing pada bagian ini sebelum pengumpulan akhir.)*

---

## 11. CREATIVITY & INNOVATION JUSTIFICATION

| Elemen Penilaian | Penjelasan Keunikan & Nilai Tambah GreenhouseGuard |
| :--- | :--- |
| **Keunikan Proyek Dibanding Lainnya** | Menggabungkan **3 lapis kecerdasan** sekaligus: (1) *Random Forest* multivariabel berbasis data eksperimen nyata 7 kelas (termasuk deteksi anomali fisik `Overwatered` dan `Soil_Out_Of_Pot`), (2) *Hardware & Software Safety Interlock* (*open-drain* relay, batas pompa, *cooldown*, *fail-safe*), dan (3) **Gemini Direct Audio + TTS + PWA + Telegram Bot**. |
| **Nilai Tambah Dibanding Solusi Konvensional** | Sistem konvensional hanya memakai aturan *if-else* kaku satu variabel, tidak punya deteksi probe terlepas (`Soil_Out_Of_Pot`), tidak bisa di-install di HP, dan tidak dapat menjelaskan *"mengapa"* kondisi terjadi kepada petani awam. |
| **Potensi Dampak (*Impact*)** | Mengurangi pemborosan air irigasi hingga puluhan persen melalui penyiraman presisi berbasis kondisi nyata tanaman, mencegah kematian tanaman akibat panas ekstrem atau genangan, serta mendemokratisasi konsultasi agronomi melalui antarmuka suara berbahasa alami. |

---

## 12. OPTIONAL LLM INTEGRATION & OMNICHANNEL UX

Sesuai panduan Stage 4, **`RandomForestClassifier` tetap menjadi pengambil keputusan utama** untuk aktuator, sedangkan **LLM (`Gemini gemini-3.5-flash-lite`)** ditambahkan sebagai lapisan interaksi cerdas melalui dua kanal yang mudah diakses pengguna:

### 12.1 Dashboard Web Mobile & PWA (`dashboard/app.py`)
1. **Sistem Login Berbasis Peran (2 Role):**
   - **User (`user` / `user123`):** Tampilan bersih berfokus pada *User Experience*—menampilkan banner status tanaman berwarna dinamis, 6 kartu sensor & aktuator beranimasi, grafik historis, pilihan **Profil Tanaman** (*Selada*, *Cabai*, *Tomat*, *Umum*), serta asisten suara Gemini.
   - **Admin (`admin` / `admin123`):** Membuka **Admin Board** dengan fitur *Built-in Cloud Simulation Mode* (uji 7 skenario langsung dari HP), kontrol *manual override* aktuator via MQTT, grafik distribusi probabilitas Random Forest, ekspor log `.csv`, serta pengaturan broker MQTT dan API Key.
2. **Dukungan Progressive Web App (PWA):**
   Dilengkapi `.streamlit/config.toml`, `manifest.json`, `sw.js`, dan ikon `192×192` / `512×512` px sehingga website yang telah di-deploy (`https://greenhouse-iot-8tjq7dfymunnk3mdxwoxtz.streamlit.app`) dapat di-install ke *Home Screen* HP Android maupun iPhone seperti aplikasi native.
3. **Asisten Suara Gemini (Direct Audio + 5 Template Pertanyaan + TTS + Chat History):**
   - **5 Template Pertanyaan Cepat:** (1) *Kondisi Saat Ini*, (2) *Alasan Keputusan AI*, (3) *Saran Perawatan*, (4) *Deteksi Risiko*, dan (5) *Ringkasan Laporan*.
   - **Direct Audio (`st.audio_input`):** Rekaman mikrofon dikirim langsung sebagai *multimodal audio* ke Gemini tanpa library STT terpisah.
   - **Text-to-Speech (`gTTS`):** Jawaban Gemini (disesuaikan dengan target suhu/RH tanaman yang dipilih) langsung diubah ke MP3 dan diputar di browser HP maupun ke speaker **MAX98357A + 8Ω 3W** (`play_audio_on_device`).
   - **Riwayat Percakapan (*Chat History*):** Menyimpan seluruh tanya-jawab sesi dalam format gelembung chat interaktif.

### 12.2 Bot Telegram 2-Arah (`backend/telegram_bot.py`)
Memungkinkan siapa saja memantau kondisi rumah kaca dari aplikasi chat Telegram melalui perintah `/status` (cek data sensor & aktuator), `/alert_on` / `/alert_off` (notifikasi otomatis saat terdeteksi stres atau `SAFE_FALLBACK`), serta tanya-jawab bebas langsung ke Gemini AI.

---

## 13. TEAM ROLE DISTRIBUTION

| Anggota Tim | Jalur Kerja (*Workstream*) | Tanggung Jawab dan Keluaran Utama |
| :--- | :--- | :--- |
| **Fan Helsen** | **Firmware ESP32 & Integrasi Perangkat** | Mengembangkan firmware C++ ESP32 (`greenhouse_esp32.ino`, `data_collection.ino`, `hardware_test.ino`), kalibrasi pembacaan ADC1 (`GPIO 34/35`), logika *open-drain* relay, *soft-stop* servo + `detach()`, *LittleFS offline logging*, serta *watchdog fail-safe*. |
| **Juan Howard Wijaya** | **Hardware, Elektronika & Pemodelan 3D** | Merancang model & gambar teknik 3D *enclosure* TinkerCAD (`140 × 173 × 187,80 mm`), merancang sistem catu daya terpadu `12V → Dual 5V Buck`, merakit seluruh sensor, pompa `12V`, kipas `12V`, servo MG90, relay, speaker `MAX98357A`, buzzer, dan sakelar/tombol manual. |
| **Oliver Keith Wijaya** | **Dataset, Pemodelan ML, Backend MQTT, Dashboard PWA & LLM** | Mengelola dataset (`3.201` sampel bersih), melatih model *Random Forest* (`93,03%`), membangun konfigurasi MQTT TLS terpusat, `mqtt_bridge.py` + `ActuatorSafetyGuard`, Dashboard Streamlit PWA + login Admin/User, integrasi Gemini Direct Audio/TTS, simulator, dan Bot Telegram. |
| **Kenan Lowellim Bendiclano** | **Dokumentasi & Pengujian Terpadu** | Mengelola log eksperimen `trial_id`, menyusun tabel *Bug Log* & pengujian *end-to-end*, menyusun laporan akhir (`.docx` & `.pdf`), serta memproduksi Video Demo Prototype & Video Pitching. |

---

## 14. CONCLUSION & FUTURE DEVELOPMENT

### 14.1 Kesimpulan
Proyek **GreenhouseGuard** berhasil membuktikan integrasi penuh antara perangkat keras IoT (**ESP32 + Sensor Multivariabel + Aktuator 12V/5V**), kecerdasan buatan berbasis data nyata (**`RandomForestClassifier` dengan akurasi uji 93,03% pada 7 kelas**), komunikasi aman (**MQTT over TLS EMQX Cloud**), serta antarmuka modern yang ramah pengguna (**Dashboard PWA Mobile + Gemini Direct Audio/TTS + Bot Telegram**). Dengan perbaikan sistem catu daya tunggal `12V → Dual 5V Buck`, kendali *open-drain* relay, *safety guard* berlapis, dan desain *3D enclosure* TinkerCAD, prototipe telah memenuhi seluruh aspek keandalan teknis dan kelayakan produk untuk tahap *Innovation Launch* (Stage 4).

### 14.2 Rencana Pengembangan Lanjutan (*Future Development*)
1. **Otomasi *Grow Light* untuk `Low_Light`:** Memanfaatkan kanal cadangan `IN3` pada modul relay untuk menyalakan lampu LED spektrum tumbuh secara otomatis ketika kelas `Low_Light` terdeteksi.
2. **Integrasi *Computer Vision* pada Kamera:** Menambahkan kamera (ESP32-S3-CAM / webcam Raspberry Pi) untuk mendeteksi penyakit daun atau layu secara visual, lalu menggabungkannya dengan data sensor tanah (*multimodal sensor + vision fusion*).
3. **Peningkatan Recall `Water_Stress` & *Trend Forecasting*:** Menambah sampel pada batas transisi `Optimal ↔ Water_Stress` serta fitur *rolling delta* kelembapan tanah agar sistem dapat memprediksi stres beberapa menit sebelum terjadi.
4. **Kemandirian Penuh pada Edge / Cloud Worker:** Menjalankan `mqtt_bridge.py` dan `telegram_bot.py` secara 24/7 di Raspberry Pi Zero 2 W (bersama speaker **MAX98357A**) atau *cloud worker* sehingga seluruh sistem berjalan otonom tanpa ketergantungan pada laptop.
