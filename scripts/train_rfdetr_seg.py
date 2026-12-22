#!/usr/bin/env python3
"""Apache-2.0 RF-DETR-Seg fine-tuning & ONNX export helper for BrewTIPO.

Trains a lightweight, commercial-safe 2-class instance segmentation model:
  - class 0: ``dripper_rim``  (top paper filter / dripper opening for stabilization & NCC)
  - class 1: ``coffee_bed``   (true coffee grounds / slurry surface for 45°-corrected mapping)

Usage (from ``backend/`` with ``uv sync --extra train --extra onnx``)::

    uv run python ../scripts/train_rfdetr_seg.py \\
        --dataset-dir ../BrewDataset/rfdetr_coco \\
        --output-dir ../backend/checkpoints/rfdetr_seg \\
        --size nano --epochs 60 --export-onnx --quantize-int8
"""

from __future__ import annotations

import argparse
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fine-tune Apache-2.0 RF-DETR-Seg (dripper_rim + coffee_bed) and export ONNX."
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        required=True,
        help="COCO-format dataset directory containing train/ and valid/ splits.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("backend/checkpoints/rfdetr_seg"),
        help="Directory to store trained checkpoints and exported ONNX weights.",
    )
    parser.add_argument(
        "--size",
        choices=("nano", "small", "medium"),
        default="nano",
        help="RF-DETR-Seg size tier (all sizes are Apache-2.0; nano is ~33.6M params @ 312x312).",
    )
    parser.add_argument("--epochs", type=int, default=60)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--device", type=str, default="auto", help="auto | mps | cuda | cpu")
    parser.add_argument("--export-onnx", action="store_true", help="Export best weights to ONNX.")
    parser.add_argument(
        "--quantize-int8",
        action="store_true",
        help="Apply ONNX Runtime dynamic INT8 quantization (~40 MB footprint for CPU/cloud/web).",
    )
    return parser.parse_args()


def _resolve_device(requested: str) -> str:
    if requested != "auto":
        return requested
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return "mps"
    except ImportError:
        pass
    return "cpu"


def main() -> None:
    args = parse_args()
    try:
        import rfdetr  # type: ignore[import-not-found]
    except ImportError as exc:
        raise SystemExit(
            "rfdetr is not installed. Run `cd backend && uv sync --extra train --extra onnx` first."
        ) from exc

    cls_map = {
        "nano": getattr(rfdetr, "RFDETRSegNano", None),
        "small": getattr(rfdetr, "RFDETRSegSmall", None),
        "medium": getattr(rfdetr, "RFDETRSegMedium", None),
    }
    model_cls = cls_map[args.size]
    if model_cls is None:
        raise SystemExit(
            f"Installed rfdetr version does not expose RFDETRSeg{args.size.title()}; "
            "upgrade rfdetr>=1.3.0."
        )

    device = _resolve_device(args.device)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    print(f"Training RF-DETR-Seg ({args.size}, Apache-2.0) on {device} -> {args.output_dir}")

    model = model_cls()
    model.train(
        dataset_dir=str(args.dataset_dir),
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        output_dir=str(args.output_dir),
        device=device,
    )

    if args.export_onnx:
        print("Exporting RF-DETR-Seg to ONNX...")
        model.export(format="onnx", output_dir=str(args.output_dir))
        onnx_files = sorted(args.output_dir.glob("*.onnx"))
        if onnx_files:
            exported = onnx_files[-1]
            print(f"Exported ONNX model: {exported} ({exported.stat().st_size / 1e6:.1f} MB)")
            if args.quantize_int8:
                try:
                    from onnxruntime.quantization import (  # type: ignore[import-not-found]
                        QuantType,
                        quantize_dynamic,
                    )

                    q_path = exported.with_name(f"{exported.stem}_int8.onnx")
                    quantize_dynamic(
                        model_input=str(exported),
                        model_output=str(q_path),
                        weight_type=QuantType.QUInt8,
                    )
                    print(f"Quantized INT8 ONNX: {q_path} ({q_path.stat().st_size / 1e6:.1f} MB)")
                except ImportError:
                    print("onnxruntime quantization unavailable; skipping INT8 quantization.")


if __name__ == "__main__":
    main()
