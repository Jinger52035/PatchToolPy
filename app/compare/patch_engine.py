import json
import os
import shutil
import tempfile
import zipfile
from datetime import datetime

from .compare_engine import CompareResult, FileStatus


def generate_patch(result: CompareResult, output_path: str) -> str:
    """Generate a .patch file (zip archive) from comparison result.

    The patch contains:
    - manifest.json: lists all changes with metadata
    - files/: directory with added/modified files (from the right side)
    """
    manifest = {
        "version": "1.0",
        "created": datetime.now().isoformat(),
        "source": result.left_root,
        "target": result.right_root,
        "added": [],
        "modified": [],
        "deleted": [],
    }

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for entry in result.entries:
            if entry.status == FileStatus.ADDED:
                manifest["added"].append({
                    "path": entry.rel_path,
                    "size": entry.size_right,
                })
                src = os.path.join(result.right_root, entry.rel_path)
                zf.write(src, f"files/{entry.rel_path}")

            elif entry.status == FileStatus.MODIFIED:
                manifest["modified"].append({
                    "path": entry.rel_path,
                    "size_before": entry.size_left,
                    "size_after": entry.size_right,
                })
                src = os.path.join(result.right_root, entry.rel_path)
                zf.write(src, f"files/{entry.rel_path}")

            elif entry.status == FileStatus.DELETED:
                manifest["deleted"].append({
                    "path": entry.rel_path,
                    "size": entry.size_left,
                })

        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))

    return output_path


def read_patch_manifest(patch_path: str) -> dict:
    """Read the manifest from a .patch file without extracting everything."""
    with zipfile.ZipFile(patch_path, "r") as zf:
        data = zf.read("manifest.json")
        return json.loads(data)


def apply_patch(patch_path: str, target_dir: str) -> dict:
    """Apply a .patch file to a target directory.

    Returns a summary dict with counts of operations performed.
    """
    target_dir = os.path.normpath(target_dir)
    summary = {"added": 0, "modified": 0, "deleted": 0, "errors": []}

    with zipfile.ZipFile(patch_path, "r") as zf:
        manifest = json.loads(zf.read("manifest.json"))

        # Apply additions
        for item in manifest.get("added", []):
            rel_path = item["path"]
            dest = os.path.join(target_dir, rel_path)
            try:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(f"files/{rel_path}") as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                summary["added"] += 1
            except Exception as e:
                summary["errors"].append(f"Add {rel_path}: {e}")

        # Apply modifications
        for item in manifest.get("modified", []):
            rel_path = item["path"]
            dest = os.path.join(target_dir, rel_path)
            try:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(f"files/{rel_path}") as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                summary["modified"] += 1
            except Exception as e:
                summary["errors"].append(f"Modify {rel_path}: {e}")

        # Apply deletions
        for item in manifest.get("deleted", []):
            rel_path = item["path"]
            dest = os.path.join(target_dir, rel_path)
            try:
                if os.path.exists(dest):
                    os.remove(dest)
                    # Remove empty parent dirs
                    parent = os.path.dirname(dest)
                    while parent != target_dir:
                        if os.path.isdir(parent) and not os.listdir(parent):
                            os.rmdir(parent)
                            parent = os.path.dirname(parent)
                        else:
                            break
                summary["deleted"] += 1
            except Exception as e:
                summary["errors"].append(f"Delete {rel_path}: {e}")

    return summary
