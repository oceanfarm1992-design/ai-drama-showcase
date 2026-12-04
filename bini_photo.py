"""Daily "Bini's Ocean Photo": one AI-generated, photo-style picture of a sea
creature with a simple fun fact, posted to Facebook and TikTok.

  1. pick a subject not featured recently (curated list, kid-friendly)
  2. gpt-4o-mini writes the title, fact, question for kids and alt text
  3. Replicate FLUX 1.1 pro paints it (~$0.04 an image)
  4. gpt-4o-mini checks the picture: the right animal, no extra or melted
     body parts, no text/logos/watermarks, nothing scary. Up to 3 tries.

Brand names never go in the prompt: "National Geographic photo" made the
model paint fake NatGeo logos onto the image in testing. Our own SEABiNi
logo is stamped on afterwards, once the picture has passed the check.

Run: python bini_photo.py photo.jpg   (writes photo_meta.json)
"""
import base64, io, json, os, pathlib, random, ssl, sys, time, urllib.error, urllib.request

from PIL import Image

import seabini_script as ss  # _openai_key()

try:
    import certifi
    _SSL = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL = ssl.create_default_context()

SERIES_TITLE = "Bini's Ocean Photo"
_MANIFEST_URL = "https://raw.githubusercontent.com/oceanfarm1992-design/ai-drama-showcase/master/manifest.json"
_MODEL = "black-forest-labs/flux-1.1-pro"
# Replicate sits behind Cloudflare, which rejects Python's default
# User-Agent with "403 error code: 1010" (what broke Bini's song on 2026-11-13).
_UA = "seabini-pipeline/1.0"
_ATTEMPTS = 3
_RECENT = 30  # no subject repeats within a month
_LOGO = pathlib.Path(__file__).with_name("seabini_assets") / "brand" / "seabini_logo.png"
_LOGO_WIDTH = 0.30   # share of the picture's width
_LOGO_MARGIN = 0.03
_STYLE = ("Professional underwater wildlife photograph, sharp focus on the animal, vivid natural "
          "colors, natural light, shallow depth of field. Clean image with no text, no letters, "
          "no logo, no watermark, no border.")

# Subject -> what the picture should show. Gentle, well-known animals that
# image models draw reliably; no sharks with teeth showing, nothing hunting.
SUBJECTS = {
    "octopus": "a red day octopus swimming above a coral reef in clear blue water, all eight arms spread out",
    "sea anemone": "a large sea anemone with long flowing tentacles on a rock, a small orange starfish nearby",
    "lionfish": "a red lionfish with striped fan-like fins swimming in deep blue water, side view",
    "nudibranch": "a colorful nudibranch sea slug, purple-blue body with orange spots, two rhinophores on its head, on coral, macro",
    "jellyfish": "a glowing moon jellyfish drifting in dark blue water, light shining through its bell",
    "seahorse": "a yellow seahorse holding seagrass with its curled tail, side view",
    "sea turtle": "a green sea turtle gliding over a coral reef, sunbeams from the surface",
    "clownfish": "two orange-and-white clownfish peeking out of a green sea anemone",
    "manta ray": "a manta ray gliding through blue water seen from below, wings spread wide",
    "whale shark": "a gentle whale shark with white spots swimming near the surface, small fish beside it",
    "dolphin": "a pod of bottlenose dolphins swimming together in clear blue water",
    "humpback whale": "a humpback whale mother and calf swimming side by side in blue water",
    "mandarin fish": "a mandarinfish with swirling blue and orange patterns on coral, macro",
    "pufferfish": "a round spotted pufferfish with big eyes swimming near coral, front view",
    "parrotfish": "a colorful blue-green parrotfish swimming over a coral reef",
    "blue tang": "a bright blue tang fish with a yellow tail swimming over coral",
    "coral reef": "a vibrant coral reef full of colorful corals and small tropical fish, sunlight from above",
    "mangrove": "underwater view of mangrove tree roots in clear shallow water with small silver fish swimming between them",
    "seagrass meadow": "a green seagrass meadow in clear shallow water with a sea turtle grazing",
    "sea otter": "a sea otter floating on its back in calm water, holding its paws together",
    "penguin": "a penguin swimming underwater with a trail of silver bubbles",
    "seal": "a curious harbor seal underwater looking at the camera, kelp in the background",
    "starfish": "a bright orange starfish in a clear rock pool with small shells and seaweed",
    "hermit crab": "a hermit crab peeking out of a spiral shell on white sand underwater",
    "cuttlefish": "a cuttlefish hovering over sand with rippling fins and patterned skin",
    "giant clam": "a giant clam with a wavy blue and green mantle on a coral reef, macro",
    "sea urchin": "a purple sea urchin with long spines on a rock, small fish nearby",
    "moorish idol": "a moorish idol fish with black, white and yellow stripes and a long fin",
    "garden eels": "a group of garden eels poking out of the sandy sea floor, swaying gently",
    "cleaner shrimp": "a red and white striped cleaner shrimp on coral, long white antennae, macro",
    "boxfish": "a yellow boxfish with black spots swimming near coral, front view",
    "sea lion": "a playful sea lion swimming upside down in clear water near a rocky reef",
    "beluga whale": "a smiling white beluga whale swimming in pale blue water",
    "glowing plankton": "glowing blue bioluminescent plankton lighting up waves on a beach at night",
    "flamingo tongue snail": "a flamingo tongue snail with orange and black patterned shell on a purple sea fan, macro",
    "christmas tree worms": "colorful christmas tree worms like little spiral trees on a coral, macro",
}


