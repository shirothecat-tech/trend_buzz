import os
import re
import urllib.parse
from collections import Counter
from datetime import datetime, timezone, timedelta
import requests
import feedparser
from bs4 import BeautifulSoup

# ==========================================
# KONFIGURASI
# ==========================================
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "ISI_TOKEN_BOT_TELEGRAM_ANDA")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "ISI_CHAT_ID_ANDA")

# Zona Waktu WIB (UTC+7) agar akurat di server GitHub Actions
WIB = timezone(timedelta(hours=7))

# 1. RSS Khusus Ekonomi, Pasar Modal, Keuangan & Bisnis Indonesia
RSS_FEEDS_EKONOMI = {
    "CNBC Indonesia": "https://www.cnbcindonesia.com/market/rss",
    "CNBC News": "https://www.cnbcindonesia.com/news/rss",
    "Kontan Investasi": "https://investasi.kontan.co.id/rss",
    "Kontan Keuangan": "https://keuangan.kontan.co.id/rss",
    "Detik Finance": "https://finance.detik.com/rss",
    "Antara Ekonomi": "https://www.antaranews.com/rss/ekonomi.xml",
    "Bisnis Market": "https://market.bisnis.com/rss"
}

# 2. Kamus Filter & Bobot Niche Ekonomi, Keuangan, Trading & Investasi
NICHE_KEYWORDS = {
    # Saham & Pasar Modal
    "ihsg", "saham", "dividen", "emiten", "ipo", "bei", "bursa", "lq45",
    "bbca", "bbri", "bmri", "bbni", "adro", "goto", "tlkm", "asii", "bren", "cuen",
    # Makroekonomi & Kebijakan
    "ekonomi", "inflasi", "resesi", "bi", "suku", "bunga", "apbn", "pajak",
    "cukai", "ekspor", "impor", "umkm", "investasi", "investor", "fiskal",
    "moneter", "pdb", "pertumbuhan", "subsidi", "bbm", "listrik", "tarif",
    # Forex, Emas, Komoditas & Global
    "rupiah", "dolar", "usd", "idr", "emas", "antam", "logam", "mulia",
    "xauusd", "fed", "powell", "fomc", "minyak", "batu", "bara", "nikel", "cpo",
    # Kripto & Fintech
    "bitcoin", "btc", "kripto", "crypto", "ethereum", "eth", "solana", "sol",
    "usdt", "binance", "indodax", "ojk", "pinjol", "paylater", "bank", "kredit"
}

# Stopwords Bahasa Indonesia + kata klise judul berita ekonomi
STOPWORDS_ID = {
    "yang", "di", "dan", "itu", "dengan", "untuk", "tidak", "ini", "dari",
    "dalam", "akan", "pada", "juga", "saya", "ke", "karena", "tersebut",
    "bisa", "ada", "mereka", "lebih", "kata", "tahun", "sudah", "atau",
    "saat", "oleh", "menjadi", "orang", "hari", "secara", "bagi", "sampai",
    "seperti", "bahwa", "dapat", "para", "harus", "namun", "telah", "masih",
    "lalu", "sebagai", "hal", "ketika", "tapi", "jika", "kami", "kita",
    "dia", "ia", "tak", "lagi", "hanya", "saja", "banyak", "baru", "buat",
    "cara", "apa", "siapa", "kenapa", "mengapa", "bagaimana", "kapan",
    "indonesia", "jakarta", "soal", "usai", "bikin", "ungkap", "cek",
    "terbaru", "hari", "ini", "begini", "simak", "daftar", "segini", "ternyata",
    "ini", "ri", "pt", "tbk", "persero", "rp", "juta", "miliar", "triliun",
    "persen", "2025", "2026", "2027", "naik", "turun", "anjlok", "melesat"
}


def ambil_google_trends_ekonomi():
    """
    Mengambil Google Trends Indonesia dan menyaring HANYA keyword yang relevan
    dengan ekonomi, bisnis, saham, kripto, atau keuangan.
    """
    url = "https://trends.google.com/trending/rss?geo=ID"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    trends_lolos = []
    trends_umum = []

    try:
        resp = requests.get(url, headers=headers, timeout=15)
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:25]:
            title = entry.get("title", "").strip()
            traffic = entry.get("ht_approx_traffic", "N/A")
            if not title:
                continue

            kata_title = set(re.sub(r"[^a-zA-Z0-9\s]", " ", title.lower()).split())
            # Cek apakah judul tren atau deskripsi beritanya mengandung kata kunci niche
            konteks_berita = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text().lower()
            kata_konteks = set(re.sub(r"[^a-zA-Z0-9\s]", " ", konteks_berita).split())

            if kata_title.intersection(NICHE_KEYWORDS) or kata_konteks.intersection(NICHE_KEYWORDS):
                trends_lolos.append({"keyword": title, "traffic": traffic})
            else:
                trends_umum.append({"keyword": title, "traffic": traffic})
    except Exception as e:
        print(f"[ERROR] Google Trends ID: {e}")

    return trends_lolos, trends_umum[:3]


