"""Find things in the XML of a Word file."""

from app.reports import tag_name

WRAPPERS = {"sdt", "sdtContent", "ins", "moveTo", "customXml", "smartTag"}  # say nothing themselves
OFF = {"0", "false", "off", "none"}


def value(element, path: str, default=None) -> str | None:
    """The w:val of the element at this path, "" if it has none, or the default if it is not there."""
    found = (
        None if element is None else element.find("/".join(f"{{*}}{p}" for p in path.split("/")))
    )
    return default if found is None else attribute(found, "val", "")


def attribute(element, name: str, default=None) -> str | None:
    found = (v for key, v in element.attrib.items() if key.rpartition("}")[2] == name)
    return next(found, default)


def is_on(element, path: str) -> bool:
    return value(element, path, "off") not in OFF


def inside(element, name: str):
    """The direct children of this name, looking through wrappers and leaving out what was deleted."""
    for child in element:
        if tag_name(child) == name:
            yield child
        elif tag_name(child) in WRAPPERS:
            yield from inside(child, name)
