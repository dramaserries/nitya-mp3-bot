import asyncio
import glob
import os
import subprocess
import sys
import threading
import time
from flask import Flask
import imageio_ffmpeg
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

# FFmpeg Setup
FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
os.environ["PATH"] += os.pathsep + os.path.dirname(FFMPEG_EXE)

# ==========================================
# TOKEN & OPTIONAL ENV CONFIG
# ==========================================
TOKEN = (
    os.environ.get("BOT_TOKEN")
    or os.environ.get("TELEGRAM_TOKEN")
    or "9050043551:AAGbbLC8VOxdmh1Qg3JxJ1WrN4BeGFKxdh0"
).strip()

YTDLP_PROXY = (os.environ.get("YTDLP_PROXY") or "").strip()
COOKIES_B64 = (os.environ.get("COOKIES_B64") or "").strip()

START_IMAGE = "NityaMP3.jpg"
COOKIES_FILE = "cookies.txt"

app = Flask(__name__)
_flask_started = threading.Event()


def prepare_cookies_file() -> str | None:
    if COOKIES_B64:
        import base64
        try:
            raw = base64.b64decode(COOKIES_B64)
            with open(COOKIES_FILE, "wb") as f:
                f.write(raw)
        except Exception:
            pass
    if os.path.exists(COOKIES_FILE) and os.path.getsize(COOKIES_FILE) > 0:
        return COOKIES_FILE
    return None


@app.route("/")
def home():
    return "NityaMP3 Bot is alive!"


def run_flask():
    _flask_started.set()
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 8080)),
        use_reloader=False,
        threaded=True,
    )


# ==========================================
# START COMMAND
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
                parse_mode="HTML",
                read_timeout=120,
                write_timeout=120,
                connect_timeout=60,
            )
    else:
        await update.message.reply_text(caption, parse_mode="HTML")


# ==========================================
# DOWNLOAD USING YT-DLP + FFMPEG
# ==========================================
def download_youtube_mp3_ytdlp(url: str, output_path: str) -> str:
    """yt-dlp se audio download karke 192kbps MP3 banata hai."""
    import yt_dlp

    base_out = output_path[:-4] if output_path.lower().endswith(".mp3") else output_path
    cookies_path = prepare_cookies_file()

    base_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": base_out + ".%(ext)s",
        "ffmpeg_location": FFMPEG_EXE,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 5,
        "fragment_retries": 5,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }
    if YTDLP_PROXY:
        base_opts["proxy"] = YTDLP_PROXY

    client_configs = [
        None,
        {"youtube": {"player_client": ["android", "web"]}},
        {"youtube": {"player_client": ["ios", "web_safari"]}},
        {"youtube": {"player_client": ["tv_embedded", "default"]}},
    ]

    attempts = []
    for ext_args in client_configs:
        opts = dict(base_opts)
        if ext_args:
            opts["extractor_args"] = ext_args
        attempts.append(opts)

        if cookies_path:
            opts_cookie = dict(opts)
            opts_cookie["cookiefile"] = cookies_path
            attempts.append(opts_cookie)

    last_err = None
    for opts in attempts:
        try:
            for old in glob.glob(base_out + ".*"):
                if old != output_path:
                    try:
                        os.remove(old)
                    except Exception:
                        pass
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            last_err = None
            break
        except Exception as e:
            last_err = e

    if last_err is not None:
        raise last_err

    if os.path.exists(output_path):
        return output_path

    matches = glob.glob(base_out + "*.mp3")
    if matches:
        os.replace(matches[0], output_path)
        return output_path

    raise FileNotFoundError("MP3 file missing after yt-dlp conversion.")


def compress_mp3(input_path: str, output_path: str, bitrate: str = "64k") -> str:
    ffmpeg_cmd = [
        FFMPEG_EXE,
        "-y",
        "-i",
        input_path,
        "-vn",
        "-acodec",
        "libmp3lame",
        "-b:a",
        bitrate,
        "-threads",
        "0",
        output_path,
    ]
    res = subprocess.run(
        ffmpeg_cmd,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if res.returncode != 0 or not os.path.exists(output_path):
        err = (res.stderr or "")[-200:]
        raise RuntimeError(f"FFmpeg compression failed: {err}")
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
        parse_mode="HTML",
    )

    output_path = f"mp3_{update.message.from_user.id}_{int(time.time())}.mp3"
    compressed_path = None

    try:
        await asyncio.to_thread(download_youtube_mp3_ytdlp, url, output_path)

        file_size_mb = os.path.getsize(output_path) / (1024 * 1024)

        if file_size_mb > 50:
            await msg.edit_text(
                f"⚠️ File is {file_size_mb:.1f}MB. Compressing to 64kbps...",
                parse_mode="HTML",
            )
            compressed_path = f"compressed_{update.message.from_user.id}_{int(time.time())}.mp3"
            await asyncio.to_thread(compress_mp3, output_path, compressed_path, "64k")
            os.remove(output_path)
            output_path = compressed_path
            file_size_mb = os.path.getsize(output_path) / (1024 * 1024)

            if file_size_mb > 50:
                await msg.edit_text(
                    f"❌ Even after compression, file is {file_size_mb:.1f}MB. "
                    "Video is too long, cannot send."
                )
                return

        await msg.edit_text(
            "✅ <b>Download Complete!</b>\n📤 Uploading to Telegram...",
            parse_mode="HTML",
        )

        with open(output_path, "rb") as audio:
            await update.message.reply_audio(
                audio=audio,
                title="Nitya MP3",
                performer="Nitya Bot",
                caption="🎵 <b>Downloaded via @NityaMP3_bot</b>",
                parse_mode="HTML",
                read_timeout=120,
                write_timeout=120,
                connect_timeout=60,
            )

        try:
            await msg.delete()
        except Exception:
            pass

    except Exception as e:
        error_str = str(e)
        if len(error_str) > 250:
            error_str = error_str[-250:]
        await msg.edit_text(
            f"❌ <b>Process Failed:</b>\n<code>{error_str}</code>",
            parse_mode="HTML",
        )
    finally:
        for path in (output_path, compressed_path):
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass


# ==========================================
# ERROR HANDLER
# ==========================================
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    print(f"[Error] {context.error}", flush=True)


# ==========================================
# MAIN
# ==========================================
def main():
    if not TOKEN or ":" not in TOKEN:
        print("ERROR: Valid Telegram bot token set nahi hai!", flush=True)
        sys.exit(1)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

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
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    _flask_started.wait(timeout=5)
    main()
