import os
import json
import time
import urllib.request
import urllib.parse
import re
import requests
from youtube_transcript_api import YouTubeTranscriptApi

# ==========================================
# KONFIGURASI (Simpan di GitHub Secrets)
# ==========================================
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "ISI_GROQ_API_KEY")
THREADS_USER_ID = os.getenv("THREADS_USER_ID", "ISI_THREADS_USER_ID")
THREADS_ACCESS_TOKEN = os.getenv("THREADS_ACCESS_TOKEN", "ISI_THREADS_ACCESS_TOKEN")

# Topik pencarian YouTube bergilir sesuai hari (agar konten @rimbapips variatif)
TOPIK_HARIAN = [
    "analisa harga emas xauusd hari ini",
    "outlook ihsg saham hari ini",
    "ekonomi indonesia rupiah suku bunga",
    "analisa bitcoin crypto hari ini",
    "psikologi trading manajemen risiko",
    "makroekonomi the fed inflasi",
    "strategi investasi pemula keuangan"
]


def cari_video_youtube_terbaru(query):
    """
    Mencari video YouTube terbaru (filter: Today/This Week) tanpa API Key berbayar
    dengan mengambil video ID yang memiliki subtitle/transkrip.
    """
    encoded_query = urllib.parse.quote(query)
    # sp=EgIIAw%253D%253D memfilter video yang diunggah minggu ini (This Week)
    url = f"https://www.youtube.com/results?search_query={encoded_query}&sp=EgIIAw%253D%253D"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req).read().decode("utf-8")

    # Ekstrak daftar videoId unik dari hasil pencarian
    video_ids = list(dict.fromkeys(re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)))
    return video_ids[:8]


def ambil_transkrip_bersih(video_ids):
    """
    Mencoba mengambil transkrip bahasa Indonesia atau Inggris dari kandidat video teratas.
    """
    for vid in video_ids:
        try:
            transcript_list = YouTubeTranscriptApi.get_transcript(vid, languages=["id", "en"])
            teks_penuh = " ".join([item["text"] for item in transcript_list])
            # Batasi sekitar 12.000 karakter pertama agar muat di context window LLM
            if len(teks_penuh) > 800:
                print(f"[OK] Transkrip ditemukan untuk Video ID: {vid}")
                return vid, teks_penuh[:12000]
        except Exception:
            continue
    return None, None


def susun_thread_dengan_llm(transkrip, topik):
    """
    Mengubah transkrip video YouTube menjadi 5 bagian utas Threads (@rimbapips)
    yang edukatif, ringkas, dan tidak terlalu teknikal.
    """
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    prompt = f"""
    Kamu adalah penulis konten edukasi finansial & market untuk akun Threads @rimbapips.
    Ubah transkrip video YouTube bertema "{topik}" berikut menjadi sebuah utas (thread) yang menarik.

    ATURAN KETAT:
    1. Buat tepat 5 bagian utas dalam format JSON array of strings: ["post 1", "post 2", "post 3", "post 4", "post 5"].
    2. Setiap post WAJIB di bawah 450 karakter (batas Threads adalah 500 karakter).
    3. Gaya bahasa: santai, cerdas, tajam, membumi untuk trader & investor ritel Indonesia. Hindari jargon kuantitatif yang terlalu rumit.
    4. Post 1: Hook kuat yang memancing rasa penasaran (beri tanda 🧵 di akhir).
    5. Post 2-4: Poin inti / insight paling daging dari video tersebut (gunakan bullet/angka singkat).
    6. Post 5: Kesimpulan praktis & pertanyaan pemantik diskusi di kolom komentar.
    7. Jangan sebutkan "menurut video ini" atau "pembicara mengatakan", tulis seolah-olah ini adalah catatan riset pasar harian dari @rimbapips.
    8. Kembalikan HANYA valid JSON array tanpa teks tambahan di luar JSON.

    TRANSKRIP:
    {transkrip}
    """

    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.6
    }

    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    hasil_teks = resp.json()["choices"][0]["message"]["content"].strip()

    # Bersihkan blok markdown ```json jika ada
    hasil_teks = re.sub(r"^```json\s*|\s*```$", "", hasil_teks, flags=re.MULTILINE).strip()
    return json.loads(hasil_teks)


def posting_utas_ke_threads(daftar_post):
    """
    Memposting array teks secara berantai (reply-to-parent) ke akun Threads @rimbapips.
    """
    base_url = f"[https://graph.threads.net/v1.0/](https://graph.threads.net/v1.0/){THREADS_USER_ID}"
    parent_id = None

    for idx, teks in enumerate(daftar_post, 1):
        # Pastikan tidak melebihi batas keras 500 karakter Threads
        teks_aman = teks[:495]

        # Langkah 1: Buat Media Container (TEXT)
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
            print(f"[ERROR] Gagal membuat container post {idx}: {res_create}")
            break

        # Jeda singkat wajib dari Meta sebelum publish container
        time.sleep(5)

        # Langkah 2: Publish Container
        publish_params = {
            "creation_id": container_id,
            "access_token": THREADS_ACCESS_TOKEN
        }
        res_publish = requests.post(f"{base_url}/threads_publish", data=publish_params, timeout=20).json()
        published_id = res_publish.get("id")

        if published_id:
            print(f"[SUCCESS] Post {idx}/{len(daftar_post)} terbit! ID: {published_id}")
            parent_id = published_id  # Post berikutnya akan membalas post ini
        else:
            print(f"[ERROR] Gagal publish post {idx}: {res_publish}")
            break


def jalankan_mesin_threads():
    # Pilih topik otomatis berdasarkan hari dalam seminggu (0=Senin .. 6=Minggu)
    hari_ini = time.localtime().tm_wday
    topik = TOPIK_HARIAN[hari_ini % len(TOPIK_HARIAN)]
    print(f"Mencari video YouTube viral bertema: {topik}")

    video_ids = cari_video_youtube_terbaru(topik)
    vid, transkrip = ambil_transkrip_bersih(video_ids)

    if not transkrip:
        print("Tidak ditemukan transkrip yang cocok hari ini.")
        return

    daftar_thread = susun_thread_dengan_llm(transkrip, topik)
    posting_utas_ke_threads(daftar_thread)


if __name__ == "__main__":
    jalankan_mesin_threads()
