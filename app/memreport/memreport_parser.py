"""Parser for Unreal Engine memreport files.

Handles memreport output from `memreport -full` and similar commands.
Supports both command-delimited format (MemReport: Begin/End command)
and section-header-based detection for simpler formats.

All parsed data is stored as plain dicts/lists (JSON-serializable).
"""

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any


# ── Data structures (JSON-serializable) ───────────────────────────

@dataclass
class KeyValueSection:
    """Section with key-value pairs (e.g., Platform Memory Stats)."""
    name: str
    data: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"name": self.name, "type": "kv", "data": self.data}

    @classmethod
    def from_dict(cls, d: dict) -> "KeyValueSection":
        return cls(name=d["name"], data=d.get("data", {}))


@dataclass
class TableSection:
    """Section with tabular data (e.g., Obj List)."""
    name: str
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "type": "table",
            "headers": self.headers,
            "rows": self.rows,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TableSection":
        return cls(name=d["name"], headers=d.get("headers", []),
                   rows=d.get("rows", []))


@dataclass
class RawSection:
    """Unparsed section stored as raw lines."""
    name: str
    lines: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"name": self.name, "type": "raw", "lines": self.lines}

    @classmethod
    def from_dict(cls, d: dict) -> "RawSection":
        return cls(name=d["name"], lines=d.get("lines", []))


Section = KeyValueSection | TableSection | RawSection

_SECTION_FROM_DICT = {
    "kv": KeyValueSection.from_dict,
    "table": TableSection.from_dict,
    "raw": RawSection.from_dict,
}


@dataclass
class MemReport:
    """Parsed memreport file."""
    filepath: str
    filename: str
    sections: list[Section] = field(default_factory=list)

    @property
    def section_names(self) -> list[str]:
        return [s.name for s in self.sections]

    def get_section(self, name: str) -> Section | None:
        for s in self.sections:
            if s.name == name:
                return s
        return None

    def to_dict(self) -> dict:
        return {
            "filepath": self.filepath,
            "filename": self.filename,
            "sections": [s.to_dict() for s in self.sections],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "MemReport":
        report = cls(filepath=d.get("filepath", ""),
                     filename=d.get("filename", ""))
        for sd in d.get("sections", []):
            factory = _SECTION_FROM_DICT.get(sd.get("type"))
            if factory:
                report.sections.append(factory(sd))
        return report


# ── JSON I/O ─────────────────────────────────────────────────────

def export_json(report: MemReport, json_path: str) -> str:
    """Export parsed MemReport to JSON file. Returns the path written."""
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report.to_dict(), f, ensure_ascii=False, indent=2)
    return json_path


def import_json(json_path: str) -> MemReport:
    """Load a MemReport from a previously exported JSON file."""
    with open(json_path, "r", encoding="utf-8") as f:
        return MemReport.from_dict(json.load(f))


# ── Line cleaning ──────────────────────────────────────────────────

_LOG_PREFIX = re.compile(r"^(?:Log\w+:\s*|\[\d{4}\.\d{2}\.\d{2}-[\d.]+\]\[\s*\d+\]\s*)")


def _clean_line(line: str) -> str:
    """Strip UE log prefixes like 'LogMemory: ' or timestamp prefixes."""
    return _LOG_PREFIX.sub("", line).rstrip("\n\r")


# ── Command-based section splitting ──────────────────────────────

_CMD_BEGIN = re.compile(r'^MemReport:\s*Begin\s+command\s+"(.+)"', re.IGNORECASE)
_CMD_END = re.compile(r'^MemReport:\s*End\s+command\s+"(.+)"', re.IGNORECASE)


