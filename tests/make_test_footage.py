"""Build a small synthetic multi-camera shoot for testing (NOT part of the app).

Usage: TZ=Asia/Kolkata python tests/make_test_footage.py <out_dir> <personA_photo1.jpg> <personA_photo2.jpg> <personB.jpg>
(Person A appears through two DIFFERENT photos, so recognising them is a real test.)

Creates:
  card1/  Day 1 + late party past midnight
     CamA_FX3/PRIVATE/M4ROOT/CLIP/C000x.MP4 + C000xM01.XML  (Sony-style, correct clock, UTC in file)
     CamB_R6/DCIM/100CANON/MVI_000x.MP4 + IMG_000x.JPG      (Canon-style, clock 192 s slow, local in file)
     Phone/clip_x.mp4                                         (no date inside; file dates = copy date)
     A001_C003.braw, broken.mp4                               (unsupported / undecodable)
  card2/  Day 2 (to test "add to existing event")
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np

OUT = Path(sys.argv[1])
def _load(p, height=380):
    im = cv2.imread(p)
    return cv2.resize(im, (int(im.shape[1] * height / im.shape[0]), height))


HAS_FACES = len(sys.argv) >= 5
PERSON_A = [_load(sys.argv[2]), _load(sys.argv[3])] if HAS_FACES else []
PERSON_B = [_load(sys.argv[4])] if HAS_FACES else []
CANON_SLOW = 192  # Cam B clock is 3 min 12 s behind
IST = timezone(timedelta(hours=5, minutes=30))
rng = random.Random(7)

SCENES = {
    "stage": (30, 110, 220),   # warm orange (BGR)
    "lobby": (200, 140, 40),   # blue
    "party": (150, 30, 120),   # purple
    "lawn": (60, 170, 60),     # green
}


def frame(scene: str, face_ids: list[int], label: str) -> np.ndarray:
    base = np.array(SCENES[scene], np.float32)
    h, w = 720, 1280
    img = np.zeros((h, w, 3), np.float32)
    grad = np.linspace(0.6, 1.2, w)[None, :, None]
    img[:] = base * grad
    noise = np.random.default_rng(rng.randint(0, 10**6)).normal(0, 12, (h, w, 3))
    img = np.clip(img + noise, 0, 255).astype(np.uint8)
    # decor: a few rectangles that belong to the location
    r2 = random.Random(scene)
    for _ in range(6):
        x, y = r2.randint(0, w - 200), r2.randint(0, 200)
        cv2.rectangle(img, (x, y), (x + 180, y + 60), tuple(int(c * 0.5) for c in SCENES[scene]), -1)
    for k, fid in enumerate(face_ids if HAS_FACES else []):
        f = rng.choice(PERSON_A if fid == 0 else PERSON_B)
        s = rng.uniform(0.55, 0.8)
        fh, fw = int(f.shape[0] * s), int(f.shape[1] * s)
        fimg = cv2.resize(f, (fw, fh))
        fimg = np.clip(fimg.astype(np.float32) * rng.uniform(0.85, 1.1), 0, 255).astype(np.uint8)
        x = min(120 + k * 600 + rng.randint(0, 80), w - fw)
        y = h - fh - rng.randint(0, 60)
        img[y:y + fh, x:x + fw] = fimg
    cv2.putText(img, label, (30, 690), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
    return img


def encode(png: Path, dst: Path, dur: float, creation: str | None):
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(png), "-f", "lavfi",
           "-i", "anullsrc=r=48000:cl=stereo", "-t", str(dur), "-r", "25", "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv420p", "-g", "25", "-c:a", "aac", "-shortest", "-map_metadata", "-1"]
    if creation:
        cmd += ["-metadata", f"creation_time={creation}"]
    cmd.append(str(dst))
    subprocess.run(cmd, check=True, env={**os.environ, "TZ": "UTC"})


def set_mtime(p: Path, local_naive: datetime):
    ts = local_naive.replace(tzinfo=IST).timestamp()
    os.utime(p, (ts, ts))


def sony_clip(card: Path, n: int, true_start: datetime, dur: float, scene: str, faces: list[int]):
    clipdir = card / "CamA_FX3" / "PRIVATE" / "M4ROOT" / "CLIP"
    name = f"C{n:04d}"
    png = OUT / "_png" / f"A{card.name}{n}.png"
    png.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(png), frame(scene, faces, f"CamA {true_start:%H:%M:%S} {scene}"))
    utc = true_start.replace(tzinfo=IST).astimezone(timezone.utc)
    mp4 = clipdir / f"{name}.MP4"
    encode(png, mp4, dur, utc.strftime("%Y-%m-%dT%H:%M:%S.000000Z"))
    (clipdir / f"{name}M01.XML").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<NonRealTimeMeta xmlns="urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.20">\n'
        f'\t<Duration value="{int(dur * 25)}"/>\n'
        f'\t<CreationDate value="{true_start:%Y-%m-%dT%H:%M:%S}+05:30"/>\n'
        '\t<Device manufacturer="Sony" modelName="ILME-FX3" serialNo="5512345"/>\n'
        '</NonRealTimeMeta>\n')
    set_mtime(mp4, true_start + timedelta(seconds=dur))


def canon_clip(card: Path, n: int, true_start: datetime, dur: float, scene: str, faces: list[int]):
    cam_time = true_start - timedelta(seconds=CANON_SLOW)
    png = OUT / "_png" / f"B{card.name}{n}.png"
    cv2.imwrite(str(png), frame(scene, faces, f"CamB {true_start:%H:%M:%S} {scene}"))
    mp4 = card / "CamB_R6" / "DCIM" / "100CANON" / f"MVI_{n:04d}.MP4"
    encode(png, mp4, dur, cam_time.strftime("%Y-%m-%dT%H:%M:%S.000000Z"))  # Canon stores LOCAL time here
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-Make=Canon", "-Model=Canon EOS R6", str(mp4)], check=True)
    set_mtime(mp4, cam_time + timedelta(seconds=dur))


def canon_photo(card: Path, n: int, true_t: datetime, scene: str, faces: list[int]):
    cam_time = true_t - timedelta(seconds=CANON_SLOW)
    jpg = card / "CamB_R6" / "DCIM" / "100CANON" / f"IMG_{n:04d}.JPG"
    jpg.parent.mkdir(parents=True, exist_ok=True)
    big = cv2.resize(frame(scene, faces, f"Photo {true_t:%H:%M:%S}"), (2560, 1440))
    cv2.imwrite(str(jpg), big, [cv2.IMWRITE_JPEG_QUALITY, 85])
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-Make=Canon", "-Model=Canon EOS R6",
                    "-SerialNumber=012345678", f"-DateTimeOriginal={cam_time:%Y:%m:%d %H:%M:%S}",
                    "-OffsetTimeOriginal=", str(jpg)], check=True)
    set_mtime(jpg, cam_time)


def main():
    c1, c2 = OUT / "card1", OUT / "card2"
    d1 = datetime(2026, 12, 10)
    t = lambda d, hh, mm, ss=0: d.replace(hour=hh, minute=mm, second=ss)
    truth = {}
    # Day 1 - stage (face 0), Cam A main, Cam B b-roll starting together
    for n, (hh, mm) in enumerate([(14, 30), (14, 34), (14, 39), (14, 45), (14, 52)], 1):
        sony_clip(c1, n, t(d1, hh, mm), 8, "stage", [0]); truth[f"C{n:04d}"] = ("stage", [0])
    for n, (hh, mm, ss) in enumerate([(14, 30, 0), (14, 34, 0), (14, 39, 0), (14, 45, 0), (14, 47, 30)], 1):
        canon_clip(c1, n, t(d1, hh, mm, ss), 6, "stage", [0])
    canon_photo(c1, 1, t(d1, 14, 33), "stage", [0])
    canon_photo(c1, 2, t(d1, 14, 41), "stage", [0])
    # Day 1 - lobby (face 1)
    for n, (hh, mm) in enumerate([(15, 20), (15, 26), (15, 33)], 6):
        sony_clip(c1, n, t(d1, hh, mm), 8, "lobby", [1])
    for n, (hh, mm, ss) in enumerate([(15, 21, 10), (15, 27, 40)], 6):
        canon_clip(c1, n, t(d1, hh, mm, ss), 6, "lobby", [1])
    canon_photo(c1, 3, t(d1, 15, 25), "lobby", [1])
    # Day 1 - party past midnight (both faces)
    sony_clip(c1, 9, t(d1, 23, 50), 8, "party", [0, 1])
    sony_clip(c1, 10, t(d1 + timedelta(days=1), 0, 40), 8, "party", [0, 1])
    # Phone clips with no date inside; file dates = when copied (12 Dec 10:00)
    for k in range(3):
        png = OUT / "_png" / f"P{k}.png"
        cv2.imwrite(str(png), frame("stage", [0], f"Phone {k}"))
        mp4 = c1 / "Phone" / f"clip_{k}.mp4"
        encode(png, mp4, 5, None)
        set_mtime(mp4, datetime(2026, 12, 12, 10, 0, 5 * k))
    # Unsupported / broken
    (c1 / "A001_C003.braw").write_bytes(os.urandom(4096))
    (c1 / "CamA_FX3" / "broken.mp4").write_bytes(os.urandom(50000))
    # Day 2 on another card
    d2 = datetime(2026, 12, 11)
    sony_clip(c2, 11, t(d2, 12, 0), 8, "lawn", [0])
    sony_clip(c2, 12, t(d2, 12, 5), 8, "lawn", [0])
    canon_clip(c2, 9, t(d2, 12, 1), 6, "lawn", [0])
    import shutil
    shutil.rmtree(OUT / "_png")
    print(json.dumps({"ok": True, "out": str(OUT)}))


if __name__ == "__main__":
    main()
