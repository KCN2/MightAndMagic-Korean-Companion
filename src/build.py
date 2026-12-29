"""
build.py - PyInstaller build script for Might & Magic 1-3 Korean Companion.
Usage:
  python build.py            -> dist/MM13_Korean_Companion.exe (dev)
  python build.py --release  -> release/ (MM13_Korean_Companion.exe + release docs)
"""

import os
import shutil
import subprocess
import sys
import zipfile

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
FLAGS_PATH = os.path.join(SRC_DIR, "mm_build_flags.py")
RELEASE_DOCS = os.path.join(SRC_DIR, "docs", "release")

DATAS = [
    ("mm1_glyphs.json", "."),
    ("mm1_ko_data.json", "."),
    ("mm1_hashed.json", "."),
    ("mm1_map_icons.json", "."),
    ("mm1_surface_marks.json", "."),
    ("mm1_map_event_hints.json", "."),
    ("mm2_glyphs.json", "."),
    ("mm2_ko_data.json", "."),
    ("mm2_hashed.json", "."),
    ("mm2_map_icons.json", "."),
    ("mm2_map_event_hints.json", "."),
    ("mm3_glyphs.json", "."),
    ("mm3_ko_data.json", "."),
    ("mm3_hashed.json", "."),
    ("mm3_map_icons.json", "."),
    ("mm3_map_event_hints.json", "."),
    ("neodgm.ttf", "."),
]


def set_release_flag(val: bool):
    with open(FLAGS_PATH, "w", encoding="utf-8") as f:
        f.write(
            '"""Build-time flags. RELEASE is set to True only during --release builds."""\n\n'
            f"RELEASE = {val}\n"
        )


def main():
    is_release = "--release" in sys.argv
    make_zip = "--zip" in sys.argv
    out_dir = os.path.join(SRC_DIR, "release" if is_release else "dist")
    os.makedirs(out_dir, exist_ok=True)

    env = os.environ.copy()
    build_tools = os.path.join(SRC_DIR, ".build-tools")
    if os.path.isdir(build_tools):
        env["PYTHONPATH"] = build_tools + os.pathsep + env.get("PYTHONPATH", "")

    try:
        if is_release:
            set_release_flag(True)
        cmd = [
            sys.executable, "-m", "PyInstaller",
            "--noconfirm", "--onefile", "--windowed",
            "--name", "MM13_Korean_Companion",
            "--distpath", out_dir,
            "--workpath", os.path.join(SRC_DIR, "build", "release" if is_release else "dev"),
            "--specpath", SRC_DIR,
        ]
        for src, dst in DATAS:
            cmd.extend(["--add-data", f"{os.path.join(SRC_DIR, src)};{dst}"])
        cmd.append(os.path.join(SRC_DIR, "mm_overlay.py"))
        subprocess.check_call(cmd, cwd=SRC_DIR, env=env)

        if is_release:
            doc_files = sorted(os.listdir(RELEASE_DOCS)) if os.path.isdir(RELEASE_DOCS) else []
            keep = {"MM13_Korean_Companion.exe", *doc_files}
            for fn in os.listdir(out_dir):
                fpath = os.path.join(out_dir, fn)
                if fn not in keep and os.path.isfile(fpath):
                    os.remove(fpath)
            for fn in doc_files:
                shutil.copy2(os.path.join(RELEASE_DOCS, fn), os.path.join(out_dir, fn))
            if make_zip:
                zip_path = os.path.join(SRC_DIR, "MM13_Korean_Companion.zip")
                with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    for fn in sorted(keep):
                        fpath = os.path.join(out_dir, fn)
                        if os.path.isfile(fpath):
                            zf.write(fpath, arcname=fn)
                print(f"[*] Release zip: {zip_path}")
    finally:
        if is_release:
            set_release_flag(False)


if __name__ == "__main__":
    main()
