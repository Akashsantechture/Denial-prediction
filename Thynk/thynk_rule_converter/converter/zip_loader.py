from pathlib import Path
from zipfile import ZipFile, BadZipFile
import shutil

from config import INPUT_ZIP, EXTRACTED_DIR, ALLOWED_SOURCE_SUFFIXES


def load_drl_sources(zip_path: Path = INPUT_ZIP, output_dir: Path = EXTRACTED_DIR):
    """
    Extract readable DRL source files from the supplied ZIP.
    Compiled .pkg files and directories are ignored.
    Returns a list of dictionaries: {package_name, path, text}.
    """
    if not zip_path.exists():
        raise FileNotFoundError(
            f"ZIP not found: {zip_path}\n"
            "Place uae-rules.zip inside the project's input/ directory."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    sources = []

    try:
        with ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue

                member = Path(info.filename)
                suffix = member.suffix.lower()

                # Ignore compiled Drools packages and unrelated files.
                if suffix == ".pkg" or suffix not in ALLOWED_SOURCE_SUFFIXES:
                    continue

                raw_name = member.name
                package_name = Path(raw_name).stem if suffix else Path(raw_name).name

                # Avoid path traversal: write only a sanitized basename.
                safe_name = Path(raw_name).name
                if not safe_name:
                    continue

                target = output_dir / safe_name
                data = zf.read(info)
                target.write_bytes(data)

                try:
                    text = data.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = data.decode("latin-1")

                if "rule" not in text.lower() or "when" not in text.lower():
                    continue

                sources.append({
                    "package_name": package_name,
                    "path": target,
                    "text": text
                })

    except BadZipFile as exc:
        raise ValueError(f"Invalid ZIP archive: {zip_path}") from exc

    if not sources:
        raise ValueError(
            "No readable DRL source files were found. "
            "Check that the ZIP contains extensionless DRL files or .drl files."
        )

    # Stable order makes reruns and reports predictable.
    sources.sort(key=lambda x: x["package_name"].lower())
    return sources
