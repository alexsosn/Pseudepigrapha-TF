"""Project the reviewed EMML 1939 TEI onto ordinary OCP sections and words."""
from hashlib import sha256
from xml.etree import ElementTree as ET

DIGEST = "26b9a085f3090d4c561d2aa01632aa5a420b52452cc238cef4e2f61fbabaf591"
XML = "{http://www.w3.org/XML/1998/namespace}"
TEI = "{http://www.tei-c.org/ns/1.0}"
LAYERS = {
    "normalized": ("Normalized (draft)", "Ge'ez", "Normalized"),
    "diplomatic": ("Diplomatic (draft)", "Ge'ez", "EMML1939"),
    "translation": ("English (draft)", "English", "Eng"),
}


def display(element):
    tag = element.tag.removeprefix(TEI)
    if tag == "gap":
        return "[" + element.attrib["reason"] + "]"
    if tag in {"orig", "abbr"}:
        return ""
    return (element.text or "") + "".join(
        display(child) + (child.tail or "") for child in element
    )


def project(root, digest):
    """Produce the input shape shared by the parser and source inventory."""
    if digest != DIGEST:
        raise ValueError("unreviewed DeathJos.xml source")
    book = ET.Element("book", filename="DeathJos", title=root.findtext(".//{*}title"))
    sections = {d.get("subtype") or d.get("type"): d for d in root.findall(".//{*}div")}
    for layer, (title, language, siglum) in LAYERS.items():
        version = ET.SubElement(book, "version", title=title, language=language,
                                author=root.findtext(".//{*}respStmt/{*}name"))
        divisions = ET.SubElement(version, "divisions")
        ET.SubElement(divisions, "division", label="Folio", delimiter=".")
        ET.SubElement(divisions, "division", label="Column")
        ms = ET.SubElement(ET.SubElement(version, "manuscripts"), "ms",
                           abbrev=siglum, language=language, show="yes")
        ET.SubElement(ms, "name").text = "EMML 1939" if layer == "diplomatic" else title
        text = ET.SubElement(version, "text")
        pages = {}
        for block in sections[layer].findall(TEI + "ab"):
            page, column = block.attrib["n"].split(".")
            if page not in pages:
                pages[page] = ET.SubElement(text, "div", number=page)
            verse = ET.SubElement(pages[page], "div", number=column)
            unit = ET.SubElement(verse, "unit", id=block.attrib["n"])
            ET.SubElement(unit, "reading", option="0", mss=siglum).text = display(block).strip()
    return book


def attach(builder, book, start):
    """Anchor TEI at block precision without adding technical word slots."""
    if sha256(book.native_tei).hexdigest() != DIGEST or book.source_sha256 != DIGEST:
        raise ValueError("invalid DeathJos source identity")
    objects = builder.objects[start:]
    units = {(o.features["version_title"], o.features["source_ref"]): o
             for o in objects if o.kind == "unit"}
    for obj in objects:
        if obj.kind == "book":
            obj.features["tei_status"] = "draft"
        if obj.kind == "manuscript" and obj.features["ms_abbrev"] != "EMML1939":
            obj.features["synthetic_witness"] = 1
    root = ET.fromstring(book.native_tei)
    order = {el: i for i, el in enumerate(root.iter(), 1)}
    all_slots = set().union(*(o.slots for o in units.values()))

    def walk(el, parent=None, layer="document", language=None, unit=None):
        tag = el.tag.removeprefix(TEI)
        if tag == "teiHeader":
            layer = "header"
        if tag == "div":
            layer = el.get("subtype") or el.get("type")
        language = el.get(XML + "lang", language)
        if tag == "ab":
            unit = units[LAYERS[layer][0], el.attrib["n"]]
        key = f"DeathJos:tei:{order[el]}"
        slots = set()
        for child in el:
            slots.update(walk(child, key, layer, language, unit))
        if unit is not None:
            slots = unit.slots
        elif not slots:
            # Metadata and milestones outside blocks have technical support.
            slots = {min(all_slots)}
        attrs = {"tei_attr_" + k.replace(XML, "xml_"): v for k, v in el.attrib.items()}
        builder.node(key, "tei_" + tag, slots, ocp_book="DeathJos",
                     tei_order=order[el], tei_layer=layer, tei_language=language,
                     tei_text=el.text, tei_tail=el.tail, **attrs)
        if parent:
            builder.edge("tei_parent", key, parent)
        else:
            builder.by_key[key].features.update(tei_status="draft", tei_sha256=DIGEST,
                                                tei_source="DeathJos.xml")
        if tag == "ab":
            builder.edge("tei_unit", key, unit.key)
        return slots

    walk(root)
