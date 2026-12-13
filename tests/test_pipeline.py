"""End-to-end tests on synthetic footage.

Run:  TZ=Asia/Kolkata python -m pytest tests -q
Optional people test: set FACE_IMAGES="personA1.jpg,personA2.jpg,personB.jpg" (and have a face model downloaded).
"""
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("exiftool")),
                                reason="needs ffmpeg + exiftool")


def manifest(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[str(p)] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
    return out


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    base = tmp_path_factory.mktemp("fs")
    os.environ["FOOTAGE_SORTER_HOME"] = str(base / "home")
    os.environ.setdefault("TZ", "Asia/Kolkata")
    if hasattr(__import__("time"), "tzset"):
        __import__("time").tzset()
    faces = [f for f in os.environ.get("FACE_IMAGES", "").split(",") if f]
    subprocess.run([sys.executable, str(ROOT / "tests" / "make_test_footage.py"), str(base / "footage"), *faces], check=True)
    settings = {"output_root": str(base / "Sorted"), "speed": "standard" if faces else "fast"}
    if os.environ.get("FACE_MODEL"):
        settings["face_model"] = os.environ["FACE_MODEL"]
    (base / "home").mkdir(exist_ok=True)
    (base / "home" / "settings.json").write_text(json.dumps(settings))
    return base, bool(faces)


def run_sort(base, card, *extra):
    from footage_sorter.cli import main
    main(["sort", "--source", str(base / "footage" / card), "--output", str(base / "Sorted"), *extra])


def test_end_to_end(env):
    base, with_faces = env
    before = manifest(base / "footage")
    run_sort(base, "card1", "--event", "Sharma Wedding")
    ev = base / "Sorted" / "2026-12-10_Sharma_Wedding"
    assert ev.is_dir()
    timeline = sorted(p.name for p in (ev / "Timeline").iterdir())
    # true times: Sony XML time, Canon local time corrected by the suggested clock offset
    assert timeline[0] == "2026-12-10_14-30-00_CamA_S01_C0001.MP4"
    assert any(n.startswith("2026-12-10_14-30-01_CamB_S01_MVI_0001") for n in timeline)
    # party past midnight stays in the timeline, shoot day = Day 1
    assert any(n.startswith("2026-12-11_00-40-00_CamA") for n in timeline)
    # two locations -> two different scenes
    rows = list(csv.DictReader(open(ev / "shoot_log.csv", encoding="utf-8-sig")))
    scene = {r["Original file"].split(os.sep)[-1].split("/")[-1]: r["Scene"] for r in rows}
    assert scene["C0001.MP4"] == scene["MVI_0001.MP4"] == scene["IMG_0001.JPG"] == "S01"
    assert scene["C0006.MP4"] == scene["MVI_0006.MP4"] != "S01"
    # phone clips without dates -> _Needs_Review
    assert len(list((ev / "_Needs_Review").iterdir())) == 3
    # unsupported notice
    note = (ev / "Unsupported_files.txt").read_text()
    assert "A001_C003.braw" in note and "broken.mp4" in note and "MP4 or MOV" in note
    # catalogue + editor imports exist
    for f in ("Catalogue.html", "Edit_Import/Premiere_Bins.xml", "Edit_Import/Resolve_Metadata.csv"):
        assert (ev / f).is_file()
    # copies are byte-identical
    for r in rows:
        src = Path(r["Original file"])
        dst = ev / r["Folder"] / r["New file"]
        assert hashlib.sha256(src.read_bytes()).digest() == hashlib.sha256(dst.read_bytes()).digest()

    # Day 2 card is added to the existing event automatically (suggestion) with the same camera labels
    run_sort(base, "card2")
    names = sorted(p.name for p in (ev / "Timeline").iterdir())
    assert any(n.startswith("2026-12-11_12-01-01_CamB_") for n in names), names  # +193 s remembered for CamB
    assert len(list((base / "Sorted").iterdir())) == 1

    # re-running card 1 finds nothing new
    from footage_sorter.config import Settings
    from footage_sorter.engine import Engine
    res = Engine(Settings.load()).scan([str(base / "footage" / "card1")])
    assert res.items == []

    # THE RULE: originals untouched (content, size, modified time)
    assert manifest(base / "footage") == before

    if with_faces:
        data = json.loads((ev / "Catalogue_files" / "event.json").read_text())
        stage = {it["people"][0] for it in data["items"].values() if it["scene"] == "S01" and it["people"]}
        assert len(stage) == 1  # same person (two different photos) -> one identity


def test_output_inside_source_is_refused(env):
    base, _ = env
    from footage_sorter import copier
    with pytest.raises(copier.SafetyError):
        copier.check_output_location(base / "footage" / "card1" / "out", [base / "footage" / "card1"])


def test_offset_parsing():
    from footage_sorter.gui import fmt_offset, parse_offset
    assert parse_offset("+00:03:12") == 192
    assert parse_offset("-1d 02:00:00") == -(86400 + 7200)
    assert parse_offset("192") == 192
    assert parse_offset(fmt_offset(-3725)) == -3725
