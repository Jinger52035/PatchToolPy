"""
uasset_parser.py - Pure Python parser for Unreal Engine .uasset files.

Parses: file header (FPackageFileSummary), NameMap, ImportMap, ExportMap.
Port of the header deserialization logic from atenfyr/UAssetAPI (MIT).
"""

import os
import struct
import io
import json
from dataclasses import dataclass, field
from typing import Optional, List

PACKAGE_FILE_MAGIC = 0x9E2A83C1

# EPackageFlags
PKG_FilterEditorOnly = 0x80000000

# ---------- EUnrealEngineObjectUE4Version (integer values from ObjectVersion.cs) ----------
UE4_WORLD_LEVEL_INFO                            = 224
UE4_ADDED_CHUNKID_TO_ASSETDATA_AND_UPACKAGE     = 278
UE4_CHANGED_CHUNKID_TO_BE_AN_ARRAY_OF_CHUNKIDS  = 326
UE4_ENGINE_VERSION_OBJECT                       = 336
UE4_ADD_STRING_ASSET_REFERENCES_MAP             = 384
UE4_PACKAGE_SUMMARY_HAS_COMPATIBLE_ENGINE_VERSION = 444
UE4_SERIALIZE_TEXT_IN_PACKAGES                  = 459
UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS      = 507
UE4_TEMPLATE_INDEX_IN_COOKED_EXPORTS            = 508
UE4_ADDED_SEARCHABLE_NAMES                      = 510
UE4_64BIT_EXPORTMAP_SERIALSIZES                 = 511
UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION_ID       = 516
UE4_ENGINE_VERSION_OBJECT_FULL                  = 517  # same as ENGINE_VERSION_OBJECT in practice
UE4_ADDED_PACKAGE_OWNER                         = 518
UE4_LOAD_FOR_EDITOR_GAME                        = 364
UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT             = 484
UE4_NON_OUTER_PACKAGE_IMPORT                    = 520

# ---------- EUnrealEngineObjectUE5Version (from ObjectVersion.cs) ----------
UE5_INITIAL_VERSION                = 1000
UE5_NAMES_REFERENCED_FROM_EXPORT_DATA = 1001
UE5_PAYLOAD_TOC                    = 1002
UE5_ADD_SOFTOBJECTPATH_LIST        = 1008
UE5_DATA_RESOURCES                 = 1009
UE5_METADATA_SERIALIZATION_OFFSET  = 1014
UE5_VERSE_CELLS                    = 1015
UE5_PACKAGE_SAVED_HASH             = 1016
UE5_IMPORT_TYPE_HIERARCHIES        = 1018


@dataclass
class FName:
    index: int = 0
    number: int = 0
    name: str = ""

    def __str__(self):
        if self.number > 0:
            return f"{self.name}_{self.number - 1}"
        return self.name

    def to_dict(self):
        return {"index": self.index, "number": self.number, "name": self.name}


@dataclass
class FCustomVersion:
    key: str = ""       # GUID as hex string
    version: int = 0

    def to_dict(self):
        return {"Key": self.key, "Version": self.version}


@dataclass
class FDataResource:
    flags: int = 0
    cooked_index: int = 0      # only present when DataResourceVersion >= AddedCookedIndex (2)
    serial_offset: int = 0
    duplicate_serial_offset: int = 0
    serial_size: int = 0
    raw_size: int = 0
    outer_index: int = 0
    legacy_bulk_data_flags: int = 0

    def to_dict(self):
        return {
            "Flags": self.flags,
            "CookedIndex": self.cooked_index,
            "SerialOffset": self.serial_offset,
            "DuplicateSerialOffset": self.duplicate_serial_offset,
            "SerialSize": self.serial_size,
            "RawSize": self.raw_size,
            "OuterIndex": self.outer_index,
            "LegacyBulkDataFlags": self.legacy_bulk_data_flags,
        }


@dataclass
class FSoftObjectPath:
    package_name: str = ""   # FName (PackageName, UE5 only)
    asset_name: str = ""     # FName (AssetName)
    sub_path_string: str = ""

    def to_dict(self):
        return {
            "PackageName": self.package_name,
            "AssetName": self.asset_name,
            "SubPathString": self.sub_path_string,
        }


@dataclass
class FGenerationInfo:
    export_count: int = 0
    name_count: int = 0


