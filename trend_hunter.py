import os
import re
import time
import urllib.parse
from collections import Counter
from datetime import datetime
import requests
import feedparser
from bs4 import BeautifulSoup
import schedule

# ==========================================
# KONFIGURASI (Ganti dengan data Anda)
# ==========================================
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "ISI_TOKEN_BOT_TELEGRAM_ANDA")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "ISI_CHAT_ID_ANDA")
INTERVAL_JAM = 3  # Aplikasi berjalan otomatis setiap 3 jam

# Daftar RSS Portal Berita Utama Indonesia
RSS_FEEDS_INDONESIA = {
    "Detik": "https://news.detik.com/berita/rss",
    "CNN Indonesia": "https://www.cnnindonesia.com/nasional/rss",
    "Kompas": "https://indeks.kompas.com/rss",
    "Tempo": "https://rss.tempo.co/nasional",
    "Antara": "https://www.antaranews.com/rss/terkini.xml",
    "CNBC Indonesia": "https://www.cnbcindonesia.com/news/rss",
    "Suara": "https://www.suara.com/rss/news"
}

# Stopwords Bahasa Indonesia (kata umum yang diabaikan saat ekstraksi keyword)
STOPWORDS_ID = {
    "yang", "di", "dan", "itu", "dengan", "untuk", "tidak", "ini", "dari",
    "dalam", "akan", "pada", "juga", "saya", "ke", "karena", "tersebut",
    "bisa", "ada", "mereka", "lebih", "kata", "tahun", "sudah", "atau",
    "saat", "oleh", "menjadi", "orang", "hari", "secara", "bagi", "sampai",
    "seperti", "bahwa", "dapat", "para", "harus", "namun", "telah", "masih",
    "lalu", "sebagai", "hal", "ketika", "tapi", "jika", "kami", "kita",
    "dia", "ia", "tak", "lagi", "hanya", "saja", "banyak", "baru", "buat",
    "cara", "apa", "siapa", "kenapa", "mengapa", "bagaimana", "kapan",
    "viral", "video", "terbaru", "hari", "ini", "indonesia", "jakarta", "soal",
    "usai", "bikin", "ungkap", "cek", "fakta", "kasus", "warga", "polisi"
}


def ambil_google_trends_id():
    """
    Mengambil tren pencarian aktif di Indonesia (geo=ID) melalui RSS resmi Google Trends.
    Lebih stabil dibandingkan library scraping yang sering terkena limit 429.
    """
    url = "https://trends.google.com/trending/rss?geo=ID"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    trends = []
    try:
        resp = requests.get(url, headers=headers, timeout=15)
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:12]:
            title = entry.get("title", "").strip()
            traffic = entry.get("ht_approx_traffic", "N/A")
            if title:
                trends.append({"keyword": title, "traffic": traffic})
    except Exception as e:
        print(f"[ERROR] Gagal mengambil Google Trends ID: {e}")
    return trends


def ambil_berita_rss():
    """
    Mengumpulkan judul dan ringkasan berita terbaru dari kanal berita Indonesia.
    """
    semua_judul = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for sumber, url in RSS_FEEDS_INDONESIA.items():
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:15]:
                judul = BeautifulSoup(entry.get("title", ""), "html.parser").get_text()
                semua_judul.append((sumber, judul.strip()))
        except Exception as e:
            print(f"[WARNING] Gagal membaca RSS {sumber}: {e}")
    return semua_judul


