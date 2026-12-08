"""Install the pinned English voice model from Alpha Cephei."""

import argparse
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import VOICE_DATA_ROOT, VOICE_MODEL_NAME

MODEL_URL = f"https://alphacephei.com/vosk/models/{VOICE_MODEL_NAME}.zip"
MODEL_SHA256 = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"


def install_model(destination: Path, archive: Path | None) -> Path:
    model = destination / VOICE_MODEL_NAME
    if (model / "am" / "final.mdl").is_file():
        return model
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination) as directory:
        if archive is None:
            archive = Path(directory) / "model.zip"
            with urlopen(MODEL_URL, timeout=120) as response, archive.open("wb") as output:
                shutil.copyfileobj(response, output)
        with archive.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != MODEL_SHA256:
                raise ValueError("Voice model archive checksum mismatch")
        with ZipFile(archive) as model_zip:
            model_zip.extractall(directory)
        (Path(directory) / VOICE_MODEL_NAME).rename(model)
    return model


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", nargs="?", type=Path, default=VOICE_DATA_ROOT)
    parser.add_argument("--archive", type=Path, help="Use a previously downloaded copy of the official model archive")
    args = parser.parse_args()
    print(install_model(args.destination, args.archive))
