#!/usr/bin/env python3
"""Generate one illustration per story with Cloudflare Workers AI (FLUX.1 schnell)
and add it to Assets.xcassets in the same layout as the existing images:

  LargeImages/image_N.imageset/image_N.png   (1024x1024)
  SmallImages/ua/uaN.imageset/uaN.png        (128x128)

Usage:
  export CF_ACCOUNT_ID=...   # Cloudflare account id
  export CF_API_TOKEN=...    # token with Workers AI permission
  python3 scripts/generate_story_images.py 321 322        # specific stories
  python3 scripts/generate_story_images.py --dry-run 321  # only print prompts
  python3 scripts/generate_story_images.py --force 321    # overwrite existing

Requires macOS (uses `sips` for conversion/resizing).
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "FairyTalesUA", "Assets.xcassets")
MODEL = "@cf/black-forest-labs/flux-1-schnell"

# FLUX schnell has no negative prompt, and words like "no text / watermark / signature" can
# prime the model to draw exactly that. So the style only says what we DO want: a clean
# full-frame painting with plain background in the corners. Keep scenes free of signs, posters,
# books, letters and maps, which invite fake lettering (see scenes.txt).
STYLE = (
    "children's storybook illustration, soft painterly digital art, warm magical lighting, "
    "rich detail, gentle colors, Ukrainian folk fairy-tale atmosphere, single scene, "
    "full-frame artwork that fills the entire square canvas, subject near the center, "
    "soft plain natural background in all four corners, pure image"
)

# One scene per story (story id -> scene description).
SCENES = {
    321: "a white stork building a big nest of twigs and straw on the roof of an old village cottage, "
         "two village children waving from below, spring morning, blossoming trees",
    322: "a smiling little girl embroidering a white cloth with red poppies and blue cornflowers, "
         "her grandmother hugging her happily, cozy village room, warm lamp light",
    323: "a big friendly brown bear bowing politely in front of a hollow tree with a beehive, "
         "bees offering him a bowl of golden honey, a wise tortoise watching nearby, sunny forest",
    324: "a little forest nymph with leafy hair watering wilting flowers from a green leaf, "
         "squirrels and bunnies digging a small channel, a clear stream flowing to the flowers, ancient oak behind",
    325: "a smiling village boy sitting in an attic holding an old clay jug that glows softly, "
         "golden light and tiny story images floating out of the jug, dusty beams and sunbeams",
    326: "a fluffy ginger kitten in a snowy yard catching falling snowflakes, one snowflake on its nose, "
         "playful pose, an old grey cat watching kindly from a fence, soft winter morning light",
    327: "a little girl in a woolen coat kneeling in an oak grove and holding a large glowing acorn to her ear, "
         "golden autumn light, a young oak tree growing in the distance",
    328: "a tiny brave mouse with a small bundle on a stick walking across a golden wheat field, "
         "a grasshopper playing a violin for him, an old windmill and a river in the background, warm sunset",
    329: "a young shepherd boy in the misty mountains ringing a small bronze bell, sheep gathering around him "
         "out of the fog, a little lamb peeking from bushes, soft morning light",
    330: "a cheerful classroom where children and a young teacher cook red borscht together in a big pot, "
         "vegetables on the table, beets cabbage carrots dill, steam rising, warm friendly atmosphere",
}

# More scenes live in scenes.txt, one "number|scene" per line.
_scenes_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scenes.txt")
if os.path.exists(_scenes_file):
    for _line in open(_scenes_file, encoding="utf-8"):
        if "|" in _line:
            _n, _scene = _line.strip().split("|", 1)
            SCENES[int(_n)] = _scene


class QuotaExceeded(Exception):
    pass


class PromptRejected(Exception):
    """Cloudflare's content filter rejected the prompt (false positives happen)."""


CONTENTS_LARGE = {
    "images": [
        {"filename": "", "idiom": "universal", "scale": "1x"},
        {"idiom": "universal", "scale": "2x"},
        {"idiom": "universal", "scale": "3x"},
    ],
    "info": {"author": "xcode", "version": 1},
}


def generate(prompt, seed, account, token, steps):
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}"
    body = json.dumps({"prompt": prompt, "steps": steps}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "FairyTalesUA-image-generator/1.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")[:500]
        if e.code == 429 or "4006" in msg or "daily free allocation" in msg:
            raise QuotaExceeded(msg)
        if "NSFW" in msg or "8007" in msg:
            raise PromptRejected(msg)
        sys.exit(f"API error {e.code}: {msg}")
    if not data.get("success"):
        sys.exit(f"API returned failure: {data.get('errors')}")
    return base64.b64decode(data["result"]["image"])


def sips(*args):
    subprocess.run(["sips", *args], check=True, stdout=subprocess.DEVNULL)


def width_height(path):
    out = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", path],
                         check=True, capture_output=True, text=True).stdout
    vals = [int(l.split(":")[1]) for l in out.splitlines() if "pixel" in l]
    return vals[0], vals[1]


def write_imageset(folder, name, png_path):
    os.makedirs(folder, exist_ok=True)
    shutil.copy(png_path, os.path.join(folder, f"{name}.png"))
    contents = json.loads(json.dumps(CONTENTS_LARGE))
    contents["images"][0]["filename"] = f"{name}.png"
    with open(os.path.join(folder, "Contents.json"), "w") as f:
        json.dump(contents, f, indent=2)
        f.write("\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="+", help="story numbers or ranges like 331-500")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--steps", type=int, default=4, help="1-8, more = better quality (default 4)")
    args = ap.parse_args()

    account, token = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
    if not args.dry_run and not (account and token):
        sys.exit("Set CF_ACCOUNT_ID and CF_API_TOKEN environment variables first.")

    ids = []
    for token_ in args.ids:
        if "-" in token_:
            a, b = token_.split("-")
            ids += range(int(a), int(b) + 1)
        else:
            ids.append(int(token_))

    for n in ids:
        if n not in SCENES:
            sys.exit(f"No scene defined for story {n}; add it to SCENES.")
        large_dir = os.path.join(ASSETS, "LargeImages", f"image_{n}.imageset")
        small_dir = os.path.join(ASSETS, "SmallImages", "ua", f"ua{n}.imageset")
        prompt = f"{SCENES[n]}. {STYLE}"
        print(f"[{n}] {prompt}")
        if args.dry_run:
            continue
        if os.path.exists(large_dir) and not args.force:
            print(f"[{n}] already exists, skipping (use --force)")
            continue
        try:
            raw = generate(prompt, seed=n, account=account, token=token, steps=args.steps)
        except PromptRejected:
            print(f"[{n}] SKIPPED: prompt rejected by the content filter, reword scene {n}")
            continue
        except QuotaExceeded as e:
            print(f"[{n}] DAILY LIMIT REACHED, stopping. Resume tomorrow with: "
                  f"python3 scripts/generate_story_images.py {n}-{ids[-1]}\n{e}")
            sys.exit(3)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "raw")
            open(src, "wb").write(raw)
            big, small = os.path.join(tmp, "big.png"), os.path.join(tmp, "small.png")
            sips("-s", "format", "png", src, "--out", big)
            w, h = width_height(big)
            if (w, h) != (1024, 1024):
                print(f"[{n}] note: model returned {w}x{h}, resizing to 1024x1024")
                sips("-z", "1024", "1024", big)
            sips("-z", "128", "128", big, "--out", small)
            write_imageset(large_dir, f"image_{n}", big)
            write_imageset(small_dir, f"ua{n}", small)
        print(f"[{n}] done")


if __name__ == "__main__":
    main()
