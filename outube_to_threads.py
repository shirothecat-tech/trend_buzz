import os
import json
import time
import random
import re
from datetime import datetime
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
HISTORY_FILE = "posted_videos.json"

# Kanal lokal & finansial relevan (Bloomberg dikontrol ketat lewat filter kata kunci)
YOUTUBE_CHANNEL_RSS = [
    ("CNBC Indonesia TV", "https://www.youtube.com/feeds/videos.xml?channel_id=UCGNHdKtQBaw9RI4sdbr-e0w"),
    ("Kontan TV", "https://www.youtube.com/feeds/videos.xml?channel_id=UC7iaUcu2nr7w-C4C7L9uNmw"),
    ("Felicia Putri Tjiasaka", "https://www.youtube.com/feeds/videos.xml?channel_id=UCcRPwXqvHh12-c-d8241z7w"),
    ("Timothy Ronald", "https://www.youtube.com/feeds/videos.xml?channel_id=UC3T2t2u89B5qD3-N5F_2sBw"),
    ("Bloomberg Television", "https://www.youtube.com/feeds/videos.xml?channel_id=UCIALMKvObZNtJ6AmdCLP7Lg"),
]

# Filter wajib agar video asing/politik AS tidak lolos ke @rimbapips
KATA_KUNCI_RELEVAN = [
    "emas", "gold", "xau", "bitcoin", "btc", "crypto", "kripto", "eth", "sol",
    "ihsg", "saham", "idx", "bursa", "dividen", "bbca", "bmri", "bbri",
    "rupiah", "idr", "dolar", "usd", "forex", "trading", "trader", "cuan",
    "fed", "suku bunga", "bi rate", "inflasi", "resesi", "crash", "rally",
    "bull", "bear", "yield", "obligasi", "investasi", "psikologi"
]

FALLBACK_NEWS_RSS = [
    ("CNBC Indonesia", "https://www.cnbcindonesia.com/market/rss"),
    ("Kontan Investasi", "https://investasi.kontan.co.id/rss"),
    ("Detik Finance", "https://finance.detik.com/rss")
]


def muat_riwayat_video():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[WARNING] Gagal membaca {HISTORY_FILE}: {e}")
    return []


