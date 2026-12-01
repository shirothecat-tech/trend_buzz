import os
import json
import time
import re
import requests
import feedparser
from bs4 import BeautifulSoup
from youtube_transcript_api import YouTubeTranscriptApi

# ==========================================
# KONFIGURASI (Diambil dari GitHub Secrets)
# ==========================================
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
THREADS_USER_ID = os.getenv("THREADS_USER_ID", "")
THREADS_ACCESS_TOKEN = os.getenv("THREADS_ACCESS_TOKEN", "")

YOUTUBE_CHANNEL_RSS = [
    ("CNBC Indonesia TV", "https://www.youtube.com/feeds/videos.xml?channel_id=UCGNHdKtQBaw9RI4sdbr-e0w"),
    ("Bloomberg Television", "https://www.youtube.com/feeds/videos.xml?channel_id=UCIALMKvObZNtJ6AmdCLP7Lg"),
    ("Kontan TV", "https://www.youtube.com/feeds/videos.xml?channel_id=UC7iaUcu2nr7w-C4C7L9uNmw"),
    ("Felicia Putri Tjiasaka", "https://www.youtube.com/feeds/videos.xml?channel_id=UCcRPwXqvHh12-c-d8241z7w"),
    ("Timothy Ronald", "https://www.youtube.com/feeds/videos.xml?channel_id=UC3T2t2u89B5qD3-N5F_2sBw")
]

FALLBACK_NEWS_RSS = [
    "https://www.cnbcindonesia.com/market/rss",
    "https://investasi.kontan.co.id/rss",
    "https://finance.detik.com/rss"
]


def ambil_materi_dari_youtube_rss():
    kandidat_video = []
    for nama_kanal, rss_url in YOUTUBE_CHANNEL_RSS:
        try:
            feed = feedparser.parse(rss_url)
            for entry in feed.entries[:2]:
                vid = entry.get("yt_videoid", "")
                judul = entry.get("title", "")
                deskripsi = entry.get("summary", "")
                if vid and judul:
                    kandidat_video.append({
                        "kanal": nama_kanal,
                        "vid": vid,
                        "judul": judul,
                        "deskripsi": deskripsi
                    })
        except Exception as e:
            print(f"[WARNING] Gagal baca RSS YouTube {nama_kanal}: {e}")

    # Inisialisasi client youtube-transcript-api v1.0+
    ytt_api = YouTubeTranscriptApi()
    for item in kandidat_video:
        try:
            fetched = ytt_api.fetch(item["vid"], languages=["id", "en"])
            teks_transkrip = " ".join([snippet.text for snippet in fetched])
            if len(teks_transkrip) > 600:
                print(f"[OK] Transkrip YouTube berhasil ditarik: {item['judul']} ({item['kanal']})")
                materi = f"JUDUL VIDEO ({item['kanal']}): {item['judul']}\n\nTRANSKRIP:\n{teks_transkrip[:11000]}"
                return item["judul"], materi
        except Exception as e:
            print(f"[INFO] Transkrip dilewati untuk {item['vid']}: {type(e).__name__}")
            continue

    if kandidat_video:
        pilihan = kandidat_video[0]
        return pilihan["judul"], f"TOPIK VIDEO VIRAL ({pilihan['kanal']}): {pilihan['judul']}\nRINGKASAN VIDEO: {pilihan['deskripsi']}"

    return None, None


def ambil_konteks_berita_pasar():
    kumpulan = []
    for url in FALLBACK_NEWS_RSS:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:5]:
                judul = BeautifulSoup(entry.get("title", ""), "html.parser").get_text().strip()
                ringkasan = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text().strip()
                kumpulan.append(f"- {judul}: {ringkasan}")
        except Exception:
            continue
    return "\n".join(kumpulan[:10])


def pilih_model_groq_aktif():
    """Mengecek daftar model yang tersedia di akun Groq Anda agar tidak terkena error model_not_found."""
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    prioritas = [
        "llama-3.3-70b-versatile",
        "openai/gpt-oss-120b",
        "qwen/qwen3-32b",
        "llama-3.1-8b-instant"
    ]
    try:
        resp = requests.get("https://api.groq.com/openai/v1/models", headers=headers, timeout=15).json()
        tersedia = [m["id"] for m in resp.get("data", [])]
        for kandidat in prioritas:
            if kandidat in tersedia:
                return kandidat
        # Ambil model teks pertama selain whisper/guard jika prioritas tidak ada
        for m_id in tersedia:
            if "whisper" not in m_id and "guard" not in m_id and "tts" not in m_id:
                return m_id
    except Exception as e:
        print(f"[WARNING] Gagal cek daftar model Groq: {e}")
    return "llama-3.1-8b-instant"


