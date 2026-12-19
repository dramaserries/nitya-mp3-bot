import asyncio
import os
import subprocess
import threading
import time
import requests
from flask import Flask
import imageio_ffmpeg
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

# FFmpeg Setup
os.environ["PATH"] += (
    os.pathsep + os.path.dirname(imageio_ffmpeg.get_ffmpeg_exe())
)

# ==========================================
# YAHAN APNE TOKENS DALEIN
# ==========================================
# 1. @NityaMP3_bot ka Telegram Token
TOKEN = "9050043551:AAGbbLC8VOxdmh1Qg3JxJ1WrN4BeGFKxdh0"
# 2. Apify Console se liya hua API Token
APIFY_TOKEN = "apify_api_AI98rIMYAZwMXZcrLV6xqyOamZyyEt25Osw5"

START_IMAGE = "NityaMP3.jpg"

app = Flask(__name__)


@app.route("/")
def home():
    return "NityaMP3 Bot is alive!"


def run_flask():
    app.run(
        host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), use_reloader=False
    )


# ==========================================
# START COMMAND (PREMIUM ENGLISH TAGLINE)
# ==========================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    caption = (
        "🎧 <b>Welcome to Nitya MP3 Studio!</b> ✨\n\n"
        "Send any <b>YouTube Video</b> or <b>Shorts</b> link.\n"
        "I'll extract <b>High-Quality MP3 Audio</b> for you. ⚡\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "📌 <b>Standard Quality:</b> 192kbps MP3\n"
        "📌 <b>Size Limit:</b> Under 50 MB\n"
        "📌 <b>Auto-Downgrade:</b> Files above 50 MB are automatically compressed to 64kbps\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "🔗 <i>Just paste the link and hit send!</i>"
    )
    
    if os.path.exists(START_IMAGE):
        with open(START_IMAGE, "rb") as photo:
            await update.message.reply_photo(
                photo=photo,
                caption=caption,
                parse_mode='HTML',
                read_timeout=120,
                write_timeout=120,
                connect_timeout=60,
            )
    else:
        await update.message.reply_text(caption, parse_mode='HTML')


# ==========================================
# DOWNLOAD USING APIFY (ASYNC WORKFLOW + POLLING)
# ==========================================
def download_youtube_mp3_apify(url: str, output_path: str):
    """Apify YouTube MP3 actor use karke async workflow se download karta hai."""
    
    headers = {
        "Authorization": f"Bearer {APIFY_TOKEN}",
        "Content-Type": "application/json",
    }
    
    # Step 1: Actor start karein (async)
    start_url = (
        "https://api.apify.com/v2/acts/"
        "titan_network~titan-youtube-audio/runs"
    )
    payload = {"startUrls": [url]}
    
    start_response = requests.post(
        start_url,
        headers=headers,
        json=payload,
        timeout=60,
    )
    start_response.raise_for_status()
    
    run_data = start_response.json().get("data", {})
    run_id = run_data.get("id")
    dataset_id = run_data.get("defaultDatasetId")
    
    if not run_id:
        raise Exception("Apify se run ID nahi mila.")
    
    # Step 2: Status poll karein (max 5 minute)
    status_url = f"https://api.apify.com/v2/actor-runs/{run_id}"
    
    for _ in range(60):  # 60 * 5 sec = 300 sec
        time.sleep(5)
        
        status_response = requests.get(
            status_url,
            headers=headers,
            timeout=30,
        )
        status_data = status_response.json().get("data", {})
        status = status_data.get("status")
        
        if status == "SUCCEEDED":
            break
        elif status in ("FAILED", "ABORTED", "TIMED-OUT"):
            raise Exception(f"Apify actor failed with status: {status}")
    
    # Step 3: Dataset items fetch karein
    items_url = (
        f"https://api.apify.com/v2/actor-runs/{run_id}"
        "/dataset/items"
    )
    items_response = requests.get(
        items_url,
        headers=headers,
        timeout=60,
    )
    items_response.raise_for_status()
    
    data = items_response.json()
    
    if not data or not isinstance(data, list) or len(data) == 0:
        raise Exception("Apify se koi data nahi mila.")
    
    item = data[0]
    
    # SAHI FIELD: downloadedFileUrl (Apify actor ka output)
    mp3_url = (
        item.get("downloadedFileUrl")
        or item.get("downloadUrl")
        or item.get("download_url")
        or item.get("mp3_url")
        or item.get("audio_url")
        or item.get("url")
    )
    
    if not mp3_url:
        raise Exception(
            f"Apify se MP3 URL nahi mila. Data: {str(item)[:300]}"
        )
    
    # MP3 download karein
    audio_response = requests.get(mp3_url, stream=True, timeout=120)
    audio_response.raise_for_status()
    
    with open(output_path, "wb") as f:
        for chunk in audio_response.iter_content(chunk_size=8192):
            f.write(chunk)
    
    return output_path


