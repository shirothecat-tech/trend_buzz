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

YOUTUBE_CHANNEL_RSS = [
    ("CNBC Indonesia TV", "https://www.youtube.com/feeds/videos.xml?channel_id=UCGNHdKtQBaw9RI4sdbr-e0w"),
    ("Bloomberg Television", "https://www.youtube.com/feeds/videos.xml?channel_id=UCIALMKvObZNtJ6AmdCLP7Lg"),
    ("Kontan TV", "https://www.youtube.com/feeds/videos.xml?channel_id=UC7iaUcu2nr7w-C4C7L9uNmw"),
    ("Felicia Putri Tjiasaka", "https://www.youtube.com/feeds/videos.xml?channel_id=UCcRPwXqvHh12-c-d8241z7w"),
    ("Timothy Ronald", "https://www.youtube.com/feeds/videos.xml?channel_id=UC3T2t2u89B5qD3-N5F_2sBw")
]

FALLBACK_NEWS_RSS = [
    ("CNBC Indonesia", "https://www.cnbcindonesia.com/market/rss"),
    ("Kontan Investasi", "https://investasi.kontan.co.id/rss"),
    ("Detik Finance", "https://finance.detik.com/rss")
]


def muat_riwayat_video():
    """Membaca daftar video_id yang sudah pernah diposting dari posted_videos.json."""
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[WARNING] Gagal membaca {HISTORY_FILE}: {e}")
    return []


