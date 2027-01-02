"""Gemini LLM Assistant & TTS module for GreenhouseGuard.

Supports:
  - Cara 1 / Template Questions: Text prompt with live sensor + ML context.
  - Cara 2 (Direct Audio): Native multimodal audio input sent directly to Gemini.
  - Cara 3 (TTS Output): Converts Gemini's response to MP3 audio for mobile
    browser playback (st.audio) and optional local speaker playback (e.g.,
    Raspberry Pi + MAX98357A I2S amplifier).
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

try:
    from google import genai
    from google.genai import types
except ImportError as exc:  # pragma: no cover
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]
    _GENAI_IMPORT_ERROR = str(exc)
else:
    _GENAI_IMPORT_ERROR = ""

try:
    from gtts import gTTS
except ImportError as exc:  # pragma: no cover
    gTTS = None  # type: ignore[assignment]
    _GTTS_IMPORT_ERROR = str(exc)
else:
    _GTTS_IMPORT_ERROR = ""

DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

CROP_PROFILES: dict[str, dict[str, str]] = {
    "Selada (Lettuce)": {
        "temp": "18–24 °C",
        "humidity": "50–70 %",
        "note": "Sensitif terhadap suhu panas; butuh media lembap merata namun tidak tergenang.",
    },
    "Cabai (Chili)": {
        "temp": "24–30 °C",
        "humidity": "60–80 %",
        "note": "Tahan hangat; hindari kekeringan ekstrem saat fase berbunga.",
    },
    "Tomat (Tomato)": {
        "temp": "21–27 °C",
        "humidity": "60–75 %",
        "note": "Butuh cahaya cukup tinggi dan sirkulasi udara baik untuk mencegah jamur.",
    },
    "Umum (General)": {
        "temp": "22–30 °C",
        "humidity": "55–75 %",
        "note": "Profil standar tanaman rumah kaca tropis.",
    },
}

TEMPLATE_QUESTIONS: list[tuple[str, str]] = [
    (
        "1. Kondisi Saat Ini",
        "Bagaimana kondisi tanaman dan mikroklimat rumah kaca saat ini berdasarkan data sensor dan prediksi AI?",
    ),
    (
        "2. Alasan Keputusan AI",
        "Mengapa sistem AI mengklasifikasikan kondisi ini dan apa aksi aktuator (ventilasi servo & pompa) yang sedang dijalankan?",
    ),
    (
        "3. Saran Perawatan",
        "Apa saran tindakan perawatan terbaik yang perlu dilakukan untuk tanaman saat ini?",
    ),
    (
        "4. Deteksi Risiko",
        "Apakah ada potensi stres, bahaya, atau anomali dari tren pembacaan sensor terakhir?",
    ),
    (
        "5. Ringkasan Laporan",
        "Buatkan ringkasan singkat kondisi rumah kaca hari ini dalam 3-4 kalimat yang mudah dipahami.",
    ),
]

SYSTEM_INSTRUCTION = (
    "Kamu adalah 'Lumen', asisten agronomi cerdas yang ramah dan hangat untuk sistem rumah kaca pintar Lumen. "
    "Model Machine Learning (RandomForest) tetap menjadi pengambil keputusan utama "
    "untuk mengontrol ventilasi servo dan pompa air; tugasmu adalah menjelaskan kondisi tanaman, "
    "alasan keputusan AI, serta memberi saran perawatan yang praktis dan mudah dipahami. "
    "Jawablah dalam Bahasa Indonesia yang natural, tidak kaku/robotik, dan ringkas (maksimal 4-5 kalimat) "
    "agar nyaman dibaca di layar HP dan didengarkan lewat suara."
)


def build_greenhouse_context(
    sensors: dict[str, Any] | None,
    prediction: dict[str, Any] | None,
    actuator: dict[str, Any] | None,
    history: list[dict[str, Any]] | None = None,
    crop_name: str = "Selada (Lettuce)",
) -> str:
    """Format live GreenhouseGuard telemetry, crop profile, and ML output into a prompt context."""
    profile = CROP_PROFILES.get(crop_name, CROP_PROFILES["Umum (General)"])
    lines = [
        "=== KONDISI REAL-TIME LUMEN SMART GREENHOUSE ===",
        f"- Tanaman Dipilih: {crop_name} (Target Ideal: Suhu {profile['temp']}, RH {profile['humidity']}. Catatan: {profile['note']})",
    ]

    if sensors:
        lines.append(
            f"- Sensor: Suhu={sensors.get('temperature')} C, "
            f"Kelembapan Udara={sensors.get('humidity')} %, "
            f"Kelembapan Tanah={sensors.get('soil_moisture')} ADC (0=basah, 4095=kering), "
            f"Cahaya={sensors.get('light')} ADC (0=terang, 4095=gelap)"
        )
    else:
        lines.append("- Sensor: Belum ada data sensor terbaru.")

    if prediction:
        conf = prediction.get("confidence")
        conf_pct = f"{float(conf) * 100:.1f}%" if conf is not None else "N/A"
        lines.append(
            f"- Prediksi ML (RandomForest): {prediction.get('prediction')} "
            f"(Confidence: {conf_pct}, Status: {prediction.get('dashboard_status', '-')})"
        )
    else:
        lines.append("- Prediksi ML: Belum tersedia.")

    act = actuator or prediction
    if act:
        lines.append(
            f"- Aktuator: Ventilasi Servo={act.get('ventilation', 'NORMAL')}, "
            f"Pompa Air={act.get('pump', 'OFF')}, "
            f"Alasan={act.get('reason', '-')}"
        )

    if history and len(history) >= 2:
        recent = history[-5:]
        temps = [float(r["temperature"]) for r in recent if "temperature" in r]
        hums = [float(r["humidity"]) for r in recent if "humidity" in r]
        soils = [float(r["soil_moisture"]) for r in recent if "soil_moisture" in r]
        if temps and hums and soils:
            lines.append(
                f"- Tren {len(recent)} pembacaan terakhir: "
                f"Suhu {min(temps):.1f}–{max(temps):.1f} C, "
                f"RH {min(hums):.1f}–{max(hums):.1f} %, "
                f"Soil {int(min(soils))}–{int(max(soils))} ADC"
            )

    return "\n".join(lines)


def _get_client(api_key: str | None = None) -> Any:
    if genai is None:
        raise RuntimeError(
            f"Library `google-genai` belum terpasang di server ({_GENAI_IMPORT_ERROR}). "
            "Pastikan requirements.txt ter-install lalu Reboot app di Streamlit Cloud."
        )
    resolved_key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    if not resolved_key:
        raise ValueError(
            "GEMINI_API_KEY belum diisi. Masukkan API Key di sidebar atau set environment variable GEMINI_API_KEY."
        )
    return genai.Client(api_key=resolved_key)


def ask_gemini_text(
    question: str,
    context: str,
    api_key: str | None = None,
    model: str = DEFAULT_GEMINI_MODEL,
) -> str:
    """Send a text question + greenhouse context to Gemini."""
    client = _get_client(api_key)
    prompt = f"{context}\n\nPertanyaan Pengguna:\n{question}"
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.4,
        ),
    )
    return (response.text or "").strip()


def ask_gemini_audio(
    audio_bytes: bytes,
    mime_type: str,
    context: str,
    api_key: str | None = None,
    model: str = DEFAULT_GEMINI_MODEL,
) -> str:
    """Send raw recorded audio directly to Gemini (Direct Audio multimodal mode)."""
    client = _get_client(api_key)
    prompt = (
        f"{context}\n\n"
        "Dengarkan pertanyaan pengguna pada rekaman audio berikut dan jawab dengan ramah sebagai Lumen "
        "berdasarkan data real-time di atas."
    )
    response = client.models.generate_content(
        model=model,
        contents=[
            prompt,
            types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
        ],
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.4,
        ),
    )
    return (response.text or "").strip()


def synthesize_speech_mp3(text: str, lang: str = "id") -> bytes:
    """Convert text response into MP3 audio bytes using gTTS."""
    if gTTS is None:
        raise RuntimeError(f"Library `gTTS` belum terpasang ({_GTTS_IMPORT_ERROR}).")
    buf = io.BytesIO()
    tts = gTTS(text=text, lang=lang, slow=False)
    tts.write_to_fp(buf)
    buf.seek(0)
    return buf.read()


def play_audio_on_device(mp3_bytes: bytes) -> tuple[bool, str]:
    """Best-effort local playback on Raspberry Pi / Linux (e.g., MAX98357A speaker)."""
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        tmp.write(mp3_bytes)
        tmp_path = Path(tmp.name)

    try:
        for player in ("mpg123", "ffplay", "mpv", "cvlc"):
            exe = shutil.which(player)
            if exe:
                args = [exe, "-q", str(tmp_path)] if player == "mpg123" else [exe, "-nodisp", "-autoexit", str(tmp_path)]
                if player in ("mpv", "cvlc"):
                    args = [exe, "--no-video", str(tmp_path)]
                subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True, f"Memutar audio melalui `{player}`."
        return False, "Pemutar audio CLI (`mpg123`/`ffplay`) tidak ditemukan; audio diputar lewat browser."
    except Exception as exc:
        return False, f"Gagal memutar di speaker lokal: {exc}"
