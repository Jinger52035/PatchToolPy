"""
gui/property_parser.py

Parses the UE tagged-property stream inside a NormalExport.
Supports both the old format (pre-UE5.1012) and the new
PROPERTY_TAG_COMPLETE_TYPE_NAME format (UE5.1012+).

Key UE5 version thresholds:
  DATA_RESOURCES                              = 1009
  PROPERTY_TAG_EXTENSION_AND_OVERRIDABLE_SER  = 1011
  PROPERTY_TAG_COMPLETE_TYPE_NAME             = 1012
  ASSETREGISTRY_PACKAGEBUILDDEPENDENCIES      = 1013

Key UE4 version thresholds:
  STRUCT_GUID_IN_PROPERTY_TAG                 = 365
  ARRAY_PROPERTY_INNER_TAGS                   = 282
  PROPERTY_GUID_IN_PROPERTY_TAG               = 482
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import List, Tuple

# ── UE5 version constants ────────────────────────────────────────────
UE5_DATA_RESOURCES            = 1009
UE5_TAG_EXTENSION             = 1011   # PROPERTY_TAG_EXTENSION_AND_OVERRIDABLE_SERIALIZATION
UE5_TAG_COMPLETE              = 1012   # PROPERTY_TAG_COMPLETE_TYPE_NAME
UE5_ASSETREGISTRY_PKGBUILD    = 1013

# ── UE4 version constants ────────────────────────────────────────────
UE4_STRUCT_GUID               = 365
UE4_ARRAY_INNER               = 282
UE4_PROPERTY_GUID             = 482

# ── EObjectFlags ─────────────────────────────────────────────────────
RF_ClassDefaultObject         = 0x00000010

# ── EPropertyTagFlags (new format, 1 byte) ──────────────────────────
PTF_HAS_ARRAY_INDEX           = 0x01
PTF_HAS_PROPERTY_GUID         = 0x02
PTF_HAS_EXTENSIONS            = 0x04
PTF_BOOL_TRUE                 = 0x10

# ── EPropertyTagExtension ────────────────────────────────────────────
PTE_OVERRIDABLE_INFORMATION   = 0x02

# ── EClassSerializationControlExtension ─────────────────────────────
CSC_OVERRIDABLE_SERIALIZATION = 0x02


@dataclass
class PropertyEntry:
    name:         str = ""
    prop_type:    str = ""
    variant:      str = ""
    value:        str = ""
    value2:       str = ""
    value3:       str = ""
    value4:       str = ""
    value5:       str = ""
    array_index:  int = 0
    serial_offset: int = 0
    is_zero:      bool = False
    depth:        int = 0          # nesting depth (0 = top-level)
    children:     "list[PropertyEntry]" = field(default_factory=list)


@dataclass
class ParsedRegion:
    """Byte range within exp.data, used for the Raw Binary coloured view."""
    name:   str   # display label, e.g. "Speed", "None", "ObjectGuid"
    start:  int   # byte offset relative to start of exp.data
    length: int   # number of bytes
    kind:   str   # "preheader" | "property" | "none" | "objectguid" | "extras"


# ── Mini binary reader ───────────────────────────────────────────────

class _R:
    def __init__(self, data: bytes, offset: int = 0):
        self._d = data
        self._p = offset

    @property
    def pos(self) -> int:
        return self._p

    def remaining(self) -> int:
        return len(self._d) - self._p

    def read(self, n: int) -> bytes:
        chunk = self._d[self._p: self._p + n]
        if len(chunk) < n:
            raise EOFError(f"need {n} at {self._p}, have {len(chunk)}")
        self._p += n
        return chunk

    def u8(self)  -> int: return struct.unpack_from("<B", self.read(1))[0]
    def i8(self)  -> int: return struct.unpack_from("<b", self.read(1))[0]
    def u16(self) -> int: return struct.unpack_from("<H", self.read(2))[0]
    def i16(self) -> int: return struct.unpack_from("<h", self.read(2))[0]
    def u32(self) -> int: return struct.unpack_from("<I", self.read(4))[0]
    def i32(self) -> int: return struct.unpack_from("<i", self.read(4))[0]
    def u64(self) -> int: return struct.unpack_from("<Q", self.read(8))[0]
    def i64(self) -> int: return struct.unpack_from("<q", self.read(8))[0]
    def f32(self) -> float: return struct.unpack_from("<f", self.read(4))[0]
    def f64(self) -> float: return struct.unpack_from("<d", self.read(8))[0]

    def fstring(self) -> str:
        n = self.i32()
        if n == 0:
            return ""
        if n < 0:
            raw = self.read((-n) * 2)
            return raw[:-2].decode("utf-16-le", errors="replace")
        raw = self.read(n)
        return raw[:-1].decode("utf-8", errors="replace")

    def fname(self, name_map: list) -> str:
        idx = self.i32()
        num = self.i32()
        if 0 <= idx < len(name_map):
            base = name_map[idx].name
            return f"{base}_{num - 1}" if num > 0 else base
        return f"<idx:{idx}>"

    def guid_str(self) -> str:
        a, b, c, d = struct.unpack_from("<IIII", self.read(16))
        return f"{a:08X}-{b:08X}-{c:08X}-{d:08X}"


# ── FPropertyTypeName (new format) ──────────────────────────────────

def _read_type_name(r: _R, name_map: list) -> list[str]:
    """
    Read FPropertyTypeName tree.  Returns flat list of node names.
    nodes[0] = type name, nodes[1..] = parameters (inner types).
    """
    nodes: list[str] = []
    total = 1
    i = 0
    while i < total:
        name = r.fname(name_map)
        inner_count = r.i32()
        nodes.append(name)
        total += inner_count
        i += 1
    return nodes


# ── Public entry point ───────────────────────────────────────────────

def parse_properties(
    data:         bytes,
    name_map:     list,
    ue4_ver:      int,
    ue5_ver:      int,
    object_flags: int = 0,
) -> Tuple[List[PropertyEntry], bytes, List[ParsedRegion]]:
    """
    Parse the tagged-property stream that starts *data*.
    Returns (properties, extras, regions).
    regions is a list of ParsedRegion describing each byte range for the
    Raw Binary coloured view.
    """
    r = _R(data)
    props: List[PropertyEntry] = []
    regions: List[ParsedRegion] = []
    use_new_format = ue5_ver >= UE5_TAG_COMPLETE

    try:
        from app.uasset.app_log import log as _log
        _log("prop-parse", f"start: len={len(data)}  ue4={ue4_ver}  ue5={ue5_ver}  use_new={use_new_format}")
    except Exception:
        pass

    try:
        # ── NormalExport pre-property header ────────────────────────
        is_cdo = bool(object_flags & RF_ClassDefaultObject)
        if UE5_DATA_RESOURCES < ue5_ver < UE5_ASSETREGISTRY_PKGBUILD and not is_cdo:
            dummy = r.i32()
            if dummy != 0:
                r._p -= 4  # seek back

        # SerializationControl byte (ue5 >= 1011)
        if ue5_ver >= UE5_TAG_EXTENSION:
            sc = r.u8()
            if sc & CSC_OVERRIDABLE_SERIALIZATION:
                r.u8()  # Operation byte

        pre_end = r.pos
        if pre_end > 0:
            regions.append(ParsedRegion("PreHeader", 0, pre_end, "preheader"))

        # ── Property loop ────────────────────────────────────────────
        prop_index = 0
        while r.remaining() >= 8:
            tag_start = r.pos

            name = r.fname(name_map)
            if name in ("None", ""):
                # None terminator: the 8 bytes just consumed
                regions.append(ParsedRegion("None", tag_start, r.pos - tag_start, "none"))
                break

            if use_new_format:
                entry = _read_new_tag(r, name, tag_start, name_map, ue5_ver)
            else:
                entry = _read_old_tag(r, name, tag_start, name_map, ue4_ver, ue5_ver)

            props.append(entry)
            regions.append(ParsedRegion(
                name, tag_start, r.pos - tag_start,
                "property",
            ))
            prop_index += 1

        # ── ObjectGuid (NormalExport::Serialize, non-CDO) ─────────────
        if not is_cdo and r.remaining() >= 4:
            guid_start = r.pos
            has_guid = r.i32()
            if has_guid and r.remaining() >= 16:
                r.read(16)
            regions.append(ParsedRegion("ObjectGuid", guid_start, r.pos - guid_start, "objectguid"))

    except (EOFError, struct.error, IndexError) as _exc:
        try:
            from app.uasset.app_log import log as _log
            _log("prop-parse", f"exception at pos={r.pos}: {type(_exc).__name__}: {_exc}")
        except Exception:
            pass

    # Extras region
    extras_start = r.pos
    try:
        from app.uasset.app_log import log as _log
        _log("prop-parse", f"done: pos={r.pos}  len={len(data)}  props={len(props)}  regions={len(regions)}")
    except Exception:
        pass
    if extras_start < len(data):
        regions.append(ParsedRegion("Extras", extras_start, len(data) - extras_start, "extras"))

    return props, data[r.pos:], regions


# ── Old format (pre-1012) ────────────────────────────────────────────

def _read_old_tag(r, name, tag_start, name_map, ue4_ver, ue5_ver) -> PropertyEntry:
    prop_type   = r.fname(name_map)
    size        = r.i32()
    array_index = r.i32()

    variant  = ""
    bool_val = None

    if prop_type == "StructProperty":
        variant = r.fname(name_map)
        if ue4_ver >= UE4_STRUCT_GUID:
            r.read(16)  # struct GUID
    elif prop_type == "BoolProperty":
        bool_val = bool(r.u8())
    elif prop_type in ("ByteProperty", "EnumProperty"):
        variant = r.fname(name_map)
    elif prop_type == "ArrayProperty":
        if ue4_ver >= UE4_ARRAY_INNER:
            variant = r.fname(name_map)
    elif prop_type == "SetProperty":
        variant = r.fname(name_map)
        r.i32()  # num_keys_to_remove
    elif prop_type == "MapProperty":
        variant      = r.fname(name_map)  # key type
        _map_val_type = r.fname(name_map) # value type

    # bHasPropertyGuid (old format)
    if ue4_ver >= UE4_PROPERTY_GUID:
        if ue5_ver >= UE5_TAG_EXTENSION:
            # hybrid: EPropertyTagFlags byte, not old bool
            flags = r.u8()
            if flags & PTF_HAS_PROPERTY_GUID:
                r.read(16)
            if flags & PTF_HAS_EXTENSIONS:
                ext = r.u8()
                if ext & PTE_OVERRIDABLE_INFORMATION:
                    r.u8(); r.i32()
        else:
            has_guid = r.u8()
            if has_guid:
                r.read(16)

    val_bytes = r.read(size) if 0 <= size <= r.remaining() else b""
    entry = PropertyEntry(
        name=name, prop_type=prop_type, variant=variant,
        array_index=array_index, serial_offset=tag_start,
    )
    if bool_val is not None:
        entry.value = str(bool_val)
    else:
        _decode_value(entry, prop_type, variant, val_bytes, name_map)
    return entry


# ── New format (1012+) ───────────────────────────────────────────────

def _read_new_tag(r, name, tag_start, name_map, ue5_ver) -> PropertyEntry:
    type_nodes  = _read_type_name(r, name_map)
    size        = r.i32()
    flags       = r.u8()

    array_index = r.i32() if (flags & PTF_HAS_ARRAY_INDEX) else 0
    if flags & PTF_HAS_PROPERTY_GUID:
        r.read(16)
    if flags & PTF_HAS_EXTENSIONS:
        ext = r.u8()
        if ext & PTE_OVERRIDABLE_INFORMATION:
            r.u8(); r.i32()

    prop_type = type_nodes[0] if type_nodes else "Unknown"
    # variant = first parameter (inner type / struct type / enum type)
    variant   = type_nodes[1] if len(type_nodes) > 1 else ""

    entry = PropertyEntry(
        name=name, prop_type=prop_type, variant=variant,
        array_index=array_index, serial_offset=tag_start,
    )

    if prop_type == "BoolProperty":
        entry.value = str(bool(flags & PTF_BOOL_TRUE))
        # size should be 0; if not, skip
        if size > 0 and size <= r.remaining():
            r.read(size)
        return entry

    val_bytes = r.read(size) if 0 <= size <= r.remaining() else b""
    _decode_value(entry, prop_type, variant, val_bytes, name_map)
    return entry


# ── Value decoder ────────────────────────────────────────────────────

def _decode_value(entry, ptype, variant, vbytes, name_map):
    if not vbytes:
        return
    r = _R(vbytes)
    try:
        if ptype in ("IntProperty", "Int32Property"):
            entry.value = str(r.i32())
        elif ptype == "Int8Property":
            entry.value = str(r.i8())
        elif ptype == "Int16Property":
            entry.value = str(r.i16())
        elif ptype == "Int64Property":
            entry.value = str(r.i64())
        elif ptype == "UInt16Property":
            entry.value = str(r.u16())
        elif ptype == "UInt32Property":
            entry.value = str(r.u32())
        elif ptype == "UInt64Property":
            entry.value = str(r.u64())
        elif ptype == "FloatProperty":
            entry.value = f"{r.f32():.7g}"
        elif ptype == "DoubleProperty":
            entry.value = f"{r.f64():.15g}"
        elif ptype == "StrProperty":
            entry.value = r.fstring()
        elif ptype == "NameProperty":
            entry.value = r.fname(name_map)
        elif ptype == "TextProperty":
            _decode_text(entry, r)
        elif ptype == "ObjectProperty":
            idx = r.i32()
            entry.value = str(idx)
        elif ptype == "SoftObjectProperty":
            entry.value  = r.fname(name_map)
            if r.remaining() >= 8:
                entry.value2 = r.fname(name_map)
            if r.remaining() > 0:
                entry.value3 = r.fstring()
        elif ptype == "EnumProperty":
            entry.value = r.fname(name_map)
        elif ptype == "ByteProperty":
            if variant and variant not in ("None", ""):
                entry.value = r.fname(name_map)
            else:
                entry.value = str(r.u8())
        elif ptype in ("ArrayProperty", "SetProperty"):
            count = r.i32()
            entry.value = f"[{count} elements]"
            _decode_array_elements(entry, variant, count, r, name_map)
        elif ptype == "MapProperty":
            r.i32()  # num_keys_to_remove
            entry.value = f"[{r.i32()} entries]"
        elif ptype == "StructProperty":
            _decode_struct(entry, variant, r, name_map)
        else:
            entry.value = f"<{len(vbytes)} bytes>"
    except (EOFError, struct.error):
        entry.value = f"<{len(vbytes)} bytes>"


def _decode_array_elements(
    parent: PropertyEntry,
    inner_type: str,
    count: int,
    r: "_R",
    name_map: list,
) -> None:
    """
    Parse *count* array element values of *inner_type* from *r* and attach
    them as PropertyEntry children on *parent*.

    Handles the most common inner types.  Unknown/complex inner types are
    shown as hex bytes so we never lose data.
    """
    if count <= 0:
        return

    depth = parent.depth + 1

    for i in range(count):
        child = PropertyEntry(
            name=f"[{i}]",
            prop_type=inner_type,
            array_index=i,
            serial_offset=r.pos,
            depth=depth,
        )
        try:
            if inner_type == "ObjectProperty":
                idx = r.i32()
                child.value = str(idx)
            elif inner_type in ("IntProperty", "Int32Property"):
                child.value = str(r.i32())
            elif inner_type == "Int8Property":
                child.value = str(r.i8())
            elif inner_type == "Int16Property":
                child.value = str(r.i16())
            elif inner_type == "Int64Property":
                child.value = str(r.i64())
            elif inner_type == "UInt16Property":
                child.value = str(r.u16())
            elif inner_type == "UInt32Property":
                child.value = str(r.u32())
            elif inner_type == "UInt64Property":
                child.value = str(r.u64())
            elif inner_type == "FloatProperty":
                child.value = f"{r.f32():.7g}"
            elif inner_type == "DoubleProperty":
                child.value = f"{r.f64():.15g}"
            elif inner_type == "BoolProperty":
                child.value = str(bool(r.u8()))
            elif inner_type == "NameProperty":
                child.value = r.fname(name_map)
            elif inner_type == "StrProperty":
                child.value = r.fstring()
            elif inner_type == "SoftObjectProperty":
                child.value  = r.fname(name_map)
                if r.remaining() >= 8:
                    child.value2 = r.fname(name_map)
                if r.remaining() > 0:
                    child.value3 = r.fstring()
            elif inner_type in ("EnumProperty", "ByteProperty"):
                child.value = r.fname(name_map)
            elif inner_type == "StructProperty":
                # struct arrays: each element is a self-contained sub-property stream
                # (size is given by the outer array element layout)
                # We read until None terminator just like a normal export
                _decode_struct_array_element(child, r, name_map)
            else:
                # Unknown — skip; we don't know the size per element
                # so we leave the rest of the array unparsed
                child.value = f"<unsupported inner type: {inner_type}>"
                parent.children.append(child)
                return  # bail out — can't advance further
        except (EOFError, struct.error):
            child.value = "<parse error>"
            parent.children.append(child)
            return

        parent.children.append(child)


def _decode_struct_array_element(entry: PropertyEntry, r: "_R", name_map: list) -> None:
    """
    Parse a struct that appears as an array element (tagged property sub-stream).
    The element starts with tagged properties and ends with a None name.
    We flatten its children into *entry*.
    """
    depth = entry.depth + 1
    try:
        while r.remaining() >= 8:
            sub_name_start = r.pos
            sub_name = r.fname(name_map)
            if sub_name in ("None", ""):
                break
            sub_type  = r.fname(name_map)
            sub_size  = r.i32()
            _ai       = r.i32()   # array_index
            sub_variant = ""
            if sub_type == "StructProperty":
                sub_variant = r.fname(name_map)
                r.read(16)  # struct GUID
            elif sub_type == "BoolProperty":
                bool_val = bool(r.u8())
                r.read(1)  # has_guid
                child = PropertyEntry(
                    name=sub_name, prop_type=sub_type, variant=sub_variant,
                    value=str(bool_val), array_index=_ai,
                    serial_offset=sub_name_start, depth=depth,
                )
                entry.children.append(child)
                continue
            elif sub_type in ("ByteProperty", "EnumProperty"):
                sub_variant = r.fname(name_map)
            has_guid = r.u8()
            if has_guid:
                r.read(16)
            val_bytes = r.read(sub_size) if 0 <= sub_size <= r.remaining() else b""
            child = PropertyEntry(
                name=sub_name, prop_type=sub_type, variant=sub_variant,
                array_index=_ai, serial_offset=sub_name_start, depth=depth,
            )
            _decode_value(child, sub_type, sub_variant, val_bytes, name_map)
            entry.children.append(child)
    except (EOFError, struct.error):
        pass


def _decode_struct(entry: PropertyEntry, variant: str, r: "_R", name_map: list) -> None:
    """Decode a StructProperty value already read into a sub-reader *r*."""
    v = variant.lower()
    if "vector2" in v or "vector2d" in v or "intpoint" in v:
        s = r.remaining()
        entry.value  = f"{r.f64():.6g}" if s >= 16 else f"{r.f32():.6g}"
        entry.value2 = f"{r.f64():.6g}" if r.remaining() >= 8 else f"{r.f32():.6g}"
        entry.variant = "X / Y"
    elif "vector4" in v or "plane" in v or "quat" in v:
        _f = lambda: f"{r.f64():.6g}" if r.remaining() >= 8 else f"{r.f32():.6g}"
        entry.value = _f(); entry.value2 = _f(); entry.value3 = _f(); entry.value4 = _f()
    elif "vector" in v:
        s = r.remaining()
        _dbl = s >= 24
        entry.value  = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
        entry.value2 = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
        entry.value3 = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
    elif "rotator" in v:
        _dbl = r.remaining() >= 24
        entry.value  = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
        entry.value2 = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
        entry.value3 = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
        entry.variant = "Pitch / Yaw / Roll"
    elif "linearcolor" in v:
        entry.value  = f"{r.f32():.4g}"; entry.value2 = f"{r.f32():.4g}"
        entry.value3 = f"{r.f32():.4g}"; entry.value4 = f"{r.f32():.4g}"
        entry.variant = "R / G / B / A"
    elif variant == "Color":
        b_ = r.u8(); g_ = r.u8(); r_ = r.u8(); a_ = r.u8()
        entry.value = str(r_); entry.value2 = str(g_)
        entry.value3 = str(b_); entry.value4 = str(a_)
        entry.variant = "R / G / B / A"
    elif variant == "Guid":
        entry.value = r.guid_str()
    elif variant in ("DateTime", "Timespan"):
        entry.value = str(r.i64())
    else:
        entry.value = f"<{r.remaining()} bytes>"


def _decode_text(entry, r):
    try:
        _flags = r.i32()
        history = r.i8()
        entry.variant = str(history)
        if history == -1:
            if r.i32():
                entry.value = r.fstring()
        elif history == 0:
            entry.value  = r.fstring()
            entry.value2 = r.fstring()
            entry.value3 = r.fstring()
        else:
            entry.value = f"<history:{history}>"
    except (EOFError, struct.error):
        pass
