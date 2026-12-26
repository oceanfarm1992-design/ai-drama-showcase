"""One-command "Bini's Real Ocean" episode factory: generate a behavior-based
script -> fetch real footage per behavior -> render the narrator over each
-> stitch segments + an end card, with background music.

Run: python bini_real_episode.py ["optional theme"] out.mp4 [character]
Mirrors seabini_render.build_episode()'s stitching pattern so both series
produce consistent output (same W/H/FPS, same audio-mixing approach).
"""
import datetime, json, pathlib, random, re, subprocess, sys, urllib.request, wave
import numpy as np
from moviepy.editor import ImageSequenceClip

import seabini_render as sr
import bini_real_footage as brf
import bini_real_render as brr
import bini_real_script as brs
from bini_real_script import CREATURES, generate_real_episode

SERIES_TITLE = "Bini's Real Ocean"
_MANIFEST_URL = "https://raw.githubusercontent.com/oceanfarm1992-design/ai-drama-showcase/master/manifest.json"
_RECENT_CREATURES = 20   # with 30 animals and 1 episode/day, no animal repeats within 20 days
_RECENT_TITLES = 30      # shown to the writer; uniqueness is checked against ALL titles
_MIN_SEGMENTS = 2
_CREATURE_ATTEMPTS = 3   # creatures tried before giving up when footage won't verify
_MUSIC_GAIN = 0.15
_END_CARD_SEC = 1.8


def _recent_history():
    """Best-effort (recent creatures, every clip ever used, recent titles, angles
    per creature, every title, every question) from the public manifest, so
    a new episode repeats nothing. Any failure just means no exclusion."""
    try:
        data = json.loads(urllib.request.urlopen(_MANIFEST_URL, context=sr._SSL, timeout=10).read())
    except Exception:
        return [], set(), [], {}, [], []
    eps = [e for e in data.get("episodes", []) if e.get("series_title") == SERIES_TITLE]
    # Clips are excluded across every series (the weekly Ocean Discovery uses
    # dozens), so a daily short never replays footage from last week's long one.
    everything = data.get("episodes", [])
    creatures = []
    for ep in eps[:_RECENT_CREATURES]:
        c = ep.get("creature") or next((c for c in CREATURES if c in ep.get("title", "").lower()), None)
        if c:
            creatures.append(c)
    # Every video must be new: no clip any series has ever used is reused.
    clips = {i for ep in everything for i in ep.get("footage_ids", [])}
    titles = [ep.get("title", "") for ep in eps[:_RECENT_TITLES]]
    # Every earlier title + search question per creature, so a returning
    # animal gets a fresh angle instead of a near-identical episode.
    angles = {}
    for ep in eps:
        c = ep.get("creature") or next((c for c in CREATURES if c in ep.get("title", "").lower()), None)
        if c:
            angles.setdefault(c, []).extend(x for x in (ep.get("title"), ep.get("search_hook")) if x)
    all_titles = [ep.get("title", "") for ep in eps]
    all_hooks = [ep.get("search_hook", "") for ep in eps]
    return creatures, clips, titles, angles, all_titles, all_hooks


def _pick_theme(theme, recent_creatures):
    """The LLM is unreliable at picking a genuinely random creature when
    just asked to "pick any" — it's primed by its own prompt describing
    Bini as a seahorse and gravitates there. Pick uniformly at random
    ourselves instead, excluding whatever recent episodes covered."""
    if theme:
        return theme
    pool = [c for c in CREATURES if c not in recent_creatures]
    return random.choice(pool or CREATURES)


def _music_bed(n_samples):
    """Background music (stereo int16) looped/trimmed to n_samples, or None.
    theme.mp3 is the committed copy; *.wav is gitignored, so CI only has the mp3."""
    for name in ("theme.mp3", "theme.wav"):
        src = sr.ASSET / "music" / name
        if src.exists():
            break
    else:
        return None
    mw = str(sr.WORK / "real_music.wav")
    subprocess.run([sr.FF, "-y", "-i", str(src), "-ac", "2", "-ar", str(sr.SR), mw], check=True, capture_output=True)
    w = wave.open(mw, "rb")
    a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2)
    w.close()
    return np.tile(a, (int(np.ceil(n_samples / len(a))), 1))[:n_samples]


def _samples(frames):
    return int(round(len(frames) / sr.FPS * sr.SR))