def simpan_riwayat_video(info_video):
    """Menyimpan video yang baru saja terbit ke posted_videos.json agar tidak pernah diulang."""
    riwayat = muat_riwayat_video()
    riwayat.append({
        "vid": info_video["vid"],
        "kanal": info_video["kanal"],
        "judul": info_video["judul"],
        "posted_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    })
    # Simpan maksimal 500 riwayat terakhir agar file tetap ringan
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(riwayat[-500:], f, indent=2, ensure_ascii=False)
    print(f"[OK] Video ID {info_video['vid']} dicatat ke {HISTORY_FILE}.")


def ambil_materi_dari_youtube_rss():
    """
    Mengambil video terbaru dari RSS kanal YouTube finansial yang BELUM PERNAH diposting.
    """
    riwayat = muat_riwayat_video()
    sudah_diposting = {item["vid"] for item in riwayat}
    print(f"[INFO] Total video dalam arsip anti-duplikat: {len(sudah_diposting)} video.")

    # Acak urutan kanal setiap hari agar konten @rimbapips bervariasi antar kreator
    daftar_kanal = YOUTUBE_CHANNEL_RSS.copy()
    random.shuffle(daftar_kanal)

    kandidat_video = []
    for nama_kanal, rss_url in daftar_kanal:
        try:
            feed = feedparser.parse(rss_url)
            for entry in feed.entries[:3]:
                vid = entry.get("yt_videoid", "")
                judul = entry.get("title", "")
                deskripsi = entry.get("summary", "")
                link_video = entry.get("link", f"https://www.youtube.com/watch?v={vid}")

                # Lewati jika video sudah pernah diposting sebelumnya
                if not vid or vid in sudah_diposting:
                    continue

                if judul:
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
        print("[INFO] Semua video terbaru dari RSS sudah pernah diposting.")
        return None, None

    ytt_api = YouTubeTranscriptApi()
    for item in kandidat_video:
        try:
            fetched = ytt_api.fetch(item["vid"], languages=["id", "en"])
            teks_transkrip = " ".join([snippet.text for snippet in fetched])
            if len(teks_transkrip) > 600:
                print(f"[OK] Transkrip YouTube baru berhasil ditarik: {item['judul']} ({item['kanal']})")
                materi = f"JUDUL VIDEO ({item['kanal']}): {item['judul']}\n\nTRANSKRIP:\n{teks_transkrip[:11000]}"
                return item, materi
        except Exception as e:
            print(f"[INFO] Transkrip dilewati untuk {item['vid']}: {type(e).__name__}")
            continue

    # Fallback jika transkrip diblokir IP GitHub: pilih kandidat baru pertama yang belum pernah tayang
    pilihan = kandidat_video[0]
    materi = f"TOPIK VIDEO ({pilihan['kanal']}): {pilihan['judul']}\nRINGKASAN VIDEO: {pilihan['deskripsi']}"
    return pilihan, materi


def ambil_konteks_berita_pasar():
    kumpulan = []
    sumber_terpakai = set()
    for nama_media, url in FALLBACK_NEWS_RSS:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:4]:
                judul = BeautifulSoup(entry.get("title", ""), "html.parser").get_text().strip()
                ringkasan = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text().strip()
                kumpulan.append(f"- [{nama_media}] {judul}: {ringkasan}")
                sumber_terpakai.add(nama_media)
        except Exception:
            continue
    return "\n".join(kumpulan[:10]), ", ".join(sorted(sumber_terpakai))


def pilih_model_groq_aktif():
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

    prompt = f"""
    Kamu adalah penulis kurasi riset pasar & edukasi finansial untuk akun Threads @rimbapips.
    Ubah materi riset berikut menjadi utas (thread) 5 bagian yang objektif, transparan, dan mudah dipahami investor/trader ritel Indonesia.

    ATURAN KETAT:
    1. Buat tepat 5 bagian utas dalam format JSON array of strings: ["post 1", "post 2", "post 3", "post 4", "post 5"].
    2. Setiap post WAJIB di bawah 440 karakter.
    3. Gaya bahasa: santai, cerdas, tajam, membumi dalam Bahasa Indonesia.
    4. Post 1: Hook kuat yang mengulas topik utama dari kanal {nama_kanal} ini dan dampaknya ke pasar (akhiri dengan emoji 🧵).
    5. Post 2-4: Poin inti / insight paling daging (gunakan penomoran 1/, 2/, 3/). Sebutkan secara wajar jika mengutip analisis dari {nama_kanal} atau laporan pasar.
    6. Post 5: Kesimpulan manajemen risiko / mindset praktis + 1 pertanyaan ringan untuk memancing diskusi di komentar.
    7. Kembalikan HANYA valid JSON array tanpa teks tambahan apa pun di luar JSON.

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
    hasil_teks = re.sub(r"<think>.*?</think>", "", hasil_teks, flags=re.DOTALL).strip()
    hasil_teks = re.sub(r"^```json\s*|\s*```$", "", hasil_teks, flags=re.MULTILINE).strip()
    return json.loads(hasil_teks)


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
    print("Memulai pengumpulan materi dari RSS YouTube Finansial...")
    info_video, materi_yt = ambil_materi_dari_youtube_rss()
    berita_pasar, daftar_media_berita = ambil_konteks_berita_pasar()

    if not info_video:
        topik = "Update Pasar Saham, Emas & Makroekonomi Hari Ini"
        nama_kanal = "Riset Pasar Harian"
        materi_gabungan = berita_pasar
        post_sumber = (
            f"📚 Sumber & Referensi:\n"
            f"Ringkasan sentimen pasar harian dari {daftar_media_berita}.\n\n"
            f"Disclaimer: Konten ini bersifat edukasi & kurasi informasi pasar, bukan ajakan membeli/menjual aset tertentu."
        )
    else:
        topik = info_video["judul"]
        nama_kanal = info_video["kanal"]
        materi_gabungan = f"{materi_yt}\n\nKONTEKS BERITA PASAR TERKINI:\n{berita_pasar}"
        post_sumber = (
            f"📚 Sumber & Referensi Utama:\n"
            f"🎥 YouTube: {info_video['kanal']} — \"{info_video['judul']}\"\n"
            f"🔗 {info_video['link']}\n"
            f"📰 Konteks pasar tambahan: {daftar_media_berita}\n\n"
            f"Catatan: Konten ini adalah kurasi & rangkuman edukatif, bukan saran finansial."
        )

    print(f"Menyusun utas Threads bertema: {topik} (Sumber: {nama_kanal})")
    daftar_thread = susun_thread_dengan_llm(topik, nama_kanal, materi_gabungan)

    if daftar_thread:
        daftar_thread.append(post_sumber)
        berhasil = posting_utas_ke_threads(daftar_thread)
        # Catat video ke arsip hanya jika seluruh utas sukses terbit
        if berhasil and info_video:
            simpan_riwayat_video(info_video)
    else:
        print("[ERROR] Gagal menyusun teks thread dari LLM.")


if __name__ == "__main__":
    jalankan_mesin_threads()