def susun_thread_dengan_llm(topik, materi_utama):
    model_aktif = pilih_model_groq_aktif()
    print(f"[INFO] Menggunakan model Groq: {model_aktif}")

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    prompt = f"""
    Kamu adalah penulis konten edukasi finansial & market untuk akun Threads @rimbapips.
    Ubah materi riset pasar berikut menjadi sebuah utas (thread) yang menarik dan mudah dipahami investor/trader ritel Indonesia.

    ATURAN KETAT:
    1. Buat tepat 5 bagian utas dalam format JSON array of strings: ["post 1", "post 2", "post 3", "post 4", "post 5"].
    2. Setiap post WAJIB di bawah 450 karakter (batas keras Threads adalah 500 karakter).
    3. Gaya bahasa: santai, cerdas, tajam, membumi dalam Bahasa Indonesia. Hindari istilah kuantitatif yang terlalu rumit.
    4. Post 1: Hook kuat yang memancing rasa penasaran tentang kondisi pasar/ekonomi saat ini (akhiri dengan emoji 🧵).
    5. Post 2-4: Poin inti / insight paling daging (gunakan penomoran singkat seperti 1/, 2/, 3/).
    6. Post 5: Kesimpulan manajemen risiko / mindset praktis + 1 pertanyaan ringan untuk memancing komentar.
    7. Tulis seolah-olah ini adalah catatan riset pasar harian dari @rimbapips.
    8. Kembalikan HANYA valid JSON array tanpa teks tambahan apa pun di luar JSON.

    MATERI RISET ({topik}):
    {materi_utama}
    """

    payload = {
        "model": model_aktif,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.6
    }

    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    data = resp.json()

    if "choices" not in data:
        print(f"[ERROR Groq API]: {data}")
        return None

    hasil_teks = data["choices"][0]["message"]["content"].strip()
    # Bersihkan blok thinking <think>...</think> atau markdown ```json jika model reasoning terpilih
    hasil_teks = re.sub(r"<think>.*?</think>", "", hasil_teks, flags=re.DOTALL).strip()
    hasil_teks = re.sub(r"^```json\s*|\s*```$", "", hasil_teks, flags=re.MULTILINE).strip()
    return json.loads(hasil_teks)


def posting_utas_ke_threads(daftar_post):
    base_url = f"[https://graph.threads.net/v1.0/](https://graph.threads.net/v1.0/){THREADS_USER_ID}"
    parent_id = None

    for idx, teks in enumerate(daftar_post, 1):
        teks_aman = teks[:495]
        create_params = {
            "media_type": "TEXT",
            "text": teks_aman,
            "access_token": THREADS_ACCESS_TOKEN
        }
        if parent_id:
            create_params["reply_to_id"] = parent_id

        res_create = requests.post(f"{base_url}/threads", data=create_params, timeout=20).json()
        container_id = res_create.get("id")

        if not container_id:
            print(f"[ERROR Threads Create Post {idx}]: {res_create}")
            break

        time.sleep(5)

        publish_params = {
            "creation_id": container_id,
            "access_token": THREADS_ACCESS_TOKEN
        }
        res_publish = requests.post(f"{base_url}/threads_publish", data=publish_params, timeout=20).json()
        published_id = res_publish.get("id")

        if published_id:
            print(f"[SUCCESS] Post {idx}/{len(daftar_post)} terbit di Threads! ID: {published_id}")
            parent_id = published_id
        else:
            print(f"[ERROR Threads Publish Post {idx}]: {res_publish}")
            break


def jalankan_mesin_threads():
    print("Memulai pengumpulan materi dari RSS YouTube Finansial...")
    topik, materi_yt = ambil_materi_dari_youtube_rss()
    berita_pasar = ambil_konteks_berita_pasar()

    if not topik:
        topik = "Update Pasar Saham, Emas & Makroekonomi Hari Ini"
        materi_gabungan = berita_pasar
    else:
        materi_gabungan = f"{materi_yt}\n\nKONTEKS BERITA PASAR TERKINI:\n{berita_pasar}"

    print(f"Menyusun utas Threads bertema: {topik}")
    daftar_thread = susun_thread_dengan_llm(topik, materi_gabungan)

    if daftar_thread:
        posting_utas_ke_threads(daftar_thread)
    else:
        print("[ERROR] Gagal menyusun teks thread dari LLM.")


if __name__ == "__main__":
    jalankan_mesin_threads()
