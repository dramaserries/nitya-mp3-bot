import asyncio
import glob
import os
import subprocess
import sys
import threading
import time
from flask import Flask
import imageio_ffmpeg
import requests
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
os.environ["PATH"] += os.pathsep + os.path.dirname(FFMPEG_EXE)

TOKEN = (
    os.environ.get("BOT_TOKEN")
    or os.environ.get("TELEGRAM_TOKEN")
    or "9050043551:AAFXYYKp7GOZin66XII1RybqQTEuutDi2CI"
).strip()

YTDLP_PROXY = (os.environ.get("YTDLP_PROXY") or "").strip()
COOKIES_PATH = (os.environ.get("COOKIES_FILE_PATH") or "").strip()
AUDIO_API_URL = (os.environ.get("AUDIO_API_URL") or "").strip()
POT_PROVIDER_URL = (os.environ.get("POT_PROVIDER_URL") or "").strip()
START_IMAGE = "NityaMP3.jpg"

app = Flask(__name__)
_flask_started = threading.Event()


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


def download_via_audio_api(url: str, output_path: str) -> bool:
    if not AUDIO_API_URL:
        return False

    resp = requests.post(
        AUDIO_API_URL,
        json={"url": url, "format": "mp3", "bitrate": "192k"},
        timeout=60,
    )
    if not resp.ok:
        return False

    content_type = (resp.headers.get("Content-Type") or "").lower()
    if "audio" in content_type or "mpeg" in content_type:
        with open(output_path, "wb") as f:
            f.write(resp.content)
        return os.path.exists(output_path) and os.path.getsize(output_path) > 0

    data = resp.json() if "application/json" in content_type else {}
    stream_url = data.get("url") or data.get("audio_url") or data.get("download_url")
    if not stream_url:
        return False

    cmd = [
        FFMPEG_EXE, "-y", "-i", stream_url, "-vn",
        "-acodec", "libmp3lame", "-b:a", "192k", "-threads", "0", output_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    return res.returncode == 0 and os.path.exists(output_path)


def download_youtube_mp3_ytdlp(url: str, output_path: str) -> str:
    import yt_dlp

    base_out = output_path[:-4] if output_path.lower().endswith(".mp3") else output_path

    base_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": base_out + ".%(ext)s",
        "ffmpeg_location": FFMPEG_EXE,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "fragment_retries": 3,
        "sleep_interval_requests": 1,
        "source_address": "0.0.0.0",  # IPv4-first preference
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
    if COOKIES_PATH and os.path.exists(COOKIES_PATH) and os.path.getsize(COOKIES_PATH) > 0:
        base_opts["cookiefile"] = COOKIES_PATH

    client_profiles = [
        {"youtube": {"player_client": ["web_safari", "mweb", "default"]}},
        {"youtube": {"player_client": ["tv_simply", "android_vr"]}},
        {"youtube": {"player_client": ["default"]}},
    ]

    last_err = None
    for ext_args in client_profiles:
        opts = dict(base_opts)
        opts["extractor_args"] = dict(ext_args)
        if POT_PROVIDER_URL:
            opts["extractor_args"]["youtubepot-bgutilhttp"] = {
                "base_url": [POT_PROVIDER_URL]
            }

        try:
            for old in glob.glob(base_out + ".*"):
                if old != output_path:
                    try:
                        os.remove(old)
                    except Exception:
                        pass

            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])

            if os.path.exists(output_path):
                return output_path

            matches = glob.glob(base_out + "*.mp3")
            if matches:
                os.replace(matches[0], output_path)
                return output_path
        except Exception as e:
            last_err = e

    if download_via_audio_api(url, output_path):
        return output_path

    if last_err is not None:
        raise last_err

    raise FileNotFoundError("MP3 file missing after yt-dlp conversion.")


def compress_mp3(input_path: str, output_path: str, bitrate: str = "64k") -> str:
    ffmpeg_cmd = [
        FFMPEG_EXE, "-y", "-i", input_path, "-vn",
        "-acodec", "libmp3lame", "-b:a", bitrate, "-threads", "0", output_path,
    ]
    res = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, timeout=300)
    if res.returncode != 0 or not os.path.exists(output_path):
        err = (res.stderr or "")[-200:]
        raise RuntimeError(f"FFmpeg compression failed: {err}")
    return output_path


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
                    f"❌ Even after compression, file is {file_size_mb:.1f}MB. Video is too long."
                )
                return

        await msg.edit_text("✅ <b>Download Complete!</b>\n📤 Uploading to Telegram...", parse_mode="HTML")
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
        err = str(e)
        if "not a bot" in err.lower() or "player response" in err.lower():
            user_err = (
                "YouTube is blocking Render's IP right now. "
                "Try YTDLP_PROXY, POT_PROVIDER_URL (bgutil), COOKIES_FILE_PATH, or AUDIO_API_URL."
            )
        else:
            user_err = err[-220:]
        await msg.edit_text(f"❌ <b>Process Failed:</b>\n<code>{user_err}</code>", parse_mode="HTML")
    finally:
        for path in (output_path, compressed_path):
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass


async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    print(f"[Error] {context.error}", flush=True)


def main():
    if not TOKEN or ":" not in TOKEN:
        print("ERROR: BOT_TOKEN set nahi hai!", flush=True)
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
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, link_received))
    application.add_error_handler(error_handler)
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    _flask_started.wait(timeout=5)
    main()
