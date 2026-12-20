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
# YAHAN APNA TELEGRAM TOKEN DALEIN
# ==========================================
TOKEN = "9050043551:AAFXYYKp7GOZin66XII1RybqQTEuutDi2CI"

# ==========================================
# YAHAN PRIMEDOWNLOADER KA URL DALEIN
# ==========================================
PRIME_URL = "https://primedownloader-1gpi.onrender.com"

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
# DOWNLOAD USING PRIMEDOWNLOADER API
# ==========================================
def download_youtube_mp3(url: str, output_path: str):
    """PrimeDownloader API use karke YouTube se MP3 download karta hai."""
    
    # Step 1: Prepare job
    prepare_response = requests.post(
        f"{PRIME_URL}/api/prepare",
        json={"url": url, "format": "mp3"},
        timeout=60,
    )
    prepare_response.raise_for_status()
    job_data = prepare_response.json()
    
    job_id = job_data.get("jobId") or job_data.get("id")
    if not job_id:
        raise Exception(f"PrimeDownloader se job ID nahi mila. Response: {job_data}")
    
    print(f"[DEBUG] Job created: {job_id}")
    
    # Step 2: Poll job status (max 150 sec)
    for _ in range(30):
        time.sleep(5)
        status_response = requests.get(
            f"{PRIME_URL}/api/prepare?job={job_id}",
            timeout=30,
        )
        status_data = status_response.json()
        
        status = status_data.get("status", "")
        if status == "ready" or status_data.get("ready"):
            break
        elif status == "failed":
            raise Exception(f"PrimeDownloader job failed: {status_data}")
    
    # Step 3: Download file
    download_response = requests.get(
        f"{PRIME_URL}/api/download?job={job_id}",
        timeout=120,
    )
    download_response.raise_for_status()
    
    with open(output_path, "wb") as f:
        f.write(download_response.content)
    
    return output_path, "YouTube MP3"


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
        filename, title = await asyncio.to_thread(
            download_youtube_mp3, url, output_path
        )

        if not os.path.exists(filename):
            raise FileNotFoundError("Downloaded file missing.")

        file_size_mb = os.path.getsize(filename) / (1024 * 1024)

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
                "ffmpeg", "-y", "-i", filename,
                "-b:a", "64k",
                "-preset", "ultrafast",
                "-threads", "0",
                compressed_path
            ]

            result = subprocess.run(
                ffmpeg_cmd, capture_output=True, timeout=300
            )

            if result.returncode == 0 and os.path.exists(compressed_path):
                os.remove(filename)
                filename = compressed_path
                file_size_mb = os.path.getsize(filename) / (1024 * 1024)

                if file_size_mb > 50:
                    await msg.edit_text(
                        f"❌ Even after compression, file is {file_size_mb:.1f}MB. "
                        "Video is too long, cannot send."
                    )
                    os.remove(filename)
                    return
            else:
                await msg.edit_text(
                    "❌ Compression failed. FFmpeg error.\n"
                    f"<code>{result.stderr[:200]}</code>",
                    parse_mode='HTML'
                )
                os.remove(filename)
                return

        await msg.edit_text(
            "✅ <b>Download Complete!</b>\n📤 Uploading to Telegram...",
            parse_mode='HTML'
        )

        with open(filename, "rb") as audio:
            await update.message.reply_audio(
                audio=audio,
                title=title,
                performer="Nitya Bot",
                caption="🎵 <b>Downloaded via @NityaMP3_bot</b>",
                parse_mode='HTML',
                read_timeout=120,
                write_timeout=120,
                connect_timeout=60,
            )

        os.remove(filename)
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
