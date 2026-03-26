#!/usr/bin/env python3
import json, random, hashlib, logging, os
import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ConversationHandler, CallbackQueryHandler, filters
)
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
BASE = "https://lapakasik.bpjsketenagakerjaan.go.id"
API = BASE + "/servicesjmo"
PRIME_STR = "v1vAjwqUxpDUgqh0efqvGM88cf0FwEPQLNHkHtbzz7M="
GEN_STR = "Ag=="
PRIME = int.from_bytes(bytes(ord(c) for c in PRIME_STR), "big")
GEN = int.from_bytes(bytes(ord(c) for c in GEN_STR), "big")
HDR = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36",
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": BASE,
    "Referer": BASE + "/",
}
NIK, KPJ, NAMA = range(3)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
def dh_gen():
    priv = random.randint(2, PRIME - 2)
    return priv, format(pow(GEN, priv, PRIME), "x")
def dh_secret(priv, spk):
    return format(pow(int(spk, 16), priv, PRIME), "x")
def evp_bytes_to_key(pw, kl=32, il=16):
    if isinstance(pw, str):
        pw = pw.encode("utf-8")
    dl = []
    while len(b"".join(dl)) < kl + il:
        dl.append(hashlib.md5((dl[-1] if dl else b"") + pw).digest())
    r = b"".join(dl)
    return r[:kl], r[kl:kl + il]
def aes_enc(pt, sh):
    k, iv = evp_bytes_to_key(sh)
    return AES.new(k, AES.MODE_CBC, iv).encrypt(pad(pt.encode(), 16)).hex()
def aes_dec(hx, sh):
    k, iv = evp_bytes_to_key(sh)
    return unpad(AES.new(k, AES.MODE_CBC, iv).decrypt(bytes.fromhex(hx)), 16).decode()
def cek_saldo_bpjs(nik, kpj, nama):
    s = requests.Session()
    s.get(BASE + "/", headers=HDR, timeout=15)
    priv, pub_hex = dh_gen()
    r1 = s.post(API + "/get-public-key/", headers=HDR, json={}, timeout=30)
    if r1.status_code != 200:
        return None, "Gagal mengambil public key server"
    spk = r1.text.strip().strip('"')
    if not spk:
        return None, "Server public key kosong"
    r2 = s.post(API + "/key-exchange/", headers=HDR, json={
        "clientPublicKey": pub_hex, "serverPublicKey": spk
    }, timeout=30)
    try:
        ke = r2.json()
        if str(ke.get("ret", "")) == "-1":
            return None, "Key exchange gagal: " + ke.get("msg", "")
    except Exception:
        pass
    shared = dh_secret(priv, spk)
    payload = json.dumps({
        "kpj": kpj.strip(), "nik": nik.strip().upper(),
        "nama": nama.strip().upper(), "ip": ""
    })
    r3 = s.post(API + "/tk/getTkByKPJ", headers=HDR, json={
        "data": aes_enc(payload, shared), "publicKey": pub_hex
    }, timeout=30)
    if r3.status_code != 200:
        return None, "Server error: " + str(r3.status_code)
    try:
        res = r3.json()
    except Exception:
        return None, "Gagal parse response"
    if isinstance(res, dict) and str(res.get("ret", "")) == "-1":
        return None, res.get("msg", "Request gagal")
    if isinstance(res, dict) and "data" in res and isinstance(res["data"], str):
        try:
            return json.loads(aes_dec(res["data"], shared)), None
        except Exception as e:
            return None, "Gagal decrypt: " + str(e)
    return res, None
def format_rp(val):
    try:
        return "Rp {:,.0f}".format(int(float(str(val)))).replace(",", ".")
    except Exception:
        return str(val)
def format_st(val):
    if val == "Y":
        return "Ya"
    elif val == "T":
        return "Tidak"
    return str(val)
