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
import yt_dlp

# FFmpeg Setup
os.environ["PATH"] += (
    os.pathsep + os.path.dirname(imageio_ffmpeg.get_ffmpeg_exe())
)

# ==========================================
# YAHAN APNA TELEGRAM TOKEN DALEIN
# ==========================================
TOKEN = "9050043551:AAFXYYKp7GOZin66XII1RybqQTEuutDi2CI"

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
# DOWNLOAD USING YT-DLP + WRITABLE COOKIES + POT + DENO
# ==========================================
def download_youtube_mp3(url: str, output_path: str):
    """yt-dlp use karke YouTube se MP3 nikaalta hai (cookies + POT + Deno ke saath)."""

    # Cookies ko writable location (/tmp/) mein copy karein
    source_cookie = "/etc/secrets/cookies.txt"
    if not os.path.exists(source_cookie):
        source_cookie = "cookies.txt"

    writable_cookie = "/tmp/active_youtube_cookies.txt"

    if os.path.exists(source_cookie):
        try:
            with open(source_cookie, 'rb') as src, open(writable_cookie, 'wb') as dst:
                dst.write(src.read())
            print(f"[DEBUG] Cookies copied to writable location: {writable_cookie}")
        except Exception as e:
            print(f"[DEBUG] Cookie copy failed: {e}")
            writable_cookie = source_cookie
    else:
        print("[DEBUG] No cookies file found!")
        writable_cookie = None

    # POT provider URL (same container mein chalega)
    pot_provider_url = "http://127.0.0.1:4416"

    ydl_opts = {
        'format': 'bestaudio/best',
        'postprocessors': [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '192',
        }],
        'outtmpl': output_path.replace('.mp3', '.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'nocheckcertificate': True,
        'force_ipv4': True,
        'socket_timeout': 120,
        'retries': 5,
        'user_agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/128.0.0.0 Safari/537.36'
        ),
        # Deno JS engine for YouTube challenge solving
        'js_runtimes': {'deno': {}},
    }

    # Cookies add karein (writable copy)
    if writable_cookie and os.path.exists(writable_cookie):
        ydl_opts['cookiefile'] = writable_cookie
        print(f"[DEBUG] Using cookies from: {writable_cookie}")

    # POT provider + YouTube client rotation
    ydl_opts['extractor_args'] = {
        'youtubepot-bgutilhttp': {
            'base_url': pot_provider_url
        },
        'youtube': {
            'player_client': ['android', 'web', 'ios']
        }
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        title = info.get('title', 'YouTube MP3')

        downloaded_file = ydl.prepare_filename(info)
        if downloaded_file.endswith('.webm') or downloaded_file.endswith('.m4a'):
            downloaded_file = downloaded_file.rsplit('.', 1)[0] + '.mp3'

        if not os.path.exists(downloaded_file):
            if os.path.exists(output_path):
                return output_path, title
            raise FileNotFoundError("Downloaded file missing.")

        if downloaded_file != output_path:
            os.rename(downloaded_file, output_path)

        return output_path, title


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