def _openai(messages, temperature=0.8):
    body = {"model": "gpt-4o-mini", "response_format": {"type": "json_object"}, "temperature": temperature,
            "messages": messages}
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {ss._openai_key()}",
                                          "Content-Type": "application/json"})
    return json.loads(json.load(urllib.request.urlopen(req, context=_SSL, timeout=90))["choices"][0]["message"]["content"])


def _replicate_key():
    k = os.environ.get("REPLICATE_API_TOKEN")
    if k:
        return k
    apis = pathlib.Path(__file__).with_name(".APIs.txt")
    if apis.exists():
        for line in apis.read_text(encoding="utf-8-sig").splitlines():
            if line.lower().startswith("replicate"):
                return line.split("=", 1)[1].strip()
    raise SystemExit("No REPLICATE_API_TOKEN")


def _history():
    """Earlier daily photos, newest first (empty if the manifest can't be read)."""
    try:
        data = json.loads(urllib.request.urlopen(_MANIFEST_URL, context=_SSL, timeout=15).read())
    except Exception as exc:
        print(f"[history] manifest unavailable ({exc}); no repeat protection this run")
        return []
    return [e for e in data.get("episodes", []) if e.get("series_title") == SERIES_TITLE]


def _norm(t):
    return " ".join("".join(ch for ch in str(t).lower() if ch.isalnum() or ch == " ").split())


def _words(subject, history):
    """A NEW scene for the picture plus its title, fact, question and alt
    text. Every photo must be unique: the scene, title and fact may not
    repeat anything posted before, even when the animal comes round again."""
    before = [e for e in history if e.get("creature") == subject]
    past_scenes = [e.get("scene") or SUBJECTS[subject] for e in before]
    past_facts = [e.get("learning_objective", "") for e in before]
    all_titles = {_norm(e.get("title", "")) for e in history}
    ask = (f"Subject: {subject}. What it looks like: {SUBJECTS[subject]}.\n"
           + (f"Scenes already shown (choose a clearly different pose, place, moment or company): "
              f"{'; '.join(past_scenes)}\n" if past_scenes else "")
           + (f"Facts already used (teach a different one): {'; '.join(past_facts)}\n" if past_facts else ""))
    system = ("You plan one photo-style picture for a preschool (ages 2-6) ocean page and write its caption, "
              "read aloud by parents. Return JSON: {\"scene\": \"one sentence describing exactly what the "
              "picture shows: the animal, what it is doing, where, light and mood; real sea habitat; gentle\", "
              "\"title\": \"3-6 word title\", \"fact\": \"one or two short sentences with one simple, TRUE, "
              "well-known fact\", \"question\": \"one playful question for the child, e.g. 'Can you count "
              "its arms?'\", \"alt_text\": \"one sentence describing the picture for blind users\"}. "
              "Warm, simple words. Nothing scary: no hunting, no teeth, no danger.")
    for attempt in range(3):
        out = _openai([{"role": "system", "content": system}, {"role": "user", "content": ask}], temperature=1.0)
        missing = [k for k in ("scene", "title", "fact", "question", "alt_text")
                   if not isinstance(out.get(k), str) or not out[k].strip()]
        if missing:
            print(f"  caption attempt {attempt + 1}: missing {missing}"); continue
        if _norm(out["title"]) in all_titles:
            print(f"  caption attempt {attempt + 1}: title '{out['title']}' was used before")
            ask += f"Do not use the title '{out['title']}' or any title used before.\n"; continue
        return out
    raise SystemExit("Could not write a new, unique caption — not posting a repeat.")


