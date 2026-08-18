"""
gui/property_parser_loader.py — compatibility shim for the compiled Cython .pyd.

The uasset_parser_cy.pyd was built with 'from gui.property_parser_loader import
parse_properties', so this shim re-exports the right symbols from their actual
location inside PatchToolPy.
"""

_using_cython = False

try:
    from app.uasset.parser.property_parser_cy import (  # type: ignore[import]
        parse_properties,
        PropertyEntry,
        ParsedRegion,
    )
    _using_cython = True
except ImportError:
    from app.uasset.property_parser import (  # type: ignore[import]
        parse_properties,
        PropertyEntry,
        ParsedRegion,
    )
