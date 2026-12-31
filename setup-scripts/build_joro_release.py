"""Build what a release of Joro consists of, into dist/: the archive, install.ps1 for it, and the checksums.

    python setup-scripts/build_joro_release.py
    python setup-scripts/build_joro_release.py --engine <folder>    the speech engine's own release

The archive holds what the installers copy and nothing else: each installer names its own files. The
engine's folder comes from `build_voice_engine.ps1 -Release <folder>`; its checksum goes into setup_joro.py.
"""

import argparse
import hashlib
from pathlib import Path
import sys
import zipfile

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
import build_joro_awake_package as awake  # noqa: E402
import install_joro_context as context  # noqa: E402
import install_joro_voice as voice  # noqa: E402
import setup_joro  # noqa: E402

RUNTIME = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll", "vcomp140.dll")
ENGINE = (*voice.ENGINE_FILES[:-1], *RUNTIME, "LICENSE-whisper.cpp.txt")


def files():
    return ("VERSION", *(f"setup-scripts/{name}.py" for name in ("setup_joro", "install_joro_context", "install_joro_voice")),
            *(f"mods/joro-context/{name}" for name in context.FILES), *(f"mods/joro-voice/{name}" for name in (*voice.FILES, "words.txt")),
            *(f"joro-awake/{name}" for name in awake.FILES))


def pack(archive, source, names, prefix=""):
    """The same files give the same archive, whenever and wherever it is built."""
    missing = [name for name in names if not (source / name).is_file()]
    if missing:
        raise SystemExit("These files are missing: " + ", ".join(missing))
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as bundle:
        for name in sorted(names):
            entry = zipfile.ZipInfo(prefix + name, (2026, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(entry, (source / name).read_bytes())
    return hashlib.sha256(archive.read_bytes()).hexdigest()


def build(dist):
    if len(setup_joro.ENGINE["sha256"]) != 64:
        raise SystemExit("setup_joro.py has no checksum of a released speech engine yet")
    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    folder = Path(dist) / f"v{version}"
    archive, script = folder / f"joro-{version}.zip", folder / "install.ps1"
    digest = pack(archive, REPO, files(), f"joro-{version}/")
    text = (SCRIPTS / "install.ps1").read_text(encoding="utf-8")
    script.write_bytes(text.replace("@VERSION@", version).replace("@SHA256@", digest).encode("ascii"))
    sums = "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in (archive, script))
    (folder / "SHA256SUMS").write_bytes(sums.encode("ascii"))
    return folder


def build_engine(source, dist):
    archive = Path(dist) / "voice-engine" / setup_joro.ENGINE["url"].rsplit("/", 1)[1]
    return archive, pack(archive, Path(source), ENGINE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dist", type=Path, default=REPO / "dist")
    parser.add_argument("--engine", type=Path)
    options = parser.parse_args()
    if options.engine:
        print(*build_engine(options.engine, options.dist), sep="\n")
    else:
        print(build(options.dist))