def _paint(scene):
    body = {"input": {"prompt": f"{scene}. {_STYLE}", "aspect_ratio": "4:5",
                      "output_format": "jpg", "safety_tolerance": 2}}
    headers = {"Authorization": f"Bearer {_replicate_key()}", "User-Agent": _UA,
               "Content-Type": "application/json", "Prefer": "wait=60"}
    req = urllib.request.Request(f"https://api.replicate.com/v1/models/{_MODEL}/predictions",
                                 data=json.dumps(body).encode(), headers=headers)
    r = json.loads(urllib.request.urlopen(req, context=_SSL, timeout=120).read())
    deadline = time.time() + 300
    while r["status"] not in ("succeeded", "failed", "canceled") and time.time() < deadline:
        time.sleep(3)
        r = json.loads(urllib.request.urlopen(urllib.request.Request(r["urls"]["get"], headers=headers),
                                              context=_SSL, timeout=60).read())
    if r["status"] != "succeeded":
        raise RuntimeError(f"Replicate {r['status']}: {r.get('error')}")
    url = r["output"][0] if isinstance(r["output"], list) else r["output"]
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": _UA}),
                                  context=_SSL, timeout=60).read()


def _check(jpg, subject, scene):
    """(ok, reason). The picture must pass every test to be posted."""
    img = Image.open(io.BytesIO(jpg)).convert("RGB")
    img.thumbnail((1024, 1024))
    buf = io.BytesIO(); img.save(buf, "JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode()
    verdict = _openai([{"role": "user", "content": [
        {"type": "text", "text":
            f"This picture will be posted on a preschool page as a '{subject}'. It should show: "
            f"{scene}. Look closely and reply with JSON only: "
            '{"right_subject": true/false, "anatomy_ok": true/false, "has_text": true/false, '
            '"kid_safe": true/false, "problem": "short reason if anything fails, else empty"}. '
            f"right_subject = it clearly is a {subject} as described. anatomy_ok = false if any animal has "
            "extra, missing, merged or melted body parts, wrong number of eyes/fins/arms, or looks "
            "deformed. has_text = true if there are ANY letters, words, logos, watermarks, signatures or "
            "brand marks anywhere, however small. kid_safe = false if anything could scare a small child."},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}}]}],
        temperature=0)
    if verdict.get("has_text") is not False:
        return False, f"text/logo in image: {verdict.get('problem')}"
    for key in ("right_subject", "anatomy_ok", "kid_safe"):
        if verdict.get(key) is not True:
            return False, f"{key} failed: {verdict.get('problem')}"
    return True, ""


def _brand(jpg):
    """Stamp the SEABiNi logo in the top-left corner: clear of TikTok's
    caption (bottom-left) and buttons (right side)."""
    img = Image.open(io.BytesIO(jpg)).convert("RGBA")
    logo = Image.open(_LOGO).convert("RGBA")
    w = int(img.width * _LOGO_WIDTH)
    logo = logo.resize((w, int(logo.height * w / logo.width)), Image.LANCZOS)
    m = int(img.width * _LOGO_MARGIN)
    img.alpha_composite(logo, (m, m))
    buf = io.BytesIO(); img.convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


def make_photo(out_path, subject=None):
    if subject and subject not in SUBJECTS:
        raise SystemExit(f"Unknown subject '{subject}'. Choose one of: {', '.join(SUBJECTS)}")
    history = _history()
    recent = [e.get("creature") for e in history[:_RECENT]]
    subject = subject or random.choice([s for s in SUBJECTS if s not in recent] or list(SUBJECTS))
    words = _words(subject, history)
    print(f"PHOTO: {subject} — {words['scene']}")
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            jpg = _paint(words["scene"])
        except (RuntimeError, urllib.error.URLError) as exc:
            print(f"  attempt {attempt}: generation failed ({exc})")
            continue
        ok, why = _check(jpg, subject, words["scene"])
        if ok:
            # The logo-free original is kept too: the weekly photo video
            # reframes each picture and stamps its own logo.
            raw_path = str(pathlib.Path(out_path).with_name(pathlib.Path(out_path).stem + "_raw.jpg"))
            pathlib.Path(raw_path).write_bytes(jpg)
            jpg = _brand(jpg)  # after the check, which rejects any text in the picture
            pathlib.Path(out_path).write_bytes(jpg)
            print(f"  attempt {attempt}: passed the check -> {out_path} ({len(jpg)} bytes)")
            break
        print(f"  attempt {attempt}: rejected ({why})")
    else:
        raise SystemExit(f"No picture of a {subject} passed the check in {_ATTEMPTS} tries — not posting today.")
    meta = {"title": words["title"], "series_title": SERIES_TITLE, "creature": subject,
            "fact": words["fact"], "question": words["question"], "alt_text": words["alt_text"],
            "scene": words["scene"],
            "raw_file": pathlib.Path(raw_path).name}
    pathlib.Path("photo_meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


if __name__ == "__main__":
    make_photo(sys.argv[1] if len(sys.argv) > 1 else "photo.jpg", sys.argv[2] if len(sys.argv) > 2 else None)
