"""Weekly "Ocean Photos of the Week": the last 7 daily photos turned into one
short video (under 90s, so it works as a Short, a Reel and a TikTok).

Each photo slowly zooms inside a blurred copy of itself (4:5 pictures in a
9:16 frame), and Bini reads its title and fact over it, with the same
lip-sync, subtitles, logo and music as the Real Ocean shorts.

Run: python bini_photo_week.py week.mp4   (writes episode_meta.json)
"""
import datetime, json, pathlib, subprocess, sys, urllib.request, wave
import numpy as np
from moviepy.editor import ImageSequenceClip

import seabini_render as sr
import bini_real_render as brr

SERIES_TITLE = "Bini's Ocean Photos of the Week"
PHOTO_SERIES = "Bini's Ocean Photo"
_MANIFEST_URL = "https://raw.githubusercontent.com/oceanfarm1992-design/ai-drama-showcase/master/manifest.json"
_MAX_PHOTOS, _MIN_PHOTOS = 7, 4
_MAX_SEC = 88.0          # Facebook Reels rejects anything over 90s
_END_SEC = 2.0
_CLIP_SEC = 20           # each photo's zoom clip; longer than any line Bini reads
_MUSIC_GAIN = 0.15
_UA = "seabini-pipeline/1.0"
_INTRO = "Hi friends! Here are this week's ocean pictures. Let's look!"


def _week_photos():
    """Newest-first daily photos from the last 7 days (at most 7)."""
    data = json.loads(urllib.request.urlopen(_MANIFEST_URL, context=sr._SSL, timeout=15).read())
    since = datetime.datetime.utcnow() - datetime.timedelta(days=7, hours=6)
    out = []
    for e in data.get("episodes", []):
        if e.get("series_title") != PHOTO_SERIES or not e.get("image_url"):
            continue
        when = datetime.datetime.fromisoformat(e.get("published_at", "1970-01-01T00:00:00").rstrip("Z"))
        if when >= since:
            out.append(e)
    return out[:_MAX_PHOTOS]


def _download(url, path):
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    pathlib.Path(path).write_bytes(urllib.request.urlopen(req, context=sr._SSL, timeout=60).read())


def _zoom_clip(photo, out):
    """A 720x1280 clip: the photo slowly zooming in, centred over a blurred,
    darkened copy of itself filling the rest of the frame."""
    frames = _CLIP_SEC * sr.FPS
    graph = ("[0]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,"
             "boxblur=24:4,eq=brightness=-0.10[bg];"
             f"[0]scale=2880:-2,zoompan=z='1+0.06*on/{frames}':d=1:"
             "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=720x876:fps=24[fg];"
             "[bg][fg]overlay=(W-w)/2:(H-h)/2-40")
    subprocess.run([sr.FF, "-y", "-loop", "1", "-framerate", "24", "-i", photo, "-filter_complex", graph,
                    "-t", str(_CLIP_SEC), "-r", "24", "-pix_fmt", "yuv420p", "-an", out],
                   check=True, capture_output=True)


def _samples(n_frames):
    return int(round(n_frames / sr.FPS * sr.SR))


def _music_bed(n_samples):
    src = sr.ASSET / "music" / "theme.mp3"
    if not src.exists():
        return None
    mw = str(sr.WORK / "week_music.wav")
    subprocess.run([sr.FF, "-y", "-i", str(src), "-ac", "2", "-ar", str(sr.SR), mw], check=True, capture_output=True)
    with wave.open(mw, "rb") as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2)
    return np.tile(a, (int(np.ceil(n_samples / len(a))), 1))[:n_samples]