def _split_by_commands(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Split lines by MemReport: Begin/End command delimiters.

    Each command becomes a named section. Lines before the first command
    become the "Header" section.
    """
    blocks: list[tuple[str, list[str]]] = []
    header_lines: list[str] = []
    current_cmd: str | None = None
    current_lines: list[str] = []

    for line in lines:
        m_begin = _CMD_BEGIN.match(line)
        m_end = _CMD_END.match(line)

        if m_begin:
            if current_cmd is None and header_lines:
                blocks.append(("Header", header_lines))
                header_lines = []
            elif current_cmd is not None:
                blocks.append((current_cmd, current_lines))
            current_cmd = m_begin.group(1)
            current_lines = []
        elif m_end:
            if current_cmd is not None:
                blocks.append((current_cmd, current_lines))
            current_cmd = None
            current_lines = []
        elif current_cmd is not None:
            current_lines.append(line)
        else:
            header_lines.append(line)

    if current_cmd is not None and current_lines:
        blocks.append((current_cmd, current_lines))
    elif header_lines and not any(n == "Header" for n, _ in blocks):
        blocks.append(("Header", header_lines))

    return blocks


# ── Pattern-based section splitting (fallback for simple format) ──

SECTION_PATTERNS = [
    (r"^Platform Memory Stats", "Platform Memory Stats"),
    (r"^Allocator Stats", "Allocator Stats"),
    (r"^Memory Stats\s", "Memory Stats"),
    (r"^Malloc Binned", "Malloc Binned Stats"),
    (r"^Binned2? Allocator", "Binned Allocator Stats"),
    (r"^Pool Stats", "Pool Stats"),
    (r"^Obj List\s*:", "Obj List"),
    (r"^Object counts.*:", "Object Counts"),
    (r"^Texture List\s*:", "Texture List"),
    (r"^Texture Memory Stats", "Texture Memory Stats"),
    (r"^RHI resource memory", "RHI Resource Memory"),
    (r"^Pooled Render Targets", "Pooled Render Targets"),
    (r"^Render Target Memory", "Render Target Memory"),
    (r"^Levels\s*:", "Levels"),
    (r"^Levels in memory", "Levels In Memory"),
    (r"^Spawned actors", "Spawned Actors"),
    (r"^Config [Cc]ache", "Config Cache Memory"),
    (r"^FName Table", "FName Table"),
    (r"^Asset Registry", "Asset Registry"),
    (r"^Slate Memory", "Slate Memory"),
    (r"^Animation Memory", "Animation Memory"),
    (r"^Audio Memory", "Audio Memory"),
    (r"^Particle Memory", "Particle Memory"),
    (r"^Physics Memory", "Physics Memory"),
    (r"^Navigation Memory", "Navigation Memory"),
    (r"^AI Memory", "AI Memory"),
    (r"^Streaming [Mm]emory", "Streaming Memory"),
    (r"^GC Object.*Clusters", "GC Object Clusters"),
]

COMPILED_PATTERNS = [(re.compile(pat, re.IGNORECASE), name) for pat, name in SECTION_PATTERNS]


def _detect_section_header(line: str) -> str | None:
    """Check if a line is a known section header. Returns section name or None."""
    stripped = line.strip()
    if not stripped:
        return None
    for regex, name in COMPILED_PATTERNS:
        if regex.search(stripped):
            return name
    return None


def _split_into_blocks(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Fallback: split lines into section blocks using known section headers."""
    blocks: list[tuple[str, list[str]]] = []
    current_name = "Header"
    current_lines: list[str] = []

    for line in lines:
        detected = _detect_section_header(line)
        if detected and detected != current_name:
            if current_lines:
                blocks.append((current_name, current_lines))
            current_name = detected
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        blocks.append((current_name, current_lines))

    return blocks


# ── Shared helpers ────────────────────────────────────────────────

_KV_PATTERN = re.compile(r"^([A-Za-z].+?):\s+(.+)$")
_NUM_PATTERN = re.compile(r"^[\d,]+\.?\d*$")
_STAT_PATTERN = re.compile(
    r"^\s*([-\d.,]+)\s*MB\s+-\s+(.+?)(?:\s+-\s+STAT_\w+.*)?$"
)


# ── CSV parsing ──────────────────────────────────────────────────

def _split_csv(line: str) -> list[str]:
    """Split CSV line by commas, respecting parentheses."""
    fields: list[str] = []
    current: list[str] = []
    depth = 0
    for ch in line:
        if ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            current.append(ch)
        elif ch == "," and depth == 0:
            fields.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    fields.append("".join(current).strip())
    return fields


def _has_csv_content(lines: list[str]) -> bool:
    """Check if lines contain CSV-formatted data (2+ commas in multiple lines)."""
    csv_count = 0
    for line in lines[:30]:
        stripped = line.strip()
        if stripped and stripped.count(",") >= 2:
            csv_count += 1
    return csv_count >= 3


def _find_csv_header(lines: list[str]) -> int:
    """Find the CSV header line index, or -1."""
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        fields = _split_csv(stripped)
        if len(fields) >= 3:
            non_empty = [f for f in fields if f]
            non_numeric = sum(
                1 for f in fields
                if f and not _NUM_PATTERN.match(f.replace(",", ""))
            )
            if non_numeric >= max(2, len(non_empty) * 0.4):
                # Confirm: next non-empty line should also have commas
                for j in range(i + 1, min(i + 3, len(lines))):
                    if lines[j].strip() and lines[j].strip().count(",") >= 2:
                        return i
    return -1


def _parse_csv_block(lines: list[str]) -> tuple[list[str], list[list[str]]] | None:
    """Parse CSV-formatted lines into headers + rows."""
    header_idx = _find_csv_header(lines)
    if header_idx < 0:
        return None

    headers = _split_csv(lines[header_idx].strip())
    if headers and not headers[0]:
        headers[0] = "#"

    num_cols = len(headers)
    rows: list[list[str]] = []

    for line in lines[header_idx + 1:]:
        stripped = line.strip()
        if not stripped or "," not in stripped:
            continue

        fields = _split_csv(stripped)

        if len(fields) == num_cols:
            rows.append(fields)
        elif len(fields) > num_cols:
            excess = len(fields) - num_cols
            merged = ", ".join(fields[:excess + 1])
            rows.append([merged] + fields[excess + 1:])
        elif len(fields) >= max(2, num_cols - 2):
            rows.append(fields + [""] * (num_cols - len(fields)))

    return (headers, rows) if rows else None


# ── STAT + KV parsing ────────────────────────────────────────────

def _has_stat_lines(lines: list[str]) -> bool:
    """Check if lines have a significant proportion of STAT-format entries."""
    total = 0
    stat_count = 0
    for line in lines:
        stripped = line.strip()
        if stripped:
            total += 1
            if _STAT_PATTERN.match(stripped):
                stat_count += 1
    return total > 0 and stat_count >= 3 and stat_count / total > 0.3


def _parse_stat_and_kv_block(lines: list[str]) -> dict[str, str] | None:
    """Parse mixed KV + STAT format lines into key-value pairs.

    Handles:
    - STAT lines: "N.NNNMB  -  Name - STAT_xxx - STATGROUP_xxx"
    - KV lines:   "Key: Value"
    - Eq lines:   "Key = Value"
    """
    data: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        # STAT line
        m = _STAT_PATTERN.match(stripped)
        if m:
            data[m.group(2).strip()] = m.group(1).strip() + " MB"
            continue

        # Standard KV (Key: Value)
        m = _KV_PATTERN.match(stripped)
        if m:
            data[m.group(1).strip()] = m.group(2).strip()
            continue

        # Key = Value
        if "=" in stripped and len(stripped) > 0 and stripped[0].isalpha():
            parts = stripped.split("=", 1)
            if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                data[parts[0].strip()] = parts[1].strip()

    return data if data else None


# ── Whitespace/tab table parsing ─────────────────────────────────

def _split_row(line: str) -> list[str]:
    """Split a line by tabs first; if only one token, fall back to whitespace."""
    if "\t" in line:
        return [c.strip() for c in line.split("\t") if c.strip()]
    return line.split()


def _parse_table_block(lines: list[str]) -> tuple[list[str], list[list[str]]] | None:
    """Parse whitespace/tab separated table data.

    Handles fixed-width tables with long leading text columns (e.g. UE obj list).
    Uses blank lines as sub-table separators to avoid mixing data with summaries.
    """
    if not lines:
        return None

    header_idx = -1
    headers: list[str] = []

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        # Skip title-like lines in the first few rows
        if i <= 2 and ":" in stripped and len(stripped.split()) <= 4:
            continue
        # Skip "Objects:" marker
        if stripped.lower() in ("objects:", "objects"):
            continue
        # Skip lines that match known section headers (title lines)
        if _detect_section_header(stripped):
            continue

        tokens = _split_row(stripped)
        if len(tokens) >= 3:
            # Skip lines where any token ends with ':' (KV-style, not header)
            if any(t.endswith(":") for t in tokens):
                continue
            non_num = sum(
                1 for t in tokens
                if not _NUM_PATTERN.match(t.replace(",", ""))
            )
            if non_num >= len(tokens) * 0.4:
                # Validate: nearby data lines should roughly match column count
                num = len(tokens)
                valid = 0
                checks = 0
                for k in range(i + 1, len(lines)):
                    s2 = lines[k].strip()
                    if not s2:
                        if checks > 0:
                            break
                        continue
                    if s2.lower() in ("objects:", "objects"):
                        continue
                    checks += 1
                    t2 = _split_row(s2)
                    if num - 1 <= len(t2) <= num + 3:
                        valid += 1
                    if checks >= 5:
                        break
                if valid < min(2, checks):
                    continue

                headers = tokens
                header_idx = i
                break

    if header_idx < 0 or not headers:
        return None

    num_cols = len(headers)
    rows: list[list[str]] = []
    found_data = False

    for line in lines[header_idx + 1:]:
        stripped = line.strip()

        # Blank line: stop if we already have data (sub-table separator)
        if not stripped:
            if found_data:
                break
            continue

        if stripped.startswith("---") or stripped.startswith("==="):
            continue
        if stripped.lower() in ("objects:", "objects"):
            continue
        # Skip summary lines like "N Objects (Total: ...)"
        if re.match(r"^\d+\s+Objects?\s*\(", stripped):
            continue

        tokens = _split_row(stripped)
        if len(tokens) < 2:
            continue

        if len(tokens) == num_cols:
            rows.append(tokens)
            found_data = True
        elif len(tokens) > num_cols:
            excess = len(tokens) - num_cols
            rows.append([" ".join(tokens[:excess + 1])] + tokens[excess + 1:])
            found_data = True
        elif len(tokens) >= max(2, num_cols - 2):
            rows.append(tokens + [""] * (num_cols - len(tokens)))
            found_data = True

    return (headers, rows) if rows else None


def _parse_kv_block(lines: list[str]) -> dict[str, str] | None:
    """Parse standard key-value pairs (Key: Value format)."""
    data: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        m = _KV_PATTERN.match(stripped)
        if m:
            data[m.group(1).strip()] = m.group(2).strip()
    return data if data else None


# ── Render target pool memory parsing ────────────────────────────

_RT_LINE = re.compile(
    r"^\s*([\d.]+)MB\s+"           # 1: size in MB
    r"(.+?)\s+"                     # 2: dimensions + optional array
    r"(\d+)mip\(s\)\s+"            # 3: mip count
    r"(.+?)\s+"                     # 4: name
    r"\(([^)]+)\)\s+"              # 5: format
    r"Unused\s+frames:\s+(\d+)",   # 6: unused frames
)

_RT_DIM = re.compile(
    r"^\s*([\dx\s]+?)"             # dimensions like "984x 488" or "512x 512x  8"
    r"(?:\s+\[\s*(\d+)\])?"        # optional array count [  2]
    r"\s*$"
)


def _parse_render_targets(lines: list[str]) -> list[Section]:
    """Parse r.DumpRenderTargetPoolMemory into a table + summary KV."""
    headers = ["SizeMB", "Dimensions", "ArrayCount", "Mips", "Name", "Format", "UnusedFrames"]
    rows: list[list[str]] = []
    summary: dict[str, str] = {}

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        m = _RT_LINE.match(stripped)
        if m:
            size_mb = m.group(1)
            dim_raw = m.group(2).strip()
            mips = m.group(3)
            rt_name = m.group(4).strip()
            fmt = m.group(5).strip()
            unused = m.group(6)

            # Parse dimensions and optional array count
            dm = _RT_DIM.match(dim_raw)
            if dm:
                dims = re.sub(r"\s+", "", dm.group(1))  # "984x488" or "512x512x8"
                array_count = dm.group(2) or ""
            else:
                dims = re.sub(r"\s+", "", dim_raw)
                array_count = ""

            rows.append([size_mb, dims, array_count, mips, rt_name, fmt, unused])
            continue

        # Summary lines
        # "1303.543MB total, 1157.355MB used, 0.000MB unused, 145 render targets"
        m_summary = re.match(
            r"^([\d.]+)MB\s+total.*?([\d.]+)MB\s+used.*?([\d.]+)MB\s+unused.*?(\d+)\s+render\s+targets",
            stripped,
        )
        if m_summary:
            summary["Total"] = m_summary.group(1) + " MB"
            summary["Used"] = m_summary.group(2) + " MB"
            summary["Unused"] = m_summary.group(3) + " MB"
            summary["Render Target Count"] = m_summary.group(4)
            continue

        # "0.000MB Deferred total"
        m_deferred = re.match(r"^([\d.]+)MB\s+Deferred\s+total", stripped)
        if m_deferred:
            summary["Deferred Total"] = m_deferred.group(1) + " MB"
            continue

    sections: list[Section] = []
    if rows:
        sections.append(TableSection(name="RenderTargets", headers=headers, rows=rows))
    if summary:
        sections.append(KeyValueSection(name="RenderTargets Summary", data=summary))
    return sections


# ── Section parser (auto-detect format) ──────────────────────────

def _parse_section(name: str, lines: list[str]) -> Section | None:
    """Determine the best parsing strategy for a section and return it."""
    non_empty = [l for l in lines if l.strip()]
    if not non_empty:
        return None

    # 1. CSV table (comma-separated)
    if _has_csv_content(non_empty):
        result = _parse_csv_block(non_empty)
        if result:
            headers, rows = result
            return TableSection(name=name, headers=headers, rows=rows)

    # 2. STAT + KV (UE stat entries mixed with key-value)
    if _has_stat_lines(non_empty):
        kv = _parse_stat_and_kv_block(non_empty)
        if kv:
            return KeyValueSection(name=name, data=kv)

    # 3. Whitespace/tab table (pass original lines for blank-line detection)
    result = _parse_table_block(lines)
    if result and len(result[1]) >= 1:
        headers, rows = result
        return TableSection(name=name, headers=headers, rows=rows)

    # 4. Plain KV pairs
    kv = _parse_kv_block(non_empty)
    if kv and len(kv) >= 2:
        return KeyValueSection(name=name, data=kv)

    # 5. Raw text
    return RawSection(name=name, lines=non_empty)


# ── Main entry point ─────────────────────────────────────────────

def parse_memreport(filepath: str) -> MemReport:
    """Parse a UE memreport file into structured sections."""
    report = MemReport(filepath=filepath, filename=os.path.basename(filepath))

    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            raw_lines = f.readlines()
    except OSError:
        return report

    lines = [_clean_line(l) for l in raw_lines]

    # Choose splitting strategy based on file format
    has_commands = any(_CMD_BEGIN.match(l) for l in lines[:200])
    if has_commands:
        section_blocks = _split_by_commands(lines)
    else:
        section_blocks = _split_into_blocks(lines)

    for name, block_lines in section_blocks:
        if not any(l.strip() for l in block_lines):
            continue

        # Dedicated parsers for specific sections
        if "DumpRenderTargetPoolMemory" in name:
            rt_sections = _parse_render_targets(block_lines)
            report.sections.extend(rt_sections)
            continue

        section = _parse_section(name, block_lines)
        if section:
            report.sections.append(section)

    return report


def parse_and_export(filepath: str, json_path: str | None = None) -> tuple[MemReport, str]:
    """Parse a memreport file and auto-export the JSON intermediate data.

    If json_path is None, saves as <filepath>.json alongside the original.
    Returns (report, json_path).
    """
    report = parse_memreport(filepath)
    if json_path is None:
        json_path = filepath + ".json"
    export_json(report, json_path)
    return report, json_path