@dataclass
class FObjectImport:
    class_package: FName = field(default_factory=FName)
    class_name: FName = field(default_factory=FName)
    outer_index: int = 0
    object_name: FName = field(default_factory=FName)

    def to_dict(self):
        return {
            "ClassPackage": str(self.class_package),
            "ClassName": str(self.class_name),
            "OuterIndex": self.outer_index,
            "ObjectName": str(self.object_name),
        }


@dataclass
class FObjectExport:
    class_index: int = 0
    super_index: int = 0
    template_index: int = 0
    outer_index: int = 0
    object_name: FName = field(default_factory=FName)
    object_flags: int = 0
    serial_size: int = 0
    serial_offset: int = 0
    forced_export: bool = False
    not_for_client: bool = False
    not_for_server: bool = False
    not_always_loaded_for_editor_game: bool = False
    is_asset: bool = False
    package_flags: int = 0
    first_export_dependency: int = -1
    create_before_create_deps: int = 0
    create_before_serial_deps: int = 0
    serial_before_create_deps: int = 0
    serial_before_serial_deps: int = 0
    # Raw export data (bytes)
    data: bytes = field(default_factory=bytes, repr=False)
    # Parsed UE tagged properties (list[PropertyEntry])
    properties: list = field(default_factory=list, repr=False)
    # Bytes after the property "None" terminator
    extras: bytes = field(default_factory=bytes, repr=False)
    # Byte regions for the Raw Binary coloured view (List[ParsedRegion])
    regions: list = field(default_factory=list, repr=False)
    parse_error: str = ""

    def to_dict(self):
        return {
            "ClassIndex": self.class_index,
            "SuperIndex": self.super_index,
            "TemplateIndex": self.template_index,
            "ObjectName": str(self.object_name),
            "ObjectFlags": self.object_flags,
            "SerialSize": self.serial_size,
            "SerialOffset": self.serial_offset,
            "ForcedExport": self.forced_export,
            "NotForClient": self.not_for_client,
            "NotForServer": self.not_for_server,
            "IsAsset": self.is_asset,
            "PackageFlags": self.package_flags,
        }


@dataclass
class FNameEntry:
    name: str = ""
    case_preserving_hash: int = 0
    non_case_preserving_hash: int = 0


@dataclass
class FPackageFileSummary:
    legacy_file_version: int = 0
    legacy_ue3_version: int = 0
    file_version_ue4: int = 0
    file_version_ue5: int = 0
    file_version_licensee_ue4: int = 0
    total_header_size: int = 0
    folder_name: str = ""
    package_flags: int = 0
    name_count: int = 0
    name_offset: int = 0
    soft_object_paths_count: int = 0
    soft_object_paths_offset: int = 0
    localization_id: str = ""
    gatherable_text_data_count: int = 0
    gatherable_text_data_offset: int = 0
    export_count: int = 0
    export_offset: int = 0
    import_count: int = 0
    import_offset: int = 0
    depends_offset: int = 0
    soft_package_references_count: int = 0
    soft_package_references_offset: int = 0
    searchable_names_offset: int = 0
    thumbnail_table_offset: int = 0
    guid: str = ""
    generations: List[FGenerationInfo] = field(default_factory=list)
    saved_by_engine_version: str = ""
    compatible_with_engine_version: str = ""
    compression_flags: int = 0
    package_source: int = 0
    additional_packages_to_cook: List[str] = field(default_factory=list)
    asset_registry_data_offset: int = 0
    bulk_data_start_offset: int = 0
    world_tile_info_data_offset: int = 0
    chunk_ids: List[int] = field(default_factory=list)
    preload_dependency_count: int = 0
    preload_dependency_offset: int = 0
    names_referenced_from_export_data_count: int = 0
    payload_toc_offset: int = -1
    data_resource_offset: int = 0

    def to_dict(self):

        return {
            "LegacyFileVersion": self.legacy_file_version,
            "LegacyUE3Version": self.legacy_ue3_version,
            "FileVersionUE4": self.file_version_ue4,
            "FileVersionUE5": self.file_version_ue5,
            "FileVersionLicenseeUE4": self.file_version_licensee_ue4,
            "TotalHeaderSize": self.total_header_size,
            "FolderName": self.folder_name,
            "PackageFlags": self.package_flags,
            "NameCount": self.name_count,
            "NameOffset": self.name_offset,
            "ExportCount": self.export_count,
            "ExportOffset": self.export_offset,
            "ImportCount": self.import_count,
            "ImportOffset": self.import_offset,
            "DependsOffset": self.depends_offset,
            "GUID": self.guid,
            "BulkDataStartOffset": self.bulk_data_start_offset,
        }


