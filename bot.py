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
TOKEN = "9050043551:AAGbbLC8VOxdmh1Qg3JxJ1WrN4BeGFKxdh0"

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
# DOWNLOAD USING AYTUBE (NO API, NO COOKIES NEEDED IF IT WORKS)
# ==========================================
def download_youtube_mp3_aytube(url: str, output_path: str):
    """aytube use karke YouTube se MP3 nikaalta hai."""
    from aytube import get_stream_url, download
    
    # Audio stream URL nikaalein (high quality)
    # Agar cookies.txt hai toh automatically use karega
    result = get_stream_url(
        url,
        audio_only=True,
        quality="high",
    )
    
    if not result or not result.url:
        raise Exception("aytube se audio stream URL nahi mila.")
    
    # Direct stream URL ko FFmpeg se MP3 mein convert karein
    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-i", result.url,
        "-vn",
        "-acodec", "libmp3lame",
        "-b:a", "192k",
        "-preset", "ultrafast",
        "-threads", "0",
        output_path
    ]
    
    ffmpeg_result = subprocess.run(
        ffmpeg_cmd,
        capture_output=True,
        timeout=180,
    )
    
    if ffmpeg_result.returncode != 0:
        raise Exception(
            f"FFmpeg failed: {ffmpeg_result.stderr[:200]}"
        )
    
    if not os.path.exists(output_path):
        raise FileNotFoundError("MP3 file missing after conversion.")
    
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
        # aytube se download karein
        await asyncio.to_thread(download_youtube_mp3_aytube, url, output_path)
        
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
                "-preset", "ultrafast",
                "-threads", "0",
                compressed_path
            ]
            
            result = subprocess.run(
                ffmpeg_cmd,
                capture_output=True,
                timeout=300,
            )
            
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
                await msg.edit_text(
                    "❌ Compression failed. FFmpeg error.\n"
                    f"<code>{result.stderr[:200]}</code>",
                    parse_mode='HTML'
                )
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
