"""Backward-compatible dynamic accessors for application styles."""

from .theme import theme


def main_style() -> str:
    return theme.main_qss()


def diff_style() -> str:
    return theme.diff_qss()
