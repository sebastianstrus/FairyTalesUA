#!/usr/bin/env python3
"""Generates uaNNN.mp3 for every story in stories_ua_edited.json with Gemini TTS.

API key is read from ~/.config/gemini_api_key. Existing output files are skipped,
so the script can be re-run to resume. Failed requests are retried with backoff.
"""
import base64, json, os, subprocess, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

MODEL = "gemini-2.5-flash-preview-tts"
VOICE = "Leda"
WORKERS = 4
MAX_ATTEMPTS = 8
SRC = "FairyTalesUA/Resources/stories_ua_edited.json"
OUT_DIR = "tts_output/gemini_leda"
PREFIX = "Прочитай українською мовою тепло, лагідно й виразно, як казку для маленьких дітей:\n\n"

key = open(os.path.expanduser("~/.config/gemini_api_key")).read().strip()
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"


def synthesize(text):
    body = {"contents": [{"parts": [{"text": PREFIX + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    r = json.load(urllib.request.urlopen(req, timeout=240))
    return base64.b64decode(r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])


def to_mp3(pcm, path):
    # Gemini returns raw 24 kHz mono 16-bit PCM; match the existing app audio (24 kHz mono 128k mp3).
    tmp = path + ".part"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-",
                    "-b:a", "128k", "-f", "mp3", tmp], input=pcm, check=True)
    os.replace(tmp, path)


def work(story):
    path = f"{OUT_DIR}/{story['id']}.mp3"
    if os.path.exists(path):
        return story["id"], True
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            to_mp3(synthesize(story["text"]), path)
            print(story["id"], "ok", flush=True)
            return story["id"], True
        except urllib.error.HTTPError as e:
            msg = e.read().decode().replace("\n", " ")
            print(story["id"], f"attempt {attempt} HTTP {e.code} {msg[:200]}", flush=True)
            if e.code == 429 and ("per_model_per_day" in msg or "per day" in msg):
                return story["id"], False  # daily quota: retrying will not help
        except Exception as e:
            print(story["id"], f"attempt {attempt} {e!r}"[:200], flush=True)
        time.sleep(min(60, 5 * attempt))
    return story["id"], False


if __name__ == "__main__":
    os.makedirs(OUT_DIR, exist_ok=True)
    stories = json.load(open(SRC, encoding="utf-8"))["stories"]
    with ThreadPoolExecutor(WORKERS) as ex:
        results = list(ex.map(work, stories))
    failed = [i for i, ok in results if not ok]
    print(f"done: {len(results) - len(failed)}/{len(results)} ok, failed: {failed}")
