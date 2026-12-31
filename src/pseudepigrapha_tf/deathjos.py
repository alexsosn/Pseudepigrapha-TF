"""Native TEI companion corpus for the reviewed EMML 1939 draft."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

DIGEST = "26b9a085f3090d4c561d2aa01632aa5a420b52452cc238cef4e2f61fbabaf591"
XML = "{http://www.w3.org/XML/1998/namespace}"


def build(payload: bytes):
    """Use boundary slots so even empty milestones have unique support."""
    if sha256(payload).hexdigest() != DIGEST:
        raise ValueError("unreviewed DeathJos.xml source")
    root = ET.fromstring(payload)
    features = defaultdict(dict)
    edges = {"oslots": {}, "tei_parent": {}}
    # TF groups each object type in a contiguous node range. Keep document
    # order separately, including sibling order across different types.
    elements = list(root.iter())
    nslots = 2 * len(elements) + sum(bool(el.tail) for el in elements)
    ids = {el: n for n, el in enumerate(
        sorted(elements, key=lambda el: el.tag), start=nslots + 1
    )}
    slot = order = 0

    def emit(event, text=None, visible=True):
        nonlocal slot
        slot += 1
        features["otype"][slot] = "event"
        features["tei_event"][slot] = event
        if text:
            features["tei_content"][slot] = text
            if visible:
                features["tei_display"][slot] = text

    def walk(element, parent=None, layer="document", language=None, visible=True):
        nonlocal order
        order += 1
        node = ids[element]
        tag = element.tag.removeprefix("{http://www.tei-c.org/ns/1.0}")
        if tag == "teiHeader":
            layer = "header"
        if tag == "div":
            layer = element.get("subtype") or element.get("type")
        language = element.get(XML + "lang", language)
        features["otype"][node] = "tei_" + tag
        features["tei_order"][node] = order
        features["tei_layer"][node] = layer
        if language:
            features["tei_language"][node] = language
        if parent is None:
            features["tei_status"][node] = "draft"
            features["tei_sha256"][node] = DIGEST
            features["tei_source"][node] = "DeathJos.xml"
        else:
            edges["tei_parent"][node] = {parent}
        for key, value in element.attrib.items():
            features["tei_attr_" + key.replace(XML, "xml_")][node] = value
        if element.text:
            features["tei_text"][node] = element.text
        if element.tail:
            features["tei_tail"][node] = element.tail
        show = visible and tag not in {"orig", "abbr"}
        emit("open", element.text, show)
        if show and tag == "gap":
            features["tei_display"][slot] = "[" + element.attrib["reason"] + "]"
        first = slot
        for child in element:
            walk(child, node, layer, language, show)
        emit("close")
        edges["oslots"][node] = set(range(first, slot + 1))
        if element.tail:
            emit("tail", element.tail, visible)

    walk(root)
    return dict(features), edges


def convert(docs: Path, output: Path):
    """Read the root once and never ingest its mirror as another edition."""
    from tf.fabric import Fabric

    if output.resolve().is_relative_to(docs.resolve()):
        raise ValueError("choose an output directory outside the OCP source directory")
    if output.exists() or output.is_symlink():
        raise ValueError("use a new output directory for DeathJos")
    source = docs / "DeathJos.xml"
    mirror = docs / "tei" / source.name
    if source.is_symlink() or not source.is_file():
        raise ValueError("expected a regular DeathJos.xml")
    payload = source.read_bytes()
    if (mirror.parent.is_symlink() or mirror.is_symlink()
            or (mirror.exists() and (not mirror.is_file() or mirror.read_bytes() != payload))):
        raise ValueError("invalid DeathJos TEI mirror")
    nodes, edges = build(payload)
    metadata = {name: {"valueType": "int" if name == "tei_order" else "str"}
                for name in (*nodes, *edges)}
    metadata[""] = {"source": "OCP DeathJos.xml", "editionStatus": "draft",
                    "sourceSha256": DIGEST}
    metadata["otext"] = {"fmt:text-orig-full": "{tei_display}",
                         "fmt:text-xml-full": "{tei_content}"}
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        target = Path(tmp) / "tf"
        target.mkdir()
        fabric = Fabric(locations=[str(target)], modules=[""], silent="deep")
        if not fabric.save(nodeFeatures=nodes, edgeFeatures=edges, metaData=metadata,
                           location=str(target), silent="deep"):
            raise ValueError("could not write DeathJos TF dataset")
        target.rename(output)
