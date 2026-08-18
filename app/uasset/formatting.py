"""Shared presentation formatting for UAsset pages."""


def format_size(value: int) -> str:
    if not value:
        return "—"
    units = ("B", "KB", "MB", "GB")
    amount = float(value)
    unit = units[0]
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            break
        amount /= 1024
    if unit == "B":
        return f"{int(amount)} B"
    precision = 1 if unit == "KB" else 2
    return f"{amount:.{precision}f} {unit}"