def _write(parts, audio, out_path):
    """Join the per-photo clips losslessly and lay the soundtrack under them."""
    listing = sr.WORK / "week_parts.txt"
    listing.write_text("".join(f"file '{pathlib.Path(p).as_posix()}'\n" for p in parts), encoding="utf-8")
    video = str(sr.WORK / "week_video.mp4")
    subprocess.run([sr.FF, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", video],
                   check=True, capture_output=True)
    mix = np.vstack(audio).astype(np.float32)
    bed = _music_bed(len(mix))
    if bed is not None:
        mix += bed.astype(np.float32) * _MUSIC_GAIN
    wav_path = str(sr.WORK / "week_audio.wav")
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr.SR)
        w.writeframes(np.clip(mix, -32768, 32767).astype(np.int16).tobytes())
    subprocess.run([sr.FF, "-y", "-i", video, "-i", wav_path, "-c:v", "copy", "-c:a", "aac",
                    "-shortest", "-movflags", "+faststart", out_path], check=True, capture_output=True)


def build_week(out_path):
    photos = list(reversed(_week_photos()))  # oldest first: the week in order
    if len(photos) < _MIN_PHOTOS:
        # Not an error (e.g. the first week of photos): skip quietly; the
        # workflow only publishes when a video was written.
        print(f"Only {len(photos)} photo(s) this week — need {_MIN_PHOTOS} for a video; skipping.")
        return None
    print(f"WEEK: {', '.join(p['creature'] for p in photos)}")

    parts, audio, seconds, shown = [], [], 0.0, []
    end_frames = brr.render_card("Bini's Ocean Photos", "A new picture every day!", _END_SEC, "bini", brr.PORTRAIT)
    for i, p in enumerate(photos):
        img = str(sr.WORK / f"week{i}.jpg")
        _download(p.get("image_raw_url") or p["image_url"], img)
        clip = str(sr.WORK / f"week{i}_zoom.mp4")
        _zoom_clip(img, clip)
        line = f"{p['title']}! {p['learning_objective']} {p.get('question', '')}".strip()
        if i == 0:
            line = f"{_INTRO} {line}"
        frames, wav = brr.render_real_scene(line, clip, f"week{i}", "bini",
                                            hook_text="This week's ocean friends!" if i == 0 else None)
        if seconds + len(frames) / sr.FPS + _END_SEC > _MAX_SEC:
            print(f"  stopping before {p['creature']}: would pass {_MAX_SEC:.0f}s")
            break
        part = str(sr.WORK / f"week_part{i}.mp4")
        ImageSequenceClip(frames, fps=sr.FPS).write_videofile(part, fps=sr.FPS, codec="libx264", audio=False,
                                                              preset="medium", logger=None)
        parts.append(part)
        audio.append(sr._wav_samples(wav, _samples(len(frames))))
        seconds += len(frames) / sr.FPS
        shown.append(p)
        print(f"  {p['creature']}: {len(frames) / sr.FPS:.1f}s, total {seconds:.1f}s")
    if len(shown) < _MIN_PHOTOS:
        raise SystemExit(f"Only {len(shown)} photo(s) fit under {_MAX_SEC:.0f}s — not publishing.")

    end_part = str(sr.WORK / "week_end.mp4")
    ImageSequenceClip(end_frames, fps=sr.FPS).write_videofile(end_part, fps=sr.FPS, codec="libx264", audio=False,
                                                              preset="medium", logger=None)
    parts.append(end_part)
    audio.append(np.zeros((_samples(len(end_frames)), 2), dtype=np.int16))
    _write(parts, audio, out_path)
    print(f"wrote {out_path} ({seconds + _END_SEC:.1f}s, {len(shown)} photos)")

    names = [p["creature"] for p in shown]
    lead = ", ".join(n.title() for n in names[:2])
    meta = {"title": f"Ocean Photos of the Week: {lead} & More", "series_title": SERIES_TITLE,
            "character": "bini", "narrator": "Bini", "creature": "", "creatures": names,
            "search_hook": "sea animals for kids", "footage_ids": [],
            "learning_objective": shown[0]["learning_objective"]}
    pathlib.Path("episode_meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    build_week(sys.argv[1] if len(sys.argv) > 1 else "week.mp4")
