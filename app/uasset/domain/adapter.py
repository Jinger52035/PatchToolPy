"""Adapters from the legacy parser objects to the public domain protocol."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import (
    AssetDocument,
    AssetPart,
    AssetPartKind,
    ExportDocument,
    ParseIssue,
    ParseIssueKind,
    PropertyNode,
    RawRegion,
)


def _part_kind(path: str) -> AssetPartKind:
    suffix = Path(path).suffix.lower()
    return {
        ".uexp": AssetPartKind.UEXP,
        ".ubulk": AssetPartKind.UBULK,
        ".uptnl": AssetPartKind.UPTNL,
    }.get(suffix, AssetPartKind.PRIMARY)


def _property_node(value: Any, path: str = "") -> PropertyNode:
    name = str(getattr(value, "name", ""))
    children = tuple(
        _property_node(child, f"{path}/{name}" if path else name)
        for child in (getattr(value, "children", None) or [])
    )
    return PropertyNode(
        name=name,
        value=getattr(value, "value", value),
        property_type=str(getattr(value, "prop_type", getattr(value, "property_type", ""))),
        array_index=int(getattr(value, "array_index", 0) or 0),
        path=path or name,
        offset=getattr(value, "serial_offset", getattr(value, "offset", None)),
        size=None,
        children=children,
    )


def _regions(export: Any, part: AssetPartKind) -> tuple[RawRegion, ...]:
    result = []
    for region in getattr(export, "regions", ()) or ():
        start = int(getattr(region, "start", 0))
        length = int(getattr(region, "length", 0))
        result.append(RawRegion(
            part=part,
            start=start,
            end=start + length,
            section=str(getattr(region, "kind", "unknown")),
            key=str(getattr(region, "name", "")),
        ))
    return tuple(result)


def from_legacy_parser(parser: Any) -> AssetDocument:
    """Convert a legacy ``UAssetParser`` instance without exposing it to UI."""

    path = str(parser.path or "")
    primary = Path(path)
    parts = []
    if path:
        parts.append(AssetPart(path, AssetPartKind.PRIMARY, len(getattr(parser, "_raw", b""))))
    if getattr(parser, "_uexp", b""):
        parts.append(AssetPart(str(primary.with_suffix(".uexp")), AssetPartKind.UEXP, len(parser._uexp)))

    export_part = AssetPartKind.UEXP if getattr(parser, "_uexp", b"") else AssetPartKind.PRIMARY
    issues: list[ParseIssue] = []
    exports: list[ExportDocument] = []
    for index, export in enumerate(getattr(parser, "export_map", ())):
        export_error = getattr(export, "parse_error", "")
        if export_error:
            issues.append(ParseIssue(export_error, ParseIssueKind.ERROR, path, "Export", index))
        exports.append(
            ExportDocument(
                index=index,
                object_name=str(getattr(export, "object_name", "")),
                outer_index=int(getattr(export, "outer_index", 0)),
                serial_offset=int(getattr(export, "serial_offset", 0)),
                serial_size=int(getattr(export, "serial_size", 0)),
                properties=tuple(_property_node(prop) for prop in (getattr(export, "properties", ()) or ())),
                extras=bytes(getattr(export, "extras", b"") or b""),
                regions=_regions(export, export_part),
                raw_data=bytes(getattr(export, "data", b"") or b""),
            )
        )

    all_regions = tuple(region for export in exports for region in export.regions)
    return AssetDocument(
        path=path,
        parts=tuple(parts),
        regions=all_regions,
        summary=getattr(parser.summary, "to_dict", lambda: {})(),
        names=tuple(getattr(parser, "name_map", ()) or ()),
        imports=tuple(getattr(parser, "import_map", ()) or ()),
        exports=tuple(exports),
        soft_object_paths=tuple(getattr(parser, "soft_object_paths", ()) or ()),
        depends_map=tuple(getattr(parser, "depends_map", ()) or ()),
        soft_package_references=tuple(getattr(parser, "soft_package_references", ()) or ()),
        data_resources=tuple(getattr(parser, "data_resources", ()) or ()),
        custom_versions=tuple(getattr(parser, "custom_versions", ()) or ()),
        issues=tuple(issues),
        backend="unknown",
    )


__all__ = ["from_legacy_parser"]