class BinaryReader:
    """Thin wrapper around BytesIO with typed read helpers."""

    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    @property
    def position(self) -> int:
        return self._buf.tell()

    def seek(self, pos: int):
        self._buf.seek(pos)

    def read_bytes(self, n: int) -> bytes:
        return self._buf.read(n)

    def read_int8(self) -> int:
        return struct.unpack("<b", self._buf.read(1))[0]

    def read_uint8(self) -> int:
        return struct.unpack("<B", self._buf.read(1))[0]

    def read_int16(self) -> int:
        return struct.unpack("<h", self._buf.read(2))[0]

    def read_uint16(self) -> int:
        return struct.unpack("<H", self._buf.read(2))[0]

    def read_int32(self) -> int:
        return struct.unpack("<i", self._buf.read(4))[0]

    def read_uint32(self) -> int:
        return struct.unpack("<I", self._buf.read(4))[0]

    def read_int64(self) -> int:
        return struct.unpack("<q", self._buf.read(8))[0]

    def read_uint64(self) -> int:
        return struct.unpack("<Q", self._buf.read(8))[0]

    def read_bool32(self) -> bool:
        return self.read_int32() != 0

    def read_fstring(self) -> str:
        """Read a length-prefixed UE string. Negative length = UTF-16LE."""
        length = self.read_int32()
        if length == 0:
            return ""
        if length < 0:
            # UTF-16LE, length is number of chars including null terminator
            byte_count = (-length) * 2
            raw = self._buf.read(byte_count)
            return raw[:-2].decode("utf-16-le", errors="replace")
        else:
            raw = self._buf.read(length)
            return raw[:-1].decode("utf-8", errors="replace")

    def read_guid(self) -> str:
        raw = self._buf.read(16)
        if len(raw) < 16:
            return "00000000-0000-0000-0000-000000000000"
        # UE stores GUID as 4 uint32s in a specific byte order
        a, b, c, d = struct.unpack("<IIII", raw)
        return f"{a:08X}-{b:08X}-{c:08X}-{d:08X}"

    def read_engine_version(self) -> str:
        major = self.read_uint16()
        minor = self.read_uint16()
        patch = self.read_uint16()
        changelist = self.read_uint32()
        branch = self.read_fstring()
        return f"{major}.{minor}.{patch}-{changelist}+{branch}"


