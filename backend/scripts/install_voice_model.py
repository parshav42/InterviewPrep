"""Install a pinned interview voice model from Alpha Cephei."""

import argparse
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import HINDI_VOICE_MODEL_NAME, VOICE_DATA_ROOT, VOICE_MODEL_NAME

MODELS = {
    "en": (VOICE_MODEL_NAME, "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"),
    "hi": (HINDI_VOICE_MODEL_NAME, "7c50a10866889f0ac21d912c20537a055a597ed09fc1d3e5bcd798f9f0017e48"),
}


def install_model(destination: Path, archive: Path | None, language: str = "en") -> Path:
    model_name, checksum = MODELS[language]
    model = destination / model_name
    if (model / "am" / "final.mdl").is_file():
        return model
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination) as directory:
        if archive is None:
            archive = Path(directory) / "model.zip"
            with urlopen(f"https://alphacephei.com/vosk/models/{model_name}.zip", timeout=120) as response, archive.open("wb") as output:
                shutil.copyfileobj(response, output)
        with archive.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != checksum:
                raise ValueError("Voice model archive checksum mismatch")
        with ZipFile(archive) as model_zip:
            model_zip.extractall(directory)
        (Path(directory) / model_name).rename(model)
    return model


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", nargs="?", type=Path, default=VOICE_DATA_ROOT)
    parser.add_argument("--archive", type=Path, help="Use a previously downloaded copy of the official model archive")
    parser.add_argument("--language", choices=MODELS, default="en")
    args = parser.parse_args()
    print(install_model(args.destination, args.archive, args.language))
