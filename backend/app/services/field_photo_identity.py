"""Validate the identity of stored field photo records before access."""
from hashlib import sha256
import re

MAX_PHOTO_BYTES = 10 * 1024 * 1024


def validate_photo_record(photo, inspection, user_id, bucket, region):
    """Return a storage path and metadata only for a consistent evidence row."""
    if not isinstance(photo, dict) or not isinstance(inspection, dict):
        raise ValueError("Invalid field photo record")
    project_id = str(inspection.get("project_id") or "")
    inspection_id = str(inspection.get("id") or "")
    user_id = str(user_id or "")
    if (not project_id or not inspection_id or not user_id
        or str(photo.get("project_id")) != project_id
        or str(photo.get("inspection_id")) != inspection_id
        or str(photo.get("created_by")) != user_id
        or str(inspection.get("created_by")) != user_id
        or region != "global" or not bucket or photo.get("bucket") != bucket
        or photo.get("mime_type") != "image/jpeg"):
        raise ValueError("Field photo ownership or storage mismatch")
    path = photo.get("path")
    expected = f"{user_id}/{project_id}/field/{inspection_id}/"
    if (not isinstance(path, str) or not path.startswith(expected)
        or not re.fullmatch(r"photo_[0-9a-f]{32}\.jpg", path[len(expected):])):
        raise ValueError("Invalid field photo path")
    meta = photo.get("source_metadata")
    size = photo.get("size_bytes")
    if (not isinstance(meta, dict) or type(size) is not int
        or not 0 < size <= MAX_PHOTO_BYTES
        or type(meta.get("stored_bytes")) is not int
        or meta["stored_bytes"] != size
        or meta.get("malware_scan_completed") is not True
        or meta.get("exif_gps_removed") is not True
        or not isinstance(meta.get("stored_sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", meta["stored_sha256"])):
        raise ValueError("Unverified field photo metadata")
    return path, meta


def validate_photo_bytes(raw, meta):
    """Detect changed or truncated stored content, not authenticate the scene."""
    if (not isinstance(raw, bytes) or len(raw) != meta["stored_bytes"]
        or sha256(raw).hexdigest() != meta["stored_sha256"]):
        raise ValueError("Stored photo identity mismatch")