def _shoot(episode, character, hook, recent_clips, older_clips):
    """Fetch a verified clip per segment (segments without one are dropped),
    rewrite the narration to match what each clip really shows, then render.
    Returns (segments, segment_videos, used_clips, narrations); segments is
    empty if fewer than _MIN_SEGMENTS clips verified."""
    creature = episode["creature"]
    used_clips = set(recent_clips)
    found = []
    for i, seg in enumerate(episode["segments"]):
        query = seg.get("search_query", creature)
        print(f"  [{seg.get('behavior', '?')}] fetching '{query}' ...")
        got = brf.fetch_footage(query, f"seg{i}", sr.WORK, sr.FF, used_clips, subject=creature,
                                avoid=older_clips)
        if not got:
            print("    no verified footage, dropping this segment")
            continue
        found.append((i, seg, *got))
    if len(found) < _MIN_SEGMENTS:
        return [], [], used_clips, []

    # The script was written before the footage existed; make each line talk
    # about what its clip actually shows.
    narrations = brs.match_narration(episode, [(seg, shows) for _, seg, _, shows in found], character)

    # Open straight on real footage with the search question on screen:
    # on Shorts/TikTok the first second decides whether a viewer swipes away,
    # so the branded title card moved to the end.
    segments, segment_videos = [], []
    for (i, _seg, video_path, _shows), text in zip(found, narrations):
        hook_text = f"{hook[0].upper()}{hook[1:]}?" if hook and not segments else None
        frames, wav = brr.render_real_scene(text, video_path, f"seg{i}", character, hook_text=hook_text)
        segments.append((frames, wav))
        segment_videos.append(video_path)
        print(f"    rendered segment {i}: {len(frames)} frames")
    return segments, segment_videos, used_clips, narrations


def _objective(text):
    """The caption's fact line: the first narration minus its opening
    "How do ...? Let's find out!" question, which the caption already
    leads with."""
    m = re.search(r"let'?s find out[!.]*\s*", text, re.I)
    rest = text[m.end():].strip() if m else text
    return rest or text


def build_real_episode(theme, out_path, character="bini"):
    recent_creatures, recent_clips, recent_titles, angles, all_titles, all_hooks = _recent_history()
    older_clips = set()  # nothing old is "allowed but tried last" any more: used means never again
    name = character.title()
    tried = []
    for attempt in range(_CREATURE_ATTEMPTS):
        pick = _pick_theme(theme, recent_creatures + tried)
        episode = generate_real_episode(pick, character, avoid_titles=all_titles, avoid_hooks=all_hooks,
                                        prompt_avoid=angles.get(pick, []) + recent_titles)
        creature = episode["creature"]
        title = episode.get("title", f"{name}'s Real Ocean: {creature}")
        hook = episode.get("search_hook", "").strip()
        print(f"EPISODE: {title} ({creature}) — narrated by {character}")
        segments, segment_videos, used_clips, narrations = _shoot(episode, character, hook, recent_clips, older_clips)
        if len(segments) >= _MIN_SEGMENTS:
            break
        print(f"Only {len(segments)} segment(s) of {creature} had verified footage.")
        if theme:  # a manually chosen theme: don't silently swap the animal
            break
        tried += [pick, creature]
    if len(segments) < _MIN_SEGMENTS:
        raise SystemExit(f"Only {len(segments)} segment(s) had usable footage — not publishing a too-short episode.")

    all_frames, chunks = [], []
    for frames, wav in segments:
        all_frames.extend(frames)
        chunks.append(sr._wav_samples(wav, _samples(frames)))
    narration_audio = np.vstack(chunks).astype(np.float32)

    end_frames, _ = sr._card(f"{name}'s Real Ocean", "New episode every day!", dur=_END_CARD_SEC, character=character)
    end_len = _samples(end_frames)
    bed = _music_bed(len(narration_audio) + end_len)
    end_audio = np.zeros((end_len, 2), dtype=np.float32)
    if bed is not None:
        narration_audio += bed[:len(narration_audio)].astype(np.float32) * _MUSIC_GAIN
        end_audio += bed[len(narration_audio):].astype(np.float32) * _MUSIC_GAIN
    else:
        print("  (no background music found)")

    all_frames = all_frames + end_frames
    final = np.clip(np.vstack([narration_audio, end_audio]), -32768, 32767).astype(np.int16)
    wav_path = str(sr.WORK / "real_episode_audio.wav")
    ww = wave.open(wav_path, "wb")
    ww.setnchannels(2); ww.setsampwidth(2); ww.setframerate(sr.SR); ww.writeframes(final.tobytes())
    ww.close()

    silent = str(sr.WORK / "real_episode_silent.mp4")
    ImageSequenceClip(all_frames, fps=sr.FPS).write_videofile(
        silent, fps=sr.FPS, codec="libx264", audio=False, preset="medium", logger=None)
    subprocess.run([sr.FF, "-y", "-i", silent, "-i", wav_path,
                    "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart", out_path], check=True, capture_output=True)
    print(f"wrote {out_path} ({round(len(all_frames) / sr.FPS, 1)}s)")

    meta = {"title": title, "creature": creature, "series_title": SERIES_TITLE,
            "character": character, "narrator": name, "search_hook": hook,
            "footage_ids": sorted(used_clips - recent_clips),
            "learning_objective": _objective(narrations[0])}
    # Buffer allows one YouTube post per day. Saturday's Ocean Discovery and
    # Sunday's Photos of the Week need that slot, so the daily short skips
    # YouTube on weekends (UTC, the same clock the crons run on).
    if datetime.datetime.now(datetime.timezone.utc).weekday() >= 5:
        meta["platforms"] = ["tiktok", "facebook"]
    pathlib.Path("episode_meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    theme = sys.argv[1] if len(sys.argv) > 1 else ""
    out = sys.argv[2] if len(sys.argv) > 2 else "episode.mp4"
    character = sys.argv[3] if len(sys.argv) > 3 else "bini"
    build_real_episode(theme, out, character)
