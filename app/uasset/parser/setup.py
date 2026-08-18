"""
setup.py — 编译所有 Cython 扩展模块

扩展模块:
    app.uasset.parser.uasset_parser_cy   — UAsset 文件头/导出表解析
    app.uasset.parser.property_parser_cy — UE tagged-property 流解析

用法:
    python setup.py build_ext --inplace

编译成功后目录下会出现 .pyd (Windows) / .so (Linux)。
各自的 loader 模块优先加载 .pyd，失败时回退到纯 Python 版。
"""

import sys
from pathlib import Path
from setuptools import Extension, setup

try:
    from Cython.Build import cythonize
except ImportError as exc:
    raise SystemExit("Cython is required: python -m pip install Cython") from exc

extra_args = ["/O2"] if sys.platform == "win32" else ["-O2"]
root = Path(__file__).parent

compiler_directives = {
    "language_level": "3",
    "boundscheck":    False,
    "wraparound":     False,
    "cdivision":      True,
    "infer_types":    True,
}

exts = [
    Extension(
        name="app.uasset.parser.uasset_parser_cy",
        sources=[str(root / "uasset_parser_cy.pyx")],
        extra_compile_args=extra_args,
    ),
    Extension(
        name="app.uasset.parser.property_parser_cy",
        sources=[str(root / "property_parser_cy.pyx")],
        extra_compile_args=extra_args,
    ),
]

setup(
    name="patchtool-uasset-parser-cy",
    ext_modules=cythonize(
        exts,
        compiler_directives=compiler_directives,
        annotate=False,
    ),
)