# ==========================================
# LINK RECEIVED (WITH AUTO-COMPRESS)
# ==========================================
async def link_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = (update.message.text or "").strip()
    
    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("⚠️ Please send a valid YouTube link.")
        return
    
    msg = await update.message.reply_text(
        "⏳ <b>Downloading MP3...</b>\nPlease wait, this may take a moment.",
        parse_mode='HTML'
    )
    
    output_path = f"mp3_{update.message.from_user.id}_{int(time.time())}.mp3"
    
    try:
        # Apify se download karein
        await asyncio.to_thread(download_youtube_mp3_apify, url, output_path)
        
        if not os.path.exists(output_path):
            raise FileNotFoundError("Downloaded file missing.")
        
        file_size_mb = os.path.getsize(output_path) / (1024 * 1024)
        
        # Agar 50MB se badi hai, toh 64kbps par compress karein
        if file_size_mb > 50:
            await msg.edit_text(
                f"⚠️ File is {file_size_mb:.1f}MB. Compressing to 64kbps...",
                parse_mode='HTML'
            )
            
            compressed_path = (
                f"compressed_{update.message.from_user.id}_{int(time.time())}.mp3"
            )
            ffmpeg_cmd = [
                "ffmpeg", "-y", "-i", output_path,
                "-b:a", "64k",
                compressed_path
            ]
            
            result = subprocess.run(ffmpeg_cmd, capture_output=True, timeout=180)
            
            if result.returncode == 0 and os.path.exists(compressed_path):
                os.remove(output_path)
                output_path = compressed_path
                file_size_mb = os.path.getsize(output_path) / (1024 * 1024)
                
                if file_size_mb > 50:
                    await msg.edit_text(
                        f"❌ Even after compression, file is {file_size_mb:.1f}MB. "
                        "Video is too long, cannot send."
                    )
                    os.remove(output_path)
                    return
            else:
                await msg.edit_text("❌ Compression failed. FFmpeg error.")
                os.remove(output_path)
                return
        
        await msg.edit_text(
            "✅ <b>Download Complete!</b>\n📤 Uploading to Telegram...",
            parse_mode='HTML'
        )
        
        with open(output_path, "rb") as audio:
            await update.message.reply_audio(
                audio=audio,
                title="Nitya MP3",
                performer="Nitya Bot",
                caption="🎵 <b>Downloaded via @NityaMP3_bot</b>",
                parse_mode='HTML',
                read_timeout=120,
                write_timeout=120,
                connect_timeout=60,
            )
        
        os.remove(output_path)
        try:
            await msg.delete()
        except Exception:
            pass
            
    except Exception as e:
        if os.path.exists(output_path):
            os.remove(output_path)
        error_str = str(e)[:200]
        await msg.edit_text(
            f"❌ <b>Process Failed:</b>\n<code>{error_str}</code>",
            parse_mode='HTML'
        )


# ==========================================
# ERROR HANDLER
# ==========================================
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    print(f"[Error] {context.error}")


# ==========================================
# MAIN
# ==========================================
def main():
    application = (
        Application.builder()
        .token(TOKEN)
        .read_timeout(120)
        .write_timeout(120)
        .connect_timeout(60)
        .build()
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, link_received)
    )
    application.add_error_handler(error_handler)
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    threading.Thread(target=run_flask, daemon=True).start()
    main()
