"""Compatibility for literal Excel readers. Any repair is limited to display colors."""
from io import BytesIO
import re
import xml.etree.ElementTree as ET
import zipfile

BORDER_STYLES = {"hair", "double", "mediumDashed", "dotted", "slantDashDot", "dashDot", "thin",
                 "mediumDashDot", "dashed", "medium", "mediumDashDotDot", "thick", "dashDotDot"}
BORDER_SIDES = {"left", "right", "top", "bottom", "diagonal", "vertical", "horizontal", "start", "end"}


def load_workbook(source, **options):
    from openpyxl import load_workbook as load

    try:
        return load(source, **options)
    except ValueError as exc:
        cause = exc
        while cause.__cause__ is not None:
            cause = cause.__cause__
        if ("Colors must be aRGB hex values" not in str(cause)
                and not ("stylesheet" in str(exc) and "mediumDashed" in str(cause))):
            raise

    # Some producers serialize invalid display colors. Preserve every value,
    # number format, formula and relationship and repair only invalid rgb.
    fixed = BytesIO()
    with zipfile.ZipFile(source) as incoming, zipfile.ZipFile(fixed, "w", zipfile.ZIP_DEFLATED) as outgoing:
        for item in incoming.infolist():
            contents = incoming.read(item)
            if item.filename == "xl/styles.xml":
                root = ET.fromstring(contents)
                for element in root.iter():
                    if "rgb" in element.attrib and not re.fullmatch(r"(?:[a-fA-F0-9]{6}|[a-fA-F0-9]{8})", element.attrib["rgb"]):
                        element.set("rgb", "FF000000")
                    if (element.tag.rsplit("}", 1)[-1] in BORDER_SIDES
                            and "style" in element.attrib and element.attrib["style"] not in BORDER_STYLES):
                        del element.attrib["style"]
                contents = ET.tostring(root, encoding="utf-8")
            outgoing.writestr(item.filename, contents)
    fixed.seek(0)
    return load(fixed, **options)
