"""Setup helper for BrewTIPO's Apache-2.0 vision stack (SAM 2.1 + OWLv2 + SigLIP + RapidOCR).

Usage:
    cd backend
    uv sync --extra vision
    uv run python scripts/setup_vision.py
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

CHECKPOINT_URLS: dict[str, tuple[str, str]] = {
    "small": (
        "sam2.1_hiera_small.pt",
        "https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_small.pt",
    ),
    "base_plus": (
        "sam2.1_hiera_base_plus.pt",
        "https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_base_plus.pt",
    ),
}

BACKEND_ROOT = Path(__file__).resolve().parent.parent
CHECKPOINTS_DIR = BACKEND_ROOT / "checkpoints"


def _download_with_progress(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")

    def _hook(blocks: int, block_size: int, total_size: int) -> None:
        if total_size <= 0:
            return
        downloaded = min(total_size, blocks * block_size)
        pct = (downloaded / total_size) * 100.0
        mb_done = downloaded / (1024 * 1024)
        mb_total = total_size / (1024 * 1024)
        print(f"\r  Downloading {dest.name}: {pct:5.1f}% ({mb_done:.1f}/{mb_total:.1f} MB)", end="")

    print(f"Downloading Apache-2.0 SAM 2.1 weights from:\n  {url}")
    urllib.request.urlretrieve(url, tmp, reporthook=_hook)
    print()
    tmp.replace(dest)
    print(f"Saved checkpoint to: {dest}")


def _check_runtime() -> bool:
    print("\nChecking installed vision packages:")
    all_ok = True

    try:
        import torch  # pyright: ignore[reportMissingImports]

        if torch.cuda.is_available():
            device = f"CUDA ({torch.cuda.get_device_name(0)})"
        elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            device = "Apple Silicon MPS"
        else:
            device = "CPU"
        print(f"  [OK] torch {torch.__version__} — device: {device}")
    except ImportError:
        print("  [MISSING] torch — install with: uv sync --extra vision")
        all_ok = False

    for mod_name, label in (
        ("sam2", "SAM 2.1 (Apache-2.0)"),
        ("transformers", "Transformers / OWLv2 + SigLIP (Apache-2.0)"),
        ("rapidocr_onnxruntime", "RapidOCR ONNX (Apache-2.0)"),
    ):
        try:
            __import__(mod_name)
            print(f"  [OK] {label}")
        except ImportError:
            print(f"  [MISSING] {label} ({mod_name})")
            all_ok = False

    return all_ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Download SAM 2.1 weights and verify vision stack")
    parser.add_argument(
        "--variant",
        choices=("small", "base_plus"),
        default="small",
        help="SAM 2.1 checkpoint size (default: small, ~184 MB — ideal for 16 GB Apple Silicon)",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Only check installed packages and existing checkpoints without downloading",
    )
    args = parser.parse_args()

    filename, url = CHECKPOINT_URLS[args.variant]
    target = CHECKPOINTS_DIR / filename

    if target.exists():
        size_mb = target.stat().st_size / (1024 * 1024)
        print(f"[OK] SAM 2.1 checkpoint already present: {target} ({size_mb:.1f} MB)")
    elif args.check_only:
        print(f"[MISSING] SAM 2.1 checkpoint not found at: {target}")
    else:
        _download_with_progress(url, target)

    ok = _check_runtime()
    if ok and target.exists():
        print(
            "\nBrewTIPO real vision + TIPO stack is ready!\n"
            "No extra env vars needed — BrewTIPO auto-detects backend/checkpoints/.\n"
            "Start the backend with:\n"
            "  BREWTIPO_Q_SYNC=true uv run python manage.py runserver 0.0.0.0:8000"
        )
        return 0

    print("\nFinish installing dependencies with:\n  uv sync --extra vision")
    return 1


if __name__ == "__main__":
    sys.exit(main())