def ekstrak_keyword_dan_tag(daftar_berita):
    """
    Mengekstrak kata kunci tunggal (1-gram), frasa kunci (2-gram),
    dan hashtag relevan dari kumpulan berita terkini.
    """
    unigram_counter = Counter()
    bigram_counter = Counter()

    for _, judul in daftar_berita:
        # Bersihkan tanda baca dan ubah ke huruf kecil
        teks_bersih = re.sub(r"[^a-zA-Z0-9\s]", " ", judul.lower())
        kata_list = [
            k for k in teks_bersih.split()
            if len(k) > 2 and k not in STOPWORDS_ID and not k.isdigit()
        ]

        # Hitung 1-gram
        unigram_counter.update(kata_list)

        # Hitung 2-gram (frasa 2 kata untuk konteks YouTube lebih spesifik)
        bigrams = [f"{kata_list[i]} {kata_list[i+1]}" for i in range(len(kata_list) - 1)]
        bigram_counter.update(bigrams)

    top_frasa = bigram_counter.most_common(10)
    top_kata = unigram_counter.most_common(12)

    # Buat daftar hashtag bersih tanpa spasi
    tags = []
    for frasa, _ in top_frasa[:6]:
        tag = "#" + "".join(word.capitalize() for word in frasa.split())
        tags.append(tag)
    for kata, _ in top_kata[:6]:
        tag = "#" + kata.capitalize()
        if tag not in tags:
            tags.append(tag)

    return top_frasa, top_kata, tags[:10]


def buat_link_riset_youtube(keyword):
    """
    Membuat URL pencarian YouTube yang diurutkan berdasarkan relevansi / upload terbaru
    agar mudah dicek potensi viralnya.
    """
    query = urllib.parse.quote(keyword)
    # sp=CAI%253D adalah filter YouTube untuk urutan 'Upload Date' (Terbaru)
    return f"https://www.youtube.com/results?search_query={query}"


def kirim_ke_telegram(pesan):
    """Mengirim pesan berformat HTML ke Telegram."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": pesan,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code == 200:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Laporan tren terkirim ke Telegram.")
        else:
            print(f"[ERROR Telegram] Status {resp.status_code}: {resp.text}")
    except Exception as e:
        print(f"[ERROR Koneksi Telegram]: {e}")


def jalankan_riset_tren():
    print(f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Memulai pemindaian tren Indonesia...")

    # 1. Ambil Google Trends Indonesia
    google_trends = ambil_google_trends_id()

    # 2. Ambil Berita Nasional
    berita = ambil_berita_rss()
    top_frasa, top_kata, tags = ekstrak_keyword_dan_tag(berita)

    # 3. Susun Pesan Laporan untuk Riset YouTube
    waktu_sekarang = datetime.now().strftime("%d %b %Y, %H:%M WIB")
    baris = [
        f"🔥 <b>RADAR TREN INDONESIA & RISET YOUTUBE</b>",
        f"🕒 <i>Update: {waktu_sekarang}</i>\n",
        "📈 <b>1. LONJAKAN PENCARIAN (GOOGLE TRENDS ID)</b>"
    ]

    if google_trends:
        for idx, item in enumerate(google_trends[:8], 1):
            kw = item["keyword"]
            tr = item["traffic"]
            yt_url = buat_link_riset_youtube(kw)
            baris.append(f"{idx}. <b>{kw}</b> ({tr}) → <a href='{yt_url}'>Cek YouTube</a>")
    else:
        baris.append("<i>Data Google Trends sedang tidak tersedia.</i>")

    baris.append("\n📰 <b>2. FRASA VIRAL LINTAS MEDIA BERITA</b>")
    for idx, (frasa, freq) in enumerate(top_frasa[:7], 1):
        yt_url = buat_link_riset_youtube(frasa)
        baris.append(f"{idx}. <b>{frasa.title()}</b> ({freq}x muncul) → <a href='{yt_url}'>Riset YT</a>")

    baris.append("\n🏷️ <b>3. REKOMENDASI TAG / HASHTAG VIDEO</b>")
    baris.append("<code>" + " ".join(tags) + "</code>")

    baris.append("\n💡 <i>Tip: Klik 'Cek YouTube', lalu filter 'Hari ini' & urutkan 'Jumlah penayangan' untuk melihat format video kompetitor yang meledak.</i>")

    pesan_final = "\n".join(baris)
    kirim_ke_telegram(pesan_final)


if __name__ == "__main__":
    # Jalankan langsung sekali saat script pertama kali dinyalakan
    jalankan_riset_tren()

    