def simpan_riwayat_video(info_video):
    riwayat = muat_riwayat_video()
    riwayat.append({
        "vid": info_video["vid"],
        "kanal": info_video["kanal"],
        "judul": info_video["judul"],
        "posted_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    })
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(riwayat[-500:], f, indent=2, ensure_ascii=False)
    print(f"[OK] Video ID {info_video['vid']} dicatat ke {HISTORY_FILE}.")


def relevan_dengan_audiens_ri(judul, deskripsi):
    teks = f"{judul} {deskripsi}".lower()
    return any(kata in teks for kata in KATA_KUNCI_RELEVAN)


def bersihkan_markdown(teks):
    """Menghapus simbol **, *, atau __ dari LLM agar tidak tampil mentah di Threads."""
    teks = re.sub(r"\*\*(.*?)\*\*", r"\1", teks)
    teks = re.sub(r"\*(.*?)\*", r"\1", teks)
    teks = re.sub(r"__(.*?)__", r"\1", teks)
    teks = teks.replace("```", "").replace("`", "")
    return teks.strip()


def ambil_materi_dari_youtube_rss():
    riwayat = muat_riwayat_video()
    sudah_diposting = {item["vid"] for item in riwayat}
    print(f"[INFO] Total arsip anti-duplikat: {len(sudah_diposting)} video.")

    daftar_kanal = YOUTUBE_CHANNEL_RSS.copy()
    random.shuffle(daftar_kanal)

    kandidat_video = []
    for nama_kanal, rss_url in daftar_kanal:
        try:
            feed = feedparser.parse(rss_url)
            for entry in feed.entries[:5]:
                vid = entry.get("yt_videoid", "")
                judul = entry.get("title", "")
                deskripsi = entry.get("summary", "")
                link_video = entry.get("link", f"[https://www.youtube.com/watch?v=](https://www.youtube.com/watch?v=){vid}")

                if not vid or vid in sudah_diposting:
                    continue

                # Tolak video politik/korporasi AS yang tidak relevan dengan audiens trading RI
                if not relevan_dengan_audiens_ri(judul, deskripsi):
                    continue

                kandidat_video.append({
                    "kanal": nama_kanal,
                    "vid": vid,
                    "judul": judul,
                    "deskripsi": deskripsi,
                    "link": link_video
                })
        except Exception as e:
            print(f"[WARNING] Gagal baca RSS YouTube {nama_kanal}: {e}")

    if not kandidat_video:
        print("[INFO] Tidak ada video baru yang lolos filter topik. Beralih ke berita pasar lokal.")
        return None, None

    ytt_api = YouTubeTranscriptApi()
    for item in kandidat_video:
        try:
            fetched = ytt_api.fetch(item["vid"], languages=["id", "en"])
            teks_transkrip = " ".join([snippet.text for snippet in fetched])
            if len(teks_transkrip) > 600:
                print(f"[OK] Transkrip ditarik: {item['judul']} ({item['kanal']})")
                materi = f"JUDUL VIDEO ({item['kanal']}): {item['judul']}\n\nTRANSKRIP:\n{teks_transkrip[:10000]}"
                return item, materi
        except Exception as e:
            print(f"[INFO] Transkrip dilewati untuk {item['vid']}: {type(e).__name__}")
            continue

    pilihan = kandidat_video[0]
    materi = f"TOPIK VIDEO ({pilihan['kanal']}): {pilihan['judul']}\nRINGKASAN: {pilihan['deskripsi']}"
    return pilihan, materi


def ambil_konteks_berita_pasar():
    kumpulan = []
    sumber_terpakai = set()
    for nama_media, url in FALLBACK_NEWS_RSS:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:5]:
                judul = BeautifulSoup(entry.get("title", ""), "html.parser").get_text().strip()
                ringkasan = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text().strip()
                if relevan_dengan_audiens_ri(judul, ringkasan):
                    kumpulan.append(f"- [{nama_media}] {judul}: {ringkasan}")
                    sumber_terpakai.add(nama_media)
        except Exception:
            continue
    return "\n".join(kumpulan[:8]), ", ".join(sorted(sumber_terpakai))


def pilih_model_groq_aktif():
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    prioritas = [
        "llama-3.3-70b-versatile",
        "openai/gpt-oss-120b",
        "qwen/qwen3-32b",
        "llama-3.1-8b-instant"
    ]
    try:
        resp = requests.get("https://api.groq.com/openai/v1/models, headers=headers, timeout=15").json()
        tersedia = [m["id"] for m in resp.get("data", [])]
        for kandidat in prioritas:
            if kandidat in tersedia:
                return kandidat
        for m_id in tersedia:
            if "whisper" not in m_id and "guard" not in m_id and "tts" not in m_id:
                return m_id
    except Exception as e:
        print(f"[WARNING] Gagal cek daftar model Groq: {e}")
    return "llama-3.1-8b-instant"


def susun_thread_dengan_llm(topik, nama_kanal, materi_utama):
    model_aktif = pilih_model_groq_aktif()
    print(f"[INFO] Menggunakan model Groq: {model_aktif}")

    url = "https://api.groq.com/openai/v1/chat/completions"

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    tanggal_hari_ini = datetime.utcnow().strftime("%d %B %Y")
    prompt = f"""
    Kamu adalah penulis konten trading & finansial untuk akun Threads @rimbapips.
    Audiens utamamu: investor dan trader ritel Indonesia usia 25-34 tahun.

    Ubah materi riset berikut menjadi utas (thread) yang PADAT berisi tepat 3 bagian.

    ATURAN KETAT:
    1. Output WAJIB JSON array of strings berisi tepat 3 teks: ["post 1", "post 2", "post 3"].
    2. DILARANG memakai simbol markdown seperti **teks**, *teks*, atau __teks__. Tulis teks polos saja.
    3. DILARANG membuka kalimat dengan "Baru-baru ini", "Lewat Bloomberg TV", atau menyebut nama politisi AS yang tidak relevan bagi ritel Indonesia.
    4. Post 1 (Hook): Maksimal 2-3 kalimat pendek yang langsung menyentuh dompet/emosi trader (Emas, Kripto, IHSG, Rupiah, atau risiko). Buat orang berhenti scroll. Akhiri dengan 🧵
    5. Post 2 (Inti): Rangkum 2-3 poin paling penting menggunakan baris baru yang rapi (1., 2., 3.). Bahasa santai, tajam, dan mudah dicerna.
    6. Post 3 (Takeaway + Diskusi): 1 pelajaran manajemen risiko singkat + 1 pertanyaan pancingan sederhana agar pembaca mau membalas di komentar.
    7. Setiap post WAJIB di bawah 420 karakter.
    8. Kembalikan HANYA valid JSON array tanpa teks tambahan di luar JSON.
    9. Hari ini adalah tanggal {tanggal_hari_ini}. Jangan pernah menyebut tahun 2024 atau 2025 sebagai masa depan.

    MATERI RISET ({topik} - {nama_kanal}):
    {materi_utama}
    """

    payload = {
        "model": model_aktif,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7
    }

    resp = requests.post("https://api.groq.com/openai/v1/models", headers=headers, timeout=15)
    data = resp.json()

    if "choices" not in data:
        print(f"[ERROR Groq API]: {data}")
        return None

    hasil_teks = data["choices"][0]["message"]["content"].strip()
    hasil_teks = re.sub(r"<think>.*?</think>", "", hasil_teks, flags=re.DOTALL).strip()
    hasil_teks = re.sub(r"^```json\s*|\s*```$", "", hasil_teks, flags=re.MULTILINE).strip()
    daftar_post = json.loads(hasil_teks)
    return [bersihkan_markdown(p) for p in daftar_post]


def posting_utas_ke_threads(daftar_post):
    base_url = "https://graph.threads.net/v1.0/" + THREADS_USER_ID

    parent_id = None
    sukses_semua = True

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
            sukses_semua = False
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
            sukses_semua = False
            break

    return sukses_semua


def jalankan_mesin_threads():
    print("Memulai pengumpulan materi relevan dari RSS YouTube...")
    info_video, materi_yt = ambil_materi_dari_youtube_rss()
    berita_pasar, daftar_media_berita = ambil_konteks_berita_pasar()

    if not info_video:
        topik = "Pergerakan Pasar Saham, Emas & Kripto Hari Ini"
        nama_kanal = "Riset Pasar Harian"
        materi_gabungan = berita_pasar
        post_sumber = (
            f"Sumber: Ringkasan pasar dari {daftar_media_berita}.\n\n"
            f"Disclaimer: Konten edukasi, bukan ajakan beli/jual."
        )
    else:
        topik = info_video["judul"]
        nama_kanal = info_video["kanal"]
        materi_gabungan = f"{materi_yt}\n\nKONTEKS PASAR LOKAL:\n{berita_pasar}"
        post_sumber = (
            f"Sumber & Referensi:\n"
            f"YouTube: {info_video['kanal']} — \"{info_video['judul']}\"\n"
            f"{info_video['link']}\n"
            f"Konteks tambahan: {daftar_media_berita}\n\n"
            f"Disclaimer: Kurasi edukatif, bukan saran finansial."
        )

    print(f"Menyusun utas padat bertema: {topik} ({nama_kanal})")
    daftar_thread = susun_thread_dengan_llm(topik, nama_kanal, materi_gabungan)

    if daftar_thread:
        daftar_thread.append(post_sumber)
        berhasil = posting_utas_ke_threads(daftar_thread)
        if berhasil and info_video:
            simpan_riwayat_video(info_video)
    else:
        print("[ERROR] Gagal menyusun teks thread dari LLM.")


if __name__ == "__main__":
    jalankan_mesin_threads()