def format_hasil(data, nik, kpj, nama):
    ta = data.get("tanggalAntrian", "-")
    if isinstance(ta, str):
        ta = " ".join(ta.split())
    sim = data.get("similarity", "-")
    ek = data.get("statusEligibleKlaim", "-")
    pk = data.get("pesanTidakLayakKlaim", "")
    msg = (
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "  *SALDO BPJS KETENAGAKERJAAN*\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "*Data Peserta*\n"
        "NIK : `" + nik + "`\n"
        "KPJ : `" + kpj + "`\n"
        "Nama : *" + nama.upper() + "*\n"
        "Tgl Lahir : " + data.get("tglLahir", "-") + "\n"
        "Segmen : " + data.get("kodeSegmen", "-") + "\n"
        "Kecocokan : " + str(sim) + "%\n\n"
        "*Informasi Saldo*\n"
        "Saldo JHT : *" + format_rp(data.get("saldo", 0)) + "*\n"
        "Total Saldo : *" + format_rp(data.get("totalSaldo", "0")) + "*\n\n"
        "*Status Kepesertaan*\n"
        "Eligible Klaim : " + format_st(ek) + "\n"
        "Eligible Pengkinian : " + format_st(data.get("statusEligiblePengkinian", "-")) + "\n"
        "Suspend Klaim : " + format_st(data.get("statusSuspendKlaim", "-")) + "\n"
        "Klaim Sebagian : " + str(data.get("klaimSebagian", "0")) + "\n"
        "Kartu JHT : " + str(data.get("jmlKartuJht", "-")) + "\n\n"
        "Jadwal Antrian : *" + ta + "*\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━"
    )
    if pk and ek == "T":
        msg += "\n\n_" + pk + "_"
    return msg
def menu_utama_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Cek Saldo JHT", callback_data="cek_saldo")],
        [InlineKeyboardButton("Cek KPJ Lain", callback_data="cek_kpj_lain")],
        [InlineKeyboardButton("Bantuan", callback_data="bantuan")],
    ])
def selesai_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Cek Lagi (Data Baru)", callback_data="cek_saldo")],
        [InlineKeyboardButton("Cek Ulang (Data Sama)", callback_data="cek_ulang")],
        [InlineKeyboardButton("Menu Utama", callback_data="menu_utama")],
    ])
async def start(update: Update, context):
    await update.message.reply_text(
        "*Selamat Datang di Bot Cek Saldo BPJS TKU*\n\n"
        "Silakan pilih menu di bawah:",
        parse_mode="Markdown",
        reply_markup=menu_utama_keyboard()
    )
async def menu_callback(update: Update, context):
    q = update.callback_query
    await q.answer()
    if q.data == "menu_utama":
        await q.message.reply_text(
            "*Menu Utama*\n\nSilakan pilih:",
            parse_mode="Markdown",
            reply_markup=menu_utama_keyboard()
        )
        return ConversationHandler.END
    elif q.data == "bantuan":
        await q.message.reply_text(
            "*Cara Penggunaan Bot*\n\n"
            "1. Tekan *Cek Saldo JHT*\n"
            "2. Masukkan NIK (16 digit)\n"
            "3. Masukkan Nomor KPJ\n"
            "4. Masukkan Nama sesuai KTP\n"
            "5. Tunggu hasil\n\n"
            "Ketik /cancel untuk membatalkan.",
            parse_mode="Markdown",
            reply_markup=menu_utama_keyboard()
        )
        return ConversationHandler.END
async def ceksaldo_start(update: Update, context):
    if update.callback_query:
        q = update.callback_query
        await q.answer()
        await q.message.reply_text(
            "Masukkan *NIK* (16 digit):", parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            "Masukkan *NIK* (16 digit):", parse_mode="Markdown"
        )
    return NIK
