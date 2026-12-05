"""Opt-in actual Gemini provider acceptance on synthetic AEC inputs.

No customer files, database writes, production entitlement mutations or secret
output. One text and/or one image request; no retries. Raster trace validity is
not dimensional or engineering verification.
"""
import argparse
import asyncio
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FIXTURE = (
    "One bedroom 12 feet by 10 feet, ceiling height 8 feet, "
    "one door with explicitly specified 36 inch clear width, "
    "one egress opening with explicitly specified 6 square feet net clear area. "
    "No staircase. Do not infer additional rooms or dimensions."
)


def near(value, target):
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and abs(value - target) <= 0.001
    )


def text_checks(data):
    """Independent expected values; never substitute answers into the model."""
    if not isinstance(data, dict):
        return {"structured_result": False}
    rooms = data.get("rooms")
    doors = data.get("doors_inches")
    windows = data.get("egress_windows_sqft")
    stairs = data.get("stairs", "missing")
    room = rooms[0] if isinstance(rooms, list) and len(rooms) == 1 and isinstance(rooms[0], dict) else {}
    door = doors[0] if isinstance(doors, list) and len(doors) == 1 and isinstance(doors[0], dict) else {}
    window = windows[0] if isinstance(windows, list) and len(windows) == 1 and isinstance(windows[0], dict) else {}
    return {
        "structured_result": isinstance(data.get("notes"), str),
        "one_bedroom": "bedroom" in str(room.get("name", "")).casefold(),
        "area_sqft_120": near(room.get("area_sqft"), 120),
        "ceiling_ft_8": near(room.get("ceiling_ft"), 8),
        "door_inches_36": near(door.get("width_in"), 36),
        "egress_sqft_6": near(window.get("area_sqft"), 6),
        "no_invented_stairs": stairs is None or (
            isinstance(stairs, dict) and stairs.get("rise_in", "missing") is None
            and stairs.get("tread_in", "missing") is None
        ),
    }


async def run(args):
    from app.core.config import settings
    from app.services.gemini_service import gemini_service
    from app.services.local_dxf_service import LocalDxfService, validate_image_source

    if not args.allow_provider_spend:
        raise RuntimeError("Explicit provider-spend authorization is required")
    if not settings.GEMINI_API_KEY or gemini_service is None:
        raise RuntimeError("Gemini configuration is required")
    if args.mode in ("image", "both") and not settings.GEMINI_ALLOW_PAID_IMAGE_GENERATION:
        raise RuntimeError("Image spend is not enabled in the environment")

    report = {
        "scope": "Actual provider smoke using synthetic input; not engineering validation or customer acceptance",
        "text_model": settings.GEMINI_MODEL,
        "image_model": settings.GEMINI_IMAGE_MODEL,
        "engineering_accuracy_verified": False,
        "checks": {},
        "passed": False,
    }
    try:
        if args.mode in ("text", "both"):
            data = await gemini_service.extract_layout_metrics_json(FIXTURE, FIXTURE)
            report["checks"]["text"] = text_checks(data)
        if args.mode in ("image", "both"):
            import ezdxf
            from PIL import Image

            uri = await gemini_service.generate_image(FIXTURE, original_prompt=FIXTURE)
            raw = validate_image_source(uri)
            with Image.open(io.BytesIO(raw)) as image:
                image.verify()
                dimensions = [image.width, image.height]
            report["image"] = {
                "sha256": hashlib.sha256(raw).hexdigest(),
                "dimensions_px": dimensions,
            }
            report["checks"]["image"] = {"validated_image": True}
            with tempfile.TemporaryDirectory(prefix="krafzen-provider-qa-") as directory:
                service = LocalDxfService(output_dir=directory)
                path = Path(await service.convert_to_dxf(uri))
                if not path.is_relative_to(Path(directory)) or not path.is_file():
                    raise RuntimeError("Unexpected raster trace location")
                drawing = ezdxf.readfile(path)
                entities = len(drawing.modelspace())
                audit = drawing.audit()
                report["trace"] = {
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "entities": entities,
                    "audit_errors": len(audit.errors),
                    "audit_fixes": len(audit.fixes),
                    "scale_verified": False,
                }
                report["checks"]["trace"] = {
                    "nonempty_entities": entities > 0,
                    "no_audit_errors": not audit.errors,
                    "no_audit_repairs": not audit.fixes,
                }
        expected_groups = {"text"} if args.mode == "text" else (
            {"image", "trace"} if args.mode == "image" else {"text", "image", "trace"}
        )
        report["passed"] = (
            set(report["checks"]) == expected_groups
            and all(all(values.values()) for values in report["checks"].values())
        )
    except Exception as exc:
        # Provider exceptions can contain response bodies or configuration values.
        # Persist only a failure category, never a raw exception or secret.
        report["error_type"] = type(exc).__name__
        report["passed"] = False
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("text", "image", "both"), default="both")
    parser.add_argument("--allow-provider-spend", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.allow_provider_spend:
        parser.error("Explicit --allow-provider-spend is required; requests may incur charges")
    if args.output.exists():
        parser.error("Choose a new evidence output file")
    try:
        passed = asyncio.run(run(args))
    except Exception as exc:
        # Preconditions failed: no secret or arbitrary exception text.
        args.output.write_text(json.dumps({
            "passed": False, "precondition_failure": type(exc).__name__,
            "engineering_accuracy_verified": False,
        }, indent=2), encoding="utf-8")
        passed = False
    print("Provider acceptance " + ("PASSED" if passed else "FAILED"))
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
