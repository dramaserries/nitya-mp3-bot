import glob
import os
import subprocess
import threading
import time
from flask import Flask
import imageio_ffmpeg
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters
import yt_dlp

# FFmpeg executable path setup
FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
os.environ["PATH"] += os.pathsep + os.path.dirname(FFMPEG_EXE)

# Yahan @NityaMP3_bot ka BotFather token dalein
TOKEN = "9050043551:AAGbbLC8VOxdmh1Qg3JxJ1WrN4BeGFKxdh0"

MAX_SIZE_BYTES = 50 * 1024 * 1024
INITIAL_BITRATE = "192"
FALLBACK_BITRATE = "64"

app = Flask(__name__)


@app.route("/")
def home():
  return "Nitya MP3 Bot is alive!"


def run_flask():
  app.run(
      host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), use_reloader=False
  )


def is_youtube_url(text: str) -> bool:
  lowered = text.strip().lower()
  return any(
      domain in lowered
      for domain in (
          "youtube.com/watch",
          "youtu.be/",
          "youtube.com/shorts/",
          "m.youtube.com/watch",
      )
  )


def cleanup_temp_files(prefix: str):
  for file_path in glob.glob(f"{prefix}*"):
    try:
      if os.path.isfile(file_path):
        os.remove(file_path)
    except Exception:
      pass


def extract_mp3(url: str, out_prefix: str, bitrate_kbps: str) -> tuple[str, str]:
  """YouTube URL se audio download karke specified kbps MP3 file banata hai."""
  ydl_opts = {
      "format": "bestaudio/best",
      "outtmpl": f"{out_prefix}.%(ext)s",
      "quiet": True,
      "no_warnings": True,
      "noplaylist": True,
      "postprocessors": [{
          "key": "FFmpegExtractAudio",
          "preferredcodec": "mp3",
          "preferredquality": bitrate_kbps,
      }],
  }
  if os.path.exists("cookies.txt"):
    ydl_opts["cookiefile"] = "cookies.txt"

  with yt_dlp.YoutubeDL(ydl_opts) as ydl:
    info = ydl.extract_info(url, download=True)
    prepared_path = ydl.prepare_filename(info)
    mp3_path = prepared_path.rsplit(".", 1)[0] + ".mp3"

    if not os.path.exists(mp3_path):
      mp3_candidates = glob.glob(f"{out_prefix}*.mp3")
      if mp3_candidates:
        mp3_path = max(mp3_candidates, key=os.path.getsize)

    title = info.get("title") or "YouTube Audio"
    return mp3_path, title


def downgrade_to_64kbps(source_mp3: str, target_mp3: str) -> str:
  """MP3 file ko 64kbps bitrate mein re-encode karke chhota karta hai."""
  command = [
      FFMPEG_EXE,
      "-y",
      "-i",
      source_mp3,
      "-vn",
      "-acodec",
      "libmp3lame",
      "-b:a",
      f"{FALLBACK_BITRATE}k",
      target_mp3,
  ]
  subprocess.run(
      command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
  )
  return target_mp3


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
  await update.message.reply_text(
      "Nitya MP3 Downloader\n\n"
      "Koi bhi YouTube video ya Shorts link bhejein.\n"
      "• Standard quality: 192kbps MP3\n"
      "• Size limit: 50 MB ke andar\n"
      "• Agar file 50 MB se badi ho, to automatic 64kbps mein downgrade"
      " hogi."
  )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
  url = (update.message.text or "").strip()

  if not is_youtube_url(url):
    await update.message.reply_text(
        "Kripya valid YouTube video ya Shorts link bhejein."
    )
    return

  status_msg = await update.message.reply_text(
      f"MP3 taiyaar kiya ja raha hai ({INITIAL_BITRATE}kbps)..."
  )

  prefix = f"mp3_{update.effective_user.id}_{int(time.time())}"
  cleanup_temp_files(prefix)

  try:
    mp3_path, title = extract_mp3(url, prefix, INITIAL_BITRATE)
    if not mp3_path or not os.path.exists(mp3_path):
      raise FileNotFoundError("MP3 output file nahi ban payi.")

    file_size = os.path.getsize(mp3_path)
    quality_label = f"{INITIAL_BITRATE}kbps"

    if file_size > MAX_SIZE_BYTES:
      size_mb = file_size / (1024 * 1024)
      await status_msg.edit_text(
          f"File {size_mb:.1f} MB ki hai (50 MB limit se zyada). Automatic"
          f" {FALLBACK_BITRATE}kbps mein downgrade kiya ja raha hai..."
      )
      downgraded_path = f"{prefix}_64k.mp3"
      downgrade_to_64kbps(mp3_path, downgraded_path)

      if os.path.exists(mp3_path) and mp3_path != downgraded_path:
        os.remove(mp3_path)

      mp3_path = downgraded_path
      file_size = os.path.getsize(mp3_path)
      quality_label = f"{FALLBACK_BITRATE}kbps (Downgraded)"

    if file_size > MAX_SIZE_BYTES:
      final_mb = file_size / (1024 * 1024)
      await status_msg.edit_text(
          f"64kbps downgrade ke baad bhi file {final_mb:.1f} MB ki hai, jo 50"
          " MB limit se badi hai."
      )
      cleanup_temp_files(prefix)
      return

    final_mb = file_size / (1024 * 1024)
    await status_msg.edit_text(
        f"MP3 ready hai ({final_mb:.1f} MB • {quality_label}). Upload kiya ja"
        " raha hai..."
    )

    with open(mp3_path, "rb") as audio_file:
      await update.message.reply_audio(
          audio=audio_file,
          title=title[:64],
          caption=f"{quality_label} • {final_mb:.1f} MB",
          read_timeout=120,
          write_timeout=120,
          connect_timeout=60,
      )

    cleanup_temp_files(prefix)
    try:
      await status_msg.delete()
    except Exception:
      pass

  except Exception as exc:
    cleanup_temp_files(prefix)
    error_text = str(exc)[:200]
    try:
      await status_msg.edit_text(f"Process failed: {error_text}")
    except Exception:
      await update.message.reply_text(f"Process failed: {error_text}")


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
      MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
  )
  application.run_polling()


if __name__ == "__main__":
  threading.Thread(target=run_flask, daemon=True).start()
  main()