async def cek_ulang(update: Update, context):
    q = update.callback_query
    await q.answer()
    ud = context.user_data
    if not all(k in ud for k in ("nik", "kpj", "nama")):
        await q.message.reply_text(
            "Data sebelumnya tidak ditemukan.",
            reply_markup=menu_utama_keyboard()
        )
        return ConversationHandler.END
    nik = ud["nik"]
    kpj = ud["kpj"]
    nama = ud["nama"]
    msg = await q.message.reply_text(
        "Mengecek ulang data...\n"
        "NIK: `" + nik + "`\n"
        "KPJ: `" + kpj + "`\n"
        "Nama: *" + nama.upper() + "*",
        parse_mode="Markdown"
    )
    try:
        data, error = cek_saldo_bpjs(nik, kpj, nama)
        if error:
            await msg.edit_text("Gagal: " + error, reply_markup=selesai_keyboard())
        elif data:
            hasil = format_hasil(data, nik, kpj, nama)
            await msg.edit_text(hasil, parse_mode="Markdown")
            await q.message.reply_text(
                "Apa yang ingin dilakukan selanjutnya?",
                reply_markup=selesai_keyboard()
            )
        else:
            await msg.edit_text("Tidak ada data.", reply_markup=selesai_keyboard())
    except Exception as e:
        logger.error("Error: %s", e)
        await msg.edit_text("Kesalahan: " + str(e), reply_markup=selesai_keyboard())
    return ConversationHandler.END
async def get_nik(update: Update, context):
    nik = update.message.text.strip()
    if not nik.isdigit() or len(nik) != 16:
        await update.message.reply_text("NIK harus 16 digit angka. Coba lagi:")
        return NIK
    context.user_data["nik"] = nik
    await update.message.reply_text("Masukkan *Nomor KPJ*:", parse_mode="Markdown")
    return KPJ
async def get_kpj(update: Update, context):
    kpj = update.message.text.strip()
    if not kpj.isdigit():
        await update.message.reply_text("Nomor KPJ harus angka. Coba lagi:")
        return KPJ
    context.user_data["kpj"] = kpj
    await update.message.reply_text(
        "Masukkan *Nama Lengkap* (sesuai KTP):", parse_mode="Markdown"
    )
    return NAMA
async def get_nama(update: Update, context):
    nama = update.message.text.strip()
    if len(nama) < 2:
        await update.message.reply_text("Nama terlalu pendek. Coba lagi:")
        return NAMA
    context.user_data["nama"] = nama
    nik = context.user_data["nik"]
    kpj = context.user_data["kpj"]
    msg = await update.message.reply_text("Sedang mengambil data, mohon tunggu...")
    try:
        data, error = cek_saldo_bpjs(nik, kpj, nama)
        if error:
            await msg.edit_text("Gagal: " + error, reply_markup=selesai_keyboard())
        elif data:
            hasil = format_hasil(data, nik, kpj, nama)
            await msg.edit_text(hasil, parse_mode="Markdown")
            await update.message.reply_text(
                "Apa yang ingin dilakukan selanjutnya?",
                reply_markup=selesai_keyboard()
            )
        else:
            await msg.edit_text("Tidak ada data.", reply_markup=selesai_keyboard())
    except Exception as e:
        logger.error("Error: %s", e)
        await msg.edit_text("Kesalahan: " + str(e), reply_markup=selesai_keyboard())
    return ConversationHandler.END
async def cancel(update: Update, context):
    await update.message.reply_text(
        "Dibatalkan.", reply_markup=menu_utama_keyboard()
    )
    return ConversationHandler.END
def main():
    if not BOT_TOKEN:
        print("ERROR: BOT_TOKEN tidak ditemukan!")
        return
    print("Bot BPJS TKU berjalan...")
    app = Application.builder().token(BOT_TOKEN).build()
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("ceksaldo", ceksaldo_start),
            CallbackQueryHandler(ceksaldo_start, pattern="^cek_saldo$"),
            CallbackQueryHandler(ceksaldo_start, pattern="^cek_kpj_lain$"),
            CallbackQueryHandler(cek_ulang, pattern="^cek_ulang$"),
        ],
        states={
            NIK: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_nik)],
            KPJ: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_kpj)],
            NAMA: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_nama)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(menu_callback, pattern="^(menu_utama|bantuan)$"))
    app.run_polling()
if __name__ == "__main__":
    main()