def ambil_berita_ekonomi():
    """Mengumpulkan headline terbaru dari kanal ekonomi & pasar modal Indonesia."""
    semua_judul = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for sumber, url in RSS_FEEDS_EKONOMI.items():
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:15]:
                judul = BeautifulSoup(entry.get("title", ""), "html.parser").get_text()
                semua_judul.append((sumber, judul.strip()))
        except Exception as e:
            print(f"[WARNING] Gagal membaca RSS {sumber}: {e}")
    return semua_judul


def ekstrak_keyword_dan_tag_ekonomi(daftar_berita):
    """
    Mengekstrak frasa viral (2-gram) dan topik utama dengan sistem pembobotan:
    frasa yang mengandung kata kunci keuangan/trading mendapat skor 3x lipat.
    """
    skor_frasa = Counter()
    skor_kata = Counter()
    headline_terpilih = []

    for sumber, judul in daftar_berita:
        teks_bersih = re.sub(r"[^a-zA-Z0-9\s]", " ", judul.lower())
        kata_list = [
            k for k in teks_bersih.split()
            if len(k) > 2 and k not in STOPWORDS_ID and not k.isdigit()
        ]

        # Hitung relevansi headline ini terhadap niche keuangan/trading
        relevansi = sum(1 for k in kata_list if k in NICHE_KEYWORDS)
        if relevansi >= 2 and len(headline_terpilih) < 5:
            headline_terpilih.append((sumber, judul))

        for k in kata_list:
            bobot = 3 if k in NICHE_KEYWORDS else 1
            skor_kata[k] += bobot

        for i in range(len(kata_list) - 1):
            k1, k2 = kata_list[i], kata_list[i + 1]
            frasa = f"{k1} {k2}"
            bobot_frasa = 3 if (k1 in NICHE_KEYWORDS or k2 in NICHE_KEYWORDS) else 1
            skor_frasa[frasa] += bobot_frasa

    top_frasa = skor_frasa.most_common(10)
    top_kata = skor_kata.most_common(12)

    tags = ["#EkonomiIndonesia", "#Keuangan", "#Investasi"]
    for frasa, _ in top_frasa[:5]:
        tag = "#" + "".join(word.capitalize() for word in frasa.split())
        if tag not in tags:
            tags.append(tag)
    for kata, _ in top_kata[:5]:
        tag = "#" + kata.capitalize()
        if tag not in tags:
            tags.append(tag)

    return top_frasa, headline_terpilih, tags[:10]


def buat_link_riset_youtube(keyword):
    query = urllib.parse.quote(keyword)
    return f"https://www.youtube.com/results?search_query={query}"


def kirim_ke_telegram(pesan):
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
            print("Laporan tren ekonomi terkirim ke Telegram.")
        else:
            print(f"[ERROR Telegram] Status {resp.status_code}: {resp.text}")
    except Exception as e:
        print(f"[ERROR Koneksi Telegram]: {e}")


def jalankan_riset_tren():
    waktu_wib = datetime.now(WIB).strftime("%d %b %Y, %H:%M WIB")
    trends_ekonomi, _ = ambil_google_trends_ekonomi()
    berita_ekonomi = ambil_berita_ekonomi()
    top_frasa, headline_top, tags = ekstrak_keyword_dan_tag_ekonomi(berita_ekonomi)

    baris = [
        "📊 <b>RADAR TREN EKONOMI, SAHAM & KRIPTO ID</b>",
        f"🕒 <i>Update: {waktu_wib}</i>\n",
        "🔥 <b>1. GOOGLE TRENDS ID (KHUSUS FINANSIAL/BISNIS)</b>"
    ]

    if trends_ekonomi:
        for idx, item in enumerate(trends_ekonomi[:6], 1):
            kw = item["keyword"]
            tr = item["traffic"]
            yt_url = buat_link_riset_youtube(kw)
            baris.append(f"{idx}. <b>{kw}</b> ({tr}) → <a href='{yt_url}'>Cek YouTube</a>")
    else:
        baris.append("<i>Belum ada lonjakan pencarian finansial spesifik di Google Trends jam ini.</i>")

    baris.append("\n📈 <b>2. KATA KUNCI VIRAL MEDIA EKONOMI</b>")
    for idx, (frasa, skor) in enumerate(top_frasa[:7], 1):
        yt_url = buat_link_riset_youtube(frasa)
        baris.append(f"{idx}. <b>{frasa.title()}</b> (Skor: {skor}) → <a href='{yt_url}'>Riset YT</a>")

    if headline_top:
        baris.append("\n📰 <b>3. ANGLE BERITA POTENSIAL UNTUK KONTEN</b>")
        for sumber, judul in headline_top[:4]:
            baris.append(f"• <i>[{sumber}]</i> {judul}")

    baris.append("\n🏷️ <b>4. REKOMENDASI TAG YOUTUBE</b>")
    baris.append("<code>" + " ".join(tags) + "</code>")

    pesan_final = "\n".join(baris)
    kirim_ke_telegram(pesan_final)


if __name__ == "__main__":
    jalankan_riset_tren()