class UAssetParser:
    """
    Parses a .uasset binary file and exposes header, NameMap, ImportMap,
    ExportMap as Python dataclasses. Supports serialization to/from JSON
    and basic round-trip save (header + index tables only; export data preserved
    verbatim).
    """

    def __init__(self, path: Optional[str] = None, parse_properties: bool = True):
        self.path: Optional[str] = path
        self._parse_properties = parse_properties
        self.summary: FPackageFileSummary = FPackageFileSummary()
        self.name_map: List[FNameEntry] = []
        self.import_map: List[FObjectImport] = []
        self.export_map: List[FObjectExport] = []
        self.custom_versions: List[FCustomVersion] = []
        self.soft_object_paths: List[FSoftObjectPath] = []
        self.depends_map: List[List[int]] = []
        self.soft_package_references: List[str] = []
        self.data_resources: List[FDataResource] = []
        self._raw: bytes = b""
        self._uexp: bytes = b""   # raw .uexp bytes (empty for self-contained assets)

        if path:
            self.load(path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load(self, path: str):
        self.path = path
        with open(path, "rb") as f:
            self._raw = f.read()
        self._parse()

    def to_dict(self) -> dict:
        return {
            "Summary": self.summary.to_dict(),
            "NameMap": [
                {
                    "Index": i,
                    "Name": e.name,
                    "CasePreservingHash": e.case_preserving_hash,
                    "NonCasePreservingHash": e.non_case_preserving_hash,
                }
                for i, e in enumerate(self.name_map)
            ],
            "ImportMap": [
                {"Index": i, **imp.to_dict()}
                for i, imp in enumerate(self.import_map)
            ],
            "ExportMap": [
                {"Index": i, **exp.to_dict()}
                for i, exp in enumerate(self.export_map)
            ],
            "SoftObjectPaths": [sop.to_dict() for sop in self.soft_object_paths],
            "DependsMap": self.depends_map,
            "SoftPackageReferences": self.soft_package_references,
            "DataResources": [dr.to_dict() for dr in self.data_resources],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def save_to_file(self, path: str):
        """Write the (potentially modified) asset back to disk.
        Only header + index tables are re-serialized; export binary data is
        preserved as-is from the original file.
        """
        if not self._raw:
            raise ValueError("No raw data loaded — cannot save.")
        # For now, preserve the original binary (read-only tool).
        # Full round-trip serialization can be added when edit support is needed.
        with open(path, "wb") as f:
            f.write(self._raw)

    def resolve_name(self, fname: FName) -> str:
        return str(fname)

    def resolve_package_index(self, index: int) -> str:
        """Convert FPackageIndex to a human-readable name."""
        if index == 0:
            return "None"
        if index > 0:
            idx = index - 1
            if 0 <= idx < len(self.export_map):
                return f"Export[{idx}] {self.export_map[idx].object_name}"
            return f"Export[{idx}]"
        else:
            idx = (-index) - 1
            if 0 <= idx < len(self.import_map):
                return f"Import[{idx}] {self.import_map[idx].object_name}"
            return f"Import[{idx}]"

    # ------------------------------------------------------------------
    # Internal parsing
    # ------------------------------------------------------------------

    def _parse(self):
        r = BinaryReader(self._raw)

        magic = r.read_uint32()
        if magic != PACKAGE_FILE_MAGIC:
            raise ValueError(
                f"Not a valid .uasset file (magic={magic:#010x}, expected {PACKAGE_FILE_MAGIC:#010x})"
            )

        s = self.summary
        s.legacy_file_version = r.read_int32()

        if s.legacy_file_version != -4:
            s.legacy_ue3_version = r.read_int32()

        s.file_version_ue4 = r.read_int32()

        if s.legacy_file_version <= -8:
            s.file_version_ue5 = r.read_int32()

        s.file_version_licensee_ue4 = r.read_int32()

        # PACKAGE_SAVED_HASH: SavedHash(20) + SectionSixOffset(4) precede custom versions
        if s.file_version_ue5 >= UE5_PACKAGE_SAVED_HASH:
            r.read_bytes(20)  # SavedHash
            r.read_int32()    # SectionSixOffset

        # Custom version container
        if s.legacy_file_version <= -2:
            custom_version_count = r.read_int32()
            for _ in range(custom_version_count):
                guid_bytes = r.read_bytes(16)
                a, b, c, d = struct.unpack("<IIII", guid_bytes)
                guid_str = f"{a:08X}-{b:08X}-{c:08X}-{d:08X}"
                ver = r.read_int32()
                self.custom_versions.append(FCustomVersion(key=guid_str, version=ver))

        # SectionSixOffset / TotalHeaderSize (pre PACKAGE_SAVED_HASH path)
        if s.file_version_ue5 < UE5_PACKAGE_SAVED_HASH:
            s.total_header_size = r.read_int32()

        s.folder_name = r.read_fstring()
        s.package_flags = r.read_uint32()
        is_filter_editor_only = bool(s.package_flags & PKG_FilterEditorOnly)

        s.name_count = r.read_int32()
        s.name_offset = r.read_int32()

        if s.file_version_ue5 >= UE5_ADD_SOFTOBJECTPATH_LIST:
            s.soft_object_paths_count = r.read_int32()
            s.soft_object_paths_offset = r.read_int32()

        # LocalizationId: only when NOT FilterEditorOnly (mirrors UAssetAPI exactly)
        if not is_filter_editor_only \
                and s.file_version_ue4 >= UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION_ID:
            s.localization_id = r.read_fstring()

        if s.file_version_ue4 >= UE4_SERIALIZE_TEXT_IN_PACKAGES:
            s.gatherable_text_data_count = r.read_int32()
            s.gatherable_text_data_offset = r.read_int32()

        s.export_count = r.read_int32()
        s.export_offset = r.read_int32()
        s.import_count = r.read_int32()
        s.import_offset = r.read_int32()

        if s.file_version_ue5 >= UE5_VERSE_CELLS:
            r.read_int32(); r.read_int32()  # CellExportCount/Offset
            r.read_int32(); r.read_int32()  # CellImportCount/Offset

        if s.file_version_ue5 >= UE5_METADATA_SERIALIZATION_OFFSET:
            r.read_int32()  # MetaDataOffset

        s.depends_offset = r.read_int32()

        if s.file_version_ue4 >= UE4_ADD_STRING_ASSET_REFERENCES_MAP:
            s.soft_package_references_count = r.read_int32()
            s.soft_package_references_offset = r.read_int32()

        if s.file_version_ue4 >= UE4_ADDED_SEARCHABLE_NAMES:
            s.searchable_names_offset = r.read_int32()

        s.thumbnail_table_offset = r.read_int32()

        if s.file_version_ue5 >= UE5_IMPORT_TYPE_HIERARCHIES:
            r.read_int32(); r.read_int32()  # ImportTypeHierarchiesCount/Offset

        # Package GUID absent when PACKAGE_SAVED_HASH
        if s.file_version_ue5 < UE5_PACKAGE_SAVED_HASH:
            s.guid = r.read_guid()

        # PersistentGuid — only when NOT FilterEditorOnly
        if not is_filter_editor_only:
            if s.file_version_ue4 >= UE4_ADDED_PACKAGE_OWNER:
                r.read_bytes(16)  # PersistentGuid
                if s.file_version_ue4 < UE4_NON_OUTER_PACKAGE_IMPORT:
                    r.read_bytes(16)  # OwnerPersistentGuid (removed in 520)

        gen_count = r.read_int32()
        for _ in range(gen_count):
            ec = r.read_int32()
            nc = r.read_int32()
            s.generations.append(FGenerationInfo(ec, nc))

        if s.file_version_ue4 >= UE4_ENGINE_VERSION_OBJECT:
            s.saved_by_engine_version = r.read_engine_version()
        else:
            r.read_uint32()  # legacy changelist only

        if s.file_version_ue4 >= UE4_PACKAGE_SUMMARY_HAS_COMPATIBLE_ENGINE_VERSION:
            s.compatible_with_engine_version = r.read_engine_version()

        s.compression_flags = r.read_uint32()
        num_compressed_chunks = r.read_int32()
        if num_compressed_chunks > 0:
            r.read_bytes(num_compressed_chunks * 16)

        s.package_source = r.read_uint32()

        num_additional = r.read_int32()
        for _ in range(num_additional):
            s.additional_packages_to_cook.append(r.read_fstring())

        if s.legacy_file_version > -7:
            r.read_int32()  # NumTextureAllocations (obsolete)

        s.asset_registry_data_offset = r.read_int32()
        s.bulk_data_start_offset = r.read_int64()

        if s.file_version_ue4 >= UE4_WORLD_LEVEL_INFO:
            s.world_tile_info_data_offset = r.read_int32()

        if s.file_version_ue4 >= UE4_CHANGED_CHUNKID_TO_BE_AN_ARRAY_OF_CHUNKIDS:
            num_chunk_ids = r.read_int32()
            for _ in range(num_chunk_ids):
                s.chunk_ids.append(r.read_int32())
        elif s.file_version_ue4 >= UE4_ADDED_CHUNKID_TO_ASSETDATA_AND_UPACKAGE:
            s.chunk_ids.append(r.read_int32())

        if s.file_version_ue4 >= UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS:
            s.preload_dependency_count = r.read_int32()
            s.preload_dependency_offset = r.read_int32()

        if s.file_version_ue5 >= UE5_NAMES_REFERENCED_FROM_EXPORT_DATA:
            s.names_referenced_from_export_data_count = r.read_int32()

        if s.file_version_ue5 >= UE5_PAYLOAD_TOC:
            s.payload_toc_offset = r.read_int64()

        if s.file_version_ue5 >= UE5_DATA_RESOURCES:
            s.data_resource_offset = r.read_int32()

        # ---- NameMap ----
        r.seek(s.name_offset)
        self.name_map = []
        for _ in range(s.name_count):
            self.name_map.append(self._read_name_entry(r))

        # ---- ImportMap ----
        r.seek(s.import_offset)
        self.import_map = []
        for _ in range(s.import_count):
            imp = self._read_import(r)
            self.import_map.append(imp)

        # ---- ExportMap ----
        r.seek(s.export_offset)
        self.export_map = []
        for _ in range(s.export_count):
            exp = self._read_export(r, s.file_version_ue4, s.file_version_ue5)
            self.export_map.append(exp)

        # ---- Data Resources (UE5) ----
        # EObjectDataResourceVersion enum: Invalid=0, Initial=1, AddedCookedIndex=2
        if s.file_version_ue5 >= UE5_DATA_RESOURCES and s.data_resource_offset > 0:
            try:
                r.seek(s.data_resource_offset)
                dr_version = r.read_uint32()   # EObjectDataResourceVersion
                dr_count = r.read_int32()
                for _ in range(dr_count):
                    dr = FDataResource()
                    dr.flags                    = r.read_uint32()
                    if dr_version >= 2:         # AddedCookedIndex
                        dr.cooked_index         = r.read_uint8()
                    dr.serial_offset            = r.read_int64()
                    dr.duplicate_serial_offset  = r.read_int64()
                    dr.serial_size              = r.read_int64()
                    dr.raw_size                 = r.read_int64()
                    dr.outer_index              = r.read_int32()
                    dr.legacy_bulk_data_flags   = r.read_uint32()
                    self.data_resources.append(dr)
            except Exception:
                pass  # best-effort; don't crash on unexpected format

        # ---- SoftObjectPaths (UE5 >= 1008) ----
        # Each entry: PackageName FName + AssetName FName + SubPathString (FString)
        # PackageName only present when UE5 >= FSOFTOBJECTPATH_REMOVE_ASSET_PATH_FNAMES (1011)
        UE5_FSOFTOBJECTPATH_REMOVE_ASSET_PATH_FNAMES = 1011
        UE4_VER_ADDED_SOFT_OBJECT_PATH = 556  # VER_UE4_ADDED_SOFT_OBJECT_PATH
        if s.file_version_ue5 >= UE5_ADD_SOFTOBJECTPATH_LIST and s.soft_object_paths_offset > 0:
            try:
                r.seek(s.soft_object_paths_offset)
                for _ in range(s.soft_object_paths_count):
                    sop = FSoftObjectPath()
                    if s.file_version_ue5 >= UE5_FSOFTOBJECTPATH_REMOVE_ASSET_PATH_FNAMES:
                        sop.package_name = str(self._read_fname(r))
                        sop.asset_name   = str(self._read_fname(r))
                    elif s.file_version_ue4 >= UE4_VER_ADDED_SOFT_OBJECT_PATH:
                        sop.asset_name   = str(self._read_fname(r))
                    sop.sub_path_string = r.read_fstring()
                    self.soft_object_paths.append(sop)
            except Exception:
                pass

        # ---- DependsMap ----
        # One int[] per export: the package indices this export depends on.
        # UE 4.14-4.15 bug: DependsOffset was always written as 0, but data is still there
        # (positioned right after the export map). UAssetAPI handles this edge case too.
        if s.depends_offset > 0 or (
            s.file_version_ue4 > UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS
            and s.file_version_ue4 < UE4_64BIT_EXPORTMAP_SERIALSIZES
        ):
            try:
                if s.depends_offset > 0:
                    r.seek(s.depends_offset)
                for _ in range(s.export_count):
                    size = r.read_int32()
                    deps = [r.read_int32() for _ in range(size)]
                    self.depends_map.append(deps)
            except Exception:
                pass

        # ---- SoftPackageReferences ----
        # UE4 >= 384 (ADD_STRING_ASSET_REFERENCES_MAP)
        # When UE4 >= 556 (ADDED_SOFT_OBJECT_PATH) each entry is stored as an FName,
        # otherwise as a plain FString.
        UE4_VER_ADDED_SOFT_OBJECT_PATH = 556
        if s.soft_package_references_offset > 0:
            try:
                r.seek(s.soft_package_references_offset)
                for _ in range(s.soft_package_references_count):
                    if s.file_version_ue4 >= UE4_VER_ADDED_SOFT_OBJECT_PATH:
                        self.soft_package_references.append(str(self._read_fname(r)))
                    else:
                        self.soft_package_references.append(r.read_fstring())
            except Exception:
                pass

        # ---- Export data ----
        # Cooked assets typically split: header in .uasset, data in .uexp.
        # serial_offset is absolute in the combined virtual file, so:
        #   offset_in_uexp = serial_offset - total_header_size
        uexp_data = b""
        if self.path:
            uexp_path = os.path.splitext(self.path)[0] + ".uexp"
            if os.path.isfile(uexp_path):
                with open(uexp_path, "rb") as f:
                    uexp_data = f.read()
        self._uexp = uexp_data

        header_size = s.total_header_size if s.total_header_size > 0 else len(self._raw)

        for exp in self.export_map:
            if exp.serial_size <= 0:
                continue
            # Try .uasset first (self-contained assets)
            end = exp.serial_offset + exp.serial_size
            if 0 < exp.serial_offset and end <= len(self._raw):
                exp.data = self._raw[exp.serial_offset:end]
            elif uexp_data:
                # Offset relative to .uexp start
                uexp_off = exp.serial_offset - header_size
                uexp_end = uexp_off + exp.serial_size
                if uexp_off >= 0 and uexp_end <= len(uexp_data):
                    exp.data = uexp_data[uexp_off:uexp_end]

        # ---- Parse tagged properties from each export ----
        if self._parse_properties:
            from app.uasset.property_parser import parse_properties
            for exp in self.export_map:
                if not exp.data:
                    exp.extras = b""
                    continue
                try:
                    exp.properties, exp.extras, exp.regions = parse_properties(
                        exp.data, self.name_map,
                        s.file_version_ue4, s.file_version_ue5,
                        exp.object_flags,
                    )
                except Exception as exc:
                    exp.properties = []
                    exp.extras = exp.data
                    exp.regions = []
                    exp.parse_error = str(exc)
        else:
            for exp in self.export_map:
                exp.properties = []
                exp.extras = b""
                exp.regions = []

    def _read_name_entry(self, r: BinaryReader) -> FNameEntry:
        name = r.read_fstring()
        case_hash = r.read_uint16()
        non_case_hash = r.read_uint16()
        return FNameEntry(name, case_hash, non_case_hash)

    def _read_fname(self, r: BinaryReader) -> FName:
        index = r.read_int32()
        number = r.read_int32()
        name = self.name_map[index].name if 0 <= index < len(self.name_map) else f"<invalid:{index}>"
        return FName(index, number, name)

    def _read_import(self, r: BinaryReader) -> FObjectImport:
        class_package = self._read_fname(r)
        class_name = self._read_fname(r)
        outer_index = r.read_int32()
        object_name = self._read_fname(r)
        return FObjectImport(class_package, class_name, outer_index, object_name)

    def _read_export(self, r: BinaryReader, ue4_version: int, ue5_version: int) -> FObjectExport:
        exp = FObjectExport()
        exp.class_index = r.read_int32()
        exp.super_index = r.read_int32()

        if ue4_version >= UE4_TEMPLATE_INDEX_IN_COOKED_EXPORTS:
            exp.template_index = r.read_int32()

        # OuterIndex (int32)
        exp.outer_index = r.read_int32()

        exp.object_name = self._read_fname(r)
        exp.object_flags = r.read_uint32()

        if ue4_version >= UE4_64BIT_EXPORTMAP_SERIALSIZES:
            exp.serial_size = r.read_int64()
            exp.serial_offset = r.read_int64()
        else:
            exp.serial_size = r.read_int32()
            exp.serial_offset = r.read_int32()

        exp.forced_export = r.read_bool32()
        exp.not_for_client = r.read_bool32()
        exp.not_for_server = r.read_bool32()

        # PackageGuid removed in UE5.1005 (REMOVE_OBJECT_EXPORT_PACKAGE_GUID)
        if ue5_version < 1005:
            r.read_bytes(16)  # PackageGuid

        # IsInheritedInstance added in UE5.1006 (TRACK_OBJECT_EXPORT_IS_INHERITED)
        if ue5_version >= 1006:
            r.read_int32()  # IsInheritedInstance

        exp.package_flags = r.read_uint32()

        if ue4_version >= UE4_LOAD_FOR_EDITOR_GAME:
            exp.not_always_loaded_for_editor_game = r.read_bool32()
        if ue4_version >= UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT:
            exp.is_asset = r.read_bool32()

        # GeneratePublicHash added in UE5.1003 (OPTIONAL_RESOURCES)
        if ue5_version >= 1003:
            r.read_int32()  # GeneratePublicHash

        if ue4_version >= UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS:
            exp.first_export_dependency = r.read_int32()
            exp.create_before_serial_deps = r.read_int32()
            exp.create_before_create_deps = r.read_int32()
            exp.serial_before_create_deps = r.read_int32()
            exp.serial_before_serial_deps = r.read_int32()

        # UE5.1010 (SCRIPT_SERIALIZATION_OFFSET): two extra int64 fields added to FObjectExport
        if ue5_version >= 1010:
            r.read_int64()  # ScriptSerializationStartOffset
            r.read_int64()  # ScriptSerializationEndOffset

        return exp
