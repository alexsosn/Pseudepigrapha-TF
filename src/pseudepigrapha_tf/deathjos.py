"""Project the reviewed EMML 1939 TEI onto ordinary OCP sections and words."""
from hashlib import sha256
import re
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
            reading = display(block).strip()
            if layer == "diplomatic":
                # Lines break within Geʽez words. Preserve lb in the TEI tree.
                reading = reading.replace("\n", "")
            ET.SubElement(unit, "reading", option="0", mss=siglum).text = reading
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

    for slot in all_slots:
        word = builder.slot_features["g_word_utf8"].get(slot, "")
        if re.search(r"\[(?:blot|faded|hole|illegible|stain)\]", word):
            builder.set_slot_feature(slot, "tei_has_gap", 1)

    def walk(el, parent=None, layer="document", language=None, unit=None, anchor=None):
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
            if child.tag == TEI + "pb":
                edition = "diplomatic" if layer == "layout" else layer
                first = units[LAYERS[edition][0], child.attrib["n"] + ".a"]
                anchor = min(first.slots)
            slots.update(walk(child, key, layer, language, unit, anchor))
        if unit is not None:
            slots = unit.slots
        elif not slots:
            # Metadata and milestones outside blocks have technical support.
            slots = {anchor or min(all_slots)}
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


def tree_matches(path, data):
    """Check original TEI directly, independently of the OCP projection."""
    root = ET.parse(path).getroot()
    f, e = data.node_features, data.edge_features
    order = f.get("tei_order", {})
    ids = {i: n for n, i in order.items()}
    elements = list(root.iter())
    if len(ids) != len(order) or set(ids) != set(range(1, len(elements) + 1)):
        return False
    nodes = {el: ids[i] for i, el in enumerate(elements, 1)}
    parents = {nodes[child]: {nodes[el]} for el in elements for child in el}
    if e.get("tei_parent") != parents or f.get("tei_status", {}).get(ids[1]) != "draft":
        return False
    attrs = {k: v for k, v in f.items() if k.startswith("tei_attr_")}
    links = e.get("tei_unit", {})
    if set(links) != {nodes[el] for el in root.iter(TEI + "ab")}:
        return False
    for el, n in nodes.items():
        if (f["otype"].get(n) != "tei_" + el.tag.removeprefix(TEI)
                or f.get("tei_text", {}).get(n) != el.text
                or f.get("tei_tail", {}).get(n) != el.tail
                or {k: v[n] for k, v in attrs.items() if n in v}
                != {"tei_attr_" + k.replace(XML, "xml_"): v for k, v in el.attrib.items()}):
            return False
    for div in root.findall(".//{*}div"):
        layer = div.get("subtype") or div.get("type")
        for el in div.iter():
            if f.get("tei_layer", {}).get(nodes[el]) != layer:
                return False
        if layer in LAYERS:
            blocks = {b.attrib["n"]: nodes[b] for b in div.findall(TEI + "ab")}
            support = set().union(*(e["oslots"][n] for n in blocks.values()))
            if e["oslots"][nodes[div]] != support:
                return False
            for pb in div.findall(TEI + "pb"):
                first = blocks[pb.attrib["n"] + ".a"]
                if e["oslots"][nodes[pb]] != {min(e["oslots"][first])}:
                    return False
        for block in div.findall(TEI + "ab"):
            targets = links[nodes[block]]
            if len(targets) != 1:
                return False
            unit = next(iter(targets))
            if (f["otype"].get(unit) != "unit"
                    or f["ocp_book"].get(unit) != "DeathJos"
                    or f["source_ref"].get(unit) != block.get("n")
                    or f["version_title"].get(unit) != LAYERS[layer][0]
                    or e["oslots"].get(unit) != e["oslots"].get(nodes[block])):
                return False
    return True
