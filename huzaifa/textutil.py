"""Chhote, akele text/value helpers jo kai hisse istemal karte hain.

Is file mein koi import nahi aur import par koi kaam nahi (na file, na Windows API, na network).
"""

# Urdu (۰-۹) aur Arabic (٠-٩) digits ko English digits mein badalne ke liye: str.translate(URDU_DIGITS)
URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def strict_true(value) -> bool:
    """Sirf saaf 'haan' wali value True: True, 1, "true", "1", "yes". "false", "0", "", None = False."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return False
