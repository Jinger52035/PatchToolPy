# cython: language_level=3
# cython: boundscheck=False
# cython: wraparound=False
# cython: cdivision=True
# cython: infer_types=True
"""
parser/property_parser_cy.pyx

Cython-accelerated UE tagged-property stream parser.
Mirrors gui/property_parser.py in API; loaded preferentially by
gui/property_parser_loader.py when the compiled .pyd is present.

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

from libc.stdint cimport uint8_t, int8_t, uint16_t, int16_t
from libc.stdint cimport uint32_t, int32_t, uint64_t, int64_t
from libc.string cimport memcpy
import struct as _struct
from dataclasses import dataclass, field as _dc_field
from typing import List, Tuple

# ── UE5 version constants ────────────────────────────────────────────
UE5_DATA_RESOURCES            = 1009
UE5_TAG_EXTENSION             = 1011
UE5_TAG_COMPLETE              = 1012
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


# ── PropertyEntry / ParsedRegion (same as Python version) ───────────

@dataclass
class PropertyEntry:
    name:          str  = ""
    prop_type:     str  = ""
    variant:       str  = ""
    value:         str  = ""
    value2:        str  = ""
    value3:        str  = ""
    value4:        str  = ""
    value5:        str  = ""
    array_index:   int  = 0
    serial_offset: int  = 0
    is_zero:       bool = False
    depth:         int  = 0
    children:      "list[PropertyEntry]" = _dc_field(default_factory=list)


@dataclass
class ParsedRegion:
    name:   str
    start:  int
    length: int
    kind:   str


# ── Mini binary reader (cdef class) ─────────────────────────────────

cdef class _R:
    cdef const unsigned char[:] _mv   # memoryview of the raw bytes
    cdef Py_ssize_t              _p    # current position
    cdef Py_ssize_t              _len  # total length

    def __cinit__(self, bytes data, Py_ssize_t offset=0):
        self._mv  = data
        self._p   = offset
        self._len = len(data)

    @property
    def pos(self):
        return self._p

    cpdef Py_ssize_t remaining(self):
        return self._len - self._p

    # ── raw read ──────────────────────────────────────────────────────
    cpdef bytes read(self, Py_ssize_t n):
        if self._p + n > self._len:
            raise EOFError(f"need {n} at {self._p}, have {self._len - self._p}")
        cdef Py_ssize_t old = self._p
        self._p += n
        return bytes(self._mv[old:self._p])

    # ── primitive reads (no Python overhead) ─────────────────────────
    cpdef unsigned int u8(self):
        if self._p + 1 > self._len:
            raise EOFError(f"u8 at {self._p}")
        cdef unsigned int v = self._mv[self._p]
        self._p += 1
        return v

    cpdef int i8(self):
        if self._p + 1 > self._len:
            raise EOFError(f"i8 at {self._p}")
        cdef unsigned int raw = self._mv[self._p]
        self._p += 1
        return <int>(<int8_t>raw)

    cpdef unsigned int u16(self):
        if self._p + 2 > self._len:
            raise EOFError(f"u16 at {self._p}")
        cdef unsigned int v = (
            (<unsigned int>self._mv[self._p]) |
            (<unsigned int>self._mv[self._p + 1] << 8)
        )
        self._p += 2
        return v

    cpdef int i16(self):
        cdef unsigned int raw = self.u16()
        return <int>(<int16_t>raw)

    cpdef unsigned int u32(self):
        if self._p + 4 > self._len:
            raise EOFError(f"u32 at {self._p}")
        cdef unsigned int v = (
            (<unsigned int>self._mv[self._p]) |
            (<unsigned int>self._mv[self._p + 1] << 8) |
            (<unsigned int>self._mv[self._p + 2] << 16) |
            (<unsigned int>self._mv[self._p + 3] << 24)
        )
        self._p += 4
        return v

    cpdef int i32(self):
        cdef unsigned int raw = self.u32()
        return <int>(<int32_t>raw)

    cpdef unsigned long long u64(self):
        if self._p + 8 > self._len:
            raise EOFError(f"u64 at {self._p}")
        cdef unsigned long long v = (
            (<unsigned long long>self._mv[self._p]) |
            (<unsigned long long>self._mv[self._p + 1] << 8) |
            (<unsigned long long>self._mv[self._p + 2] << 16) |
            (<unsigned long long>self._mv[self._p + 3] << 24) |
            (<unsigned long long>self._mv[self._p + 4] << 32) |
            (<unsigned long long>self._mv[self._p + 5] << 40) |
            (<unsigned long long>self._mv[self._p + 6] << 48) |
            (<unsigned long long>self._mv[self._p + 7] << 56)
        )
        self._p += 8
        return v

    cpdef long long i64(self):
        cdef unsigned long long raw = self.u64()
        return <long long>raw

    cpdef float f32(self):
        cdef bytes b = self.read(4)
        return _struct.unpack_from(b"<f", b)[0]

    cpdef double f64(self):
        cdef bytes b = self.read(8)
        return _struct.unpack_from(b"<d", b)[0]

    cpdef str fstring(self):
        cdef int n = self.i32()
        if n == 0:
            return ""
        if n < 0:
            raw = self.read((-n) * 2)
            return raw[:-2].decode("utf-16-le", errors="replace")
        raw = self.read(n)
        return raw[:-1].decode("utf-8", errors="replace")

    cpdef str fname(self, list name_map):
        cdef int idx = self.i32()
        cdef int num = self.i32()
        if 0 <= idx < len(name_map):
            base = name_map[idx].name
            if num > 0:
                return f"{base}_{num - 1}"
            return base
        return f"<idx:{idx}>"

    cpdef str guid_str(self):
        cdef bytes b = self.read(16)
        cdef unsigned int a, bb, c, d
        a, bb, c, d = _struct.unpack_from(b"<IIII", b)
        return f"{a:08X}-{bb:08X}-{c:08X}-{d:08X}"

    def seek(self, Py_ssize_t pos):
        self._p = pos


# ── FPropertyTypeName (new format) ──────────────────────────────────

cdef list _read_type_name(_R r, list name_map):
    cdef list nodes = []
    cdef int total, i, inner_count
    cdef str name
    total = 1
    i = 0
    while i < total:
        name = r.fname(name_map)
        inner_count = r.i32()
        nodes.append(name)
        total += inner_count
        i += 1
    return nodes


# ── Value decoder (forward-declared; defined after _decode_struct etc.) ──

cdef void _decode_value(object entry, str ptype, str variant, bytes vbytes, list name_map):
    cdef _R r
    if not vbytes:
        return
    r = _R(vbytes)
    try:
        if ptype == "IntProperty" or ptype == "Int32Property":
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
            entry.value = str(r.i32())
        elif ptype == "SoftObjectProperty":
            entry.value = r.fname(name_map)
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
        elif ptype == "ArrayProperty" or ptype == "SetProperty":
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
    except (EOFError, Exception):
        entry.value = f"<{len(vbytes)} bytes>"


cdef void _decode_text(object entry, _R r):
    cdef int history
    try:
        r.i32()   # _flags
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
    except (EOFError, Exception):
        pass


cdef void _decode_struct(object entry, str variant, _R r, list name_map):
    cdef str v = variant.lower()
    cdef bint _dbl, _dbl2
    cdef unsigned int b_, g_, r_, a_
    if "vector2" in v or "vector2d" in v or "intpoint" in v:
        s = r.remaining()
        entry.value  = f"{r.f64():.6g}" if s >= 16 else f"{r.f32():.6g}"
        entry.value2 = f"{r.f64():.6g}" if r.remaining() >= 8 else f"{r.f32():.6g}"
        entry.variant = "X / Y"
    elif "vector4" in v or "plane" in v or "quat" in v:
        entry.value  = f"{r.f64():.6g}" if r.remaining() >= 8 else f"{r.f32():.6g}"
        entry.value2 = f"{r.f64():.6g}" if r.remaining() >= 8 else f"{r.f32():.6g}"
        entry.value3 = f"{r.f64():.6g}" if r.remaining() >= 8 else f"{r.f32():.6g}"
        entry.value4 = f"{r.f64():.6g}" if r.remaining() >= 8 else f"{r.f32():.6g}"
    elif "vector" in v:
        _dbl = r.remaining() >= 24
        entry.value  = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
        entry.value2 = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
        entry.value3 = f"{r.f64():.6g}" if _dbl else f"{r.f32():.6g}"
    elif "rotator" in v:
        _dbl2 = r.remaining() >= 24
        entry.value  = f"{r.f64():.6g}" if _dbl2 else f"{r.f32():.6g}"
        entry.value2 = f"{r.f64():.6g}" if _dbl2 else f"{r.f32():.6g}"
        entry.value3 = f"{r.f64():.6g}" if _dbl2 else f"{r.f32():.6g}"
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
    elif variant == "DateTime" or variant == "Timespan":
        entry.value = str(r.i64())
    else:
        entry.value = f"<{r.remaining()} bytes>"


cdef void _decode_array_elements(object parent, str inner_type, int count, _R r, list name_map):
    cdef int depth, i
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
                child.value = str(r.i32())
            elif inner_type == "IntProperty" or inner_type == "Int32Property":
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
                child.value = r.fname(name_map)
                if r.remaining() >= 8:
                    child.value2 = r.fname(name_map)
                if r.remaining() > 0:
                    child.value3 = r.fstring()
            elif inner_type == "EnumProperty" or inner_type == "ByteProperty":
                child.value = r.fname(name_map)
            elif inner_type == "StructProperty":
                _decode_struct_array_element(child, r, name_map)
            else:
                child.value = f"<unsupported inner type: {inner_type}>"
                parent.children.append(child)
                return
        except (EOFError, Exception):
            child.value = "<parse error>"
            parent.children.append(child)
            return
        parent.children.append(child)


cdef void _decode_struct_array_element(object entry, _R r, list name_map):
    cdef int depth
    cdef str sub_name, sub_type, sub_variant
    cdef int sub_size, _ai
    cdef bint bool_val, has_guid
    cdef Py_ssize_t sub_name_start
    depth = entry.depth + 1
    try:
        while r.remaining() >= 8:
            sub_name_start = r.pos
            sub_name = r.fname(name_map)
            if sub_name == "None" or sub_name == "":
                break
            sub_type    = r.fname(name_map)
            sub_size    = r.i32()
            _ai         = r.i32()
            sub_variant = ""
            if sub_type == "StructProperty":
                sub_variant = r.fname(name_map)
                r.read(16)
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
            elif sub_type == "ByteProperty" or sub_type == "EnumProperty":
                sub_variant = r.fname(name_map)
            has_guid = bool(r.u8())
            if has_guid:
                r.read(16)
            val_bytes = r.read(sub_size) if 0 <= sub_size <= r.remaining() else b""
            child = PropertyEntry(
                name=sub_name, prop_type=sub_type, variant=sub_variant,
                array_index=_ai, serial_offset=sub_name_start, depth=depth,
            )
            _decode_value(child, sub_type, sub_variant, val_bytes, name_map)
            entry.children.append(child)
    except (EOFError, Exception):
        pass


# ── Old format tag reader (pre-1012) ─────────────────────────────────

cdef object _read_old_tag(_R r, str name, Py_ssize_t tag_start, list name_map,
                           int ue4_ver, int ue5_ver):
    cdef str prop_type
    cdef int size, array_index
    cdef str variant
    cdef object bool_val
    cdef unsigned int flags, ext, has_guid_byte

    prop_type   = r.fname(name_map)
    size        = r.i32()
    array_index = r.i32()
    variant     = ""
    bool_val    = None

    if prop_type == "StructProperty":
        variant = r.fname(name_map)
        if ue4_ver >= UE4_STRUCT_GUID:
            r.read(16)
    elif prop_type == "BoolProperty":
        bool_val = bool(r.u8())
    elif prop_type == "ByteProperty" or prop_type == "EnumProperty":
        variant = r.fname(name_map)
    elif prop_type == "ArrayProperty":
        if ue4_ver >= UE4_ARRAY_INNER:
            variant = r.fname(name_map)
    elif prop_type == "SetProperty":
        variant = r.fname(name_map)
        r.i32()
    elif prop_type == "MapProperty":
        variant = r.fname(name_map)
        r.fname(name_map)  # value type (discard)

    if ue4_ver >= UE4_PROPERTY_GUID:
        if ue5_ver >= UE5_TAG_EXTENSION:
            flags = r.u8()
            if flags & PTF_HAS_PROPERTY_GUID:
                r.read(16)
            if flags & PTF_HAS_EXTENSIONS:
                ext = r.u8()
                if ext & PTE_OVERRIDABLE_INFORMATION:
                    r.u8(); r.i32()
        else:
            has_guid_byte = r.u8()
            if has_guid_byte:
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


# ── New format tag reader (1012+) ────────────────────────────────────

cdef object _read_new_tag(_R r, str name, Py_ssize_t tag_start, list name_map, int ue5_ver):
    cdef list type_nodes
    cdef int size, array_index
    cdef unsigned int flags, ext
    cdef str prop_type, variant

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
    variant   = type_nodes[1] if len(type_nodes) > 1 else ""

    entry = PropertyEntry(
        name=name, prop_type=prop_type, variant=variant,
        array_index=array_index, serial_offset=tag_start,
    )

    if prop_type == "BoolProperty":
        entry.value = str(bool(flags & PTF_BOOL_TRUE))
        if size > 0 and size <= r.remaining():
            r.read(size)
        return entry

    val_bytes = r.read(size) if 0 <= size <= r.remaining() else b""
    _decode_value(entry, prop_type, variant, val_bytes, name_map)
    return entry


# ── Public entry point ───────────────────────────────────────────────

def parse_properties(
    bytes data,
    list name_map,
    int ue4_ver,
    int ue5_ver,
    int object_flags = 0,
):
    """
    Parse the tagged-property stream that starts *data*.
    Returns (properties, extras, regions).
    """
    cdef _R r = _R(data)
    cdef list props   = []
    cdef list regions = []
    cdef bint use_new_format = ue5_ver >= UE5_TAG_COMPLETE
    cdef bint is_cdo = bool(object_flags & RF_ClassDefaultObject)
    cdef Py_ssize_t pre_end, tag_start, extras_start, guid_start
    cdef int dummy, sc, has_guid
    cdef str name

    try:
        from gui.app_log import log as _log
        _log("prop-parse", f"start: len={len(data)}  ue4={ue4_ver}  ue5={ue5_ver}  use_new={use_new_format}")
    except Exception:
        pass

    try:
        # ── NormalExport pre-property header ────────────────────────
        if UE5_DATA_RESOURCES < ue5_ver < UE5_ASSETREGISTRY_PKGBUILD and not is_cdo:
            dummy = r.i32()
            if dummy != 0:
                r.seek(r.pos - 4)

        # SerializationControl byte (ue5 >= 1011)
        if ue5_ver >= UE5_TAG_EXTENSION:
            sc = r.u8()
            if sc & CSC_OVERRIDABLE_SERIALIZATION:
                r.u8()

        pre_end = r.pos
        if pre_end > 0:
            regions.append(ParsedRegion("PreHeader", 0, pre_end, "preheader"))

        # ── Property loop ────────────────────────────────────────────
        while r.remaining() >= 8:
            tag_start = r.pos
            name = r.fname(name_map)
            if name == "None" or name == "":
                regions.append(ParsedRegion("None", tag_start, r.pos - tag_start, "none"))
                break

            if use_new_format:
                entry = _read_new_tag(r, name, tag_start, name_map, ue5_ver)
            else:
                entry = _read_old_tag(r, name, tag_start, name_map, ue4_ver, ue5_ver)

            props.append(entry)
            regions.append(ParsedRegion(name, tag_start, r.pos - tag_start, "property"))

        # ── ObjectGuid ───────────────────────────────────────────────
        if not is_cdo and r.remaining() >= 4:
            guid_start = r.pos
            has_guid = r.i32()
            if has_guid and r.remaining() >= 16:
                r.read(16)
            regions.append(ParsedRegion("ObjectGuid", guid_start, r.pos - guid_start, "objectguid"))

    except (EOFError, Exception) as _exc:
        try:
            from gui.app_log import log as _log
            _log("prop-parse", f"exception at pos={r.pos}: {type(_exc).__name__}: {_exc}")
        except Exception:
            pass

    extras_start = r.pos
    try:
        from gui.app_log import log as _log
        _log("prop-parse", f"done: pos={r.pos}  len={len(data)}  props={len(props)}  regions={len(regions)}")
    except Exception:
        pass
    if extras_start < len(data):
        regions.append(ParsedRegion("Extras", extras_start, len(data) - extras_start, "extras"))

    return props, data[r.pos:], regions

