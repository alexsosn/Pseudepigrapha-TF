from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .graph import TFData
from .model import Book, DivisionSpec
from .parser import ELMOD_PASSAGE_SHA256, InvalidSourceError
from .source_structure import SourceStructureError, validate_source_structure
from .source_versions import GENERATED_TRANSLATION_MARKER, is_wrapped_legacy_version
from .compact_structure import is_compact_source


def _plain_text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return re.sub(r"\s+", " ", "".join(element.itertext()).replace("\u200b", "")).strip()


def _inner_xml(element: ET.Element) -> str:
    chunks = [escape(element.text or "")]
    chunks.extend(ET.tostring(child, encoding="unicode") for child in list(element))
    return "".join(chunks).strip()


def _reference(path: tuple[str, ...], specs: tuple[DivisionSpec, ...]) -> str:
    parts: list[str] = []
    for index, value in enumerate(path):
        parts.append(value)
        if index < len(path) - 1:
            delimiter = specs[index].delimiter if index < len(specs) else "/"
            parts.append(delimiter)
    return "".join(parts)


def _canonical(records: list[dict]) -> list[str]:
    return sorted(json.dumps(record, ensure_ascii=False, sort_keys=True) for record in records)



def _audit_is_generated_translation_version(version: ET.Element) -> bool:
    """Independently classify the strict source-declared OCP-Trans structure.

    This deliberately does not call the parser's classifier: semantic parity must
    be able to catch a regression in that implementation rather than echo it.
    """

    manuscripts = list(version.findall("manuscripts/ms"))
    manuscript_abbrevs = [ms.get("abbrev", "") for ms in manuscripts]
    readings = list(version.iter("reading"))
    reading_witnesses = [tuple(reading.get("mss", "").split()) for reading in readings]

    marker_in_manuscripts = GENERATED_TRANSLATION_MARKER in manuscript_abbrevs
    marker_in_readings = any(
        GENERATED_TRANSLATION_MARKER in witnesses for witnesses in reading_witnesses
    )
    if not marker_in_manuscripts and not marker_in_readings:
        return False

    title = version.get("title", "")
    context = f"version {title!r}" if title else "version"
    if manuscript_abbrevs != [GENERATED_TRANSLATION_MARKER]:
        raise ValueError(
            f"{context}: OCP-Trans generated translation marker is mixed with other manuscripts"
        )
    if not readings:
        raise ValueError(
            f"{context}: OCP-Trans generated translation marker has no readings"
        )
    if any(witnesses != (GENERATED_TRANSLATION_MARKER,) for witnesses in reading_witnesses):
        raise ValueError(
            f"{context}: OCP-Trans generated translation marker is mixed with other reading witnesses"
        )
    return True


def _raw_translation_unit_identities(
    version: ET.Element,
    *,
    generated: bool,
) -> tuple[tuple[tuple[str, ...], str], ...]:
    """Return raw structural unit identities for independent translation mapping."""

    text = version.find("text")
    if text is None:
        return ()

    prefix = ""
    if generated:
        language = (version.get("language") or "").strip().lower()
        prefix = f"{language[:2]}_" if language else ""

    result: list[tuple[tuple[str, ...], str]] = []

    def walk(node: ET.Element, path: tuple[str, ...]) -> None:
        for child in node:
            tag = child.tag.lower()
            if tag in {"div", "chapter", "verse"}:
                number = (
                    child.get("number")
                    or child.get("reference")
                    or child.get("n")
                    or str(len(path) + 1)
                )
                walk(child, (*path, number))
            elif tag == "unit":
                unit_id = child.get("id", "")
                if generated and prefix and unit_id.startswith(prefix):
                    unit_id = unit_id[len(prefix):]
                result.append((path, unit_id))

    walk(text, ())
    return tuple(result)


def _raw_inventory(source_dir: Path) -> dict:
    inventory = {
        "files": [], "versions": [], "division_specs": [], "divs": [], "units": [],
        "readings": [], "manuscripts": [], "resources": [], "annotated_words": [],
        "ellipses": [], "orphan_readings": [], "excluded_generated_translation_versions": [],
        "generated_translations": [], "generated_translation_mapping_failures": [],
    }

    def add_manuscripts(container: ET.Element, ocp_book: str, version_title: str) -> None:
        # TSol.xml's Greek version declares separate McCown/HI/L/VW blocks.
        # Inventory *all* raw groups, independently of the parser's model,
        # so a future regression cannot hide dropped declared manuscripts.
        for manuscripts in container.findall("manuscripts"):
            for ms in [*manuscripts.findall("ms"), *manuscripts.findall("manuscript")]:
                compact = ms.tag == "manuscript"
                name = ms.find("name") if not compact else None
                bibliography = ms.findall("bibliography")
                inventory["manuscripts"].append({
                    "ocp_book": ocp_book, "version_title": version_title,
                    "abbrev": ms.get("id", "") if compact else ms.get("abbrev", ""),
                    "language": ms.get("language", ""), "show": ms.get("show", ""),
                    "name": ms.get("name", "") if compact else _plain_text(name),
                    "name_xml": escape(ms.get("name", "")) if compact else (_inner_xml(name) if name is not None else ""),
                    "bibliography": [_plain_text(b) for b in bibliography],
                    "bibliography_xml": [_inner_xml(b) for b in bibliography],
                })

    def add_resources(container: ET.Element, ocp_book: str, version_title: str) -> None:
        for resources in container.findall("resources"):
            for resource in resources.findall("resource"):
                inventory["resources"].append({
                    "ocp_book": ocp_book, "version_title": version_title,
                    "name": resource.get("name", ""),
                    "info": [_plain_text(i) for i in resource.findall("info")],
                    "url": _plain_text(resource.find("URL")),
                })

    def add_unit(unit: ET.Element, ocp_book: str, version_title: str,
                 path: tuple[str, ...], specs: tuple[DivisionSpec, ...]) -> None:
        source_ref = (
            unit.get("id", "")
            if specs and specs[0].source_id
            else _reference(path, specs)
        )
        inventory["units"].append({
            "ocp_book": ocp_book, "version_title": version_title, "source_ref": source_ref,
            "unit_id": unit.get("id", ""), "group": unit.get("group", "0"),
            "parallel": unit.get("parallel", ""), "linebreak": unit.get("linebreak", ""),
        })
        readings = unit.findall("reading")
        primary_index = next((i for i, r in enumerate(readings) if r.get("option", "") == "0"), 0)
        for reading_index, reading in enumerate(readings):
            mss = reading.get("mss", "")
            inventory["readings"].append({
                "ocp_book": ocp_book, "version_title": version_title, "source_ref": source_ref,
                "unit_id": unit.get("id", ""), "option": reading.get("option", ""),
                "mss": mss.strip(), "witnesses": sorted(part for part in mss.split() if part),
                "linebreak": reading.get("linebreak", ""), "indent": reading.get("indent", ""),
                "text": _plain_text(reading), "xml": _inner_xml(reading),
                "primary": reading_index == primary_index,
            })
            for word in reading.findall("w"):
                inventory["annotated_words"].append({
                    "ocp_book": ocp_book, "version_title": version_title, "source_ref": source_ref,
                    "unit_id": unit.get("id", ""), "option": reading.get("option", ""),
                    "text": word.text or "", "morph": word.get("morph", ""),
                    "lex": word.get("lex", ""), "style": word.get("style", ""),
                    "lang": word.get("lang", ""),
                })

    def walk_div(div: ET.Element, ocp_book: str, version_title: str,
                 specs: tuple[DivisionSpec, ...], path: tuple[str, ...]) -> None:
        dpath = path + (div.get("number", ""),)
        level = len(dpath)
        source_ref = _reference(dpath, specs)
        inventory["divs"].append({
            "ocp_book": ocp_book, "version_title": version_title,
            "source_ref": source_ref, "number": div.get("number", ""),
            "fragment": div.get("fragment", ""), "level": level,
            "label": specs[level - 1].label if level <= len(specs) else "",
        })
        for child_index, child in enumerate(list(div), 1):
            if child.tag == "div":
                walk_div(child, ocp_book, version_title, specs, dpath)
            elif child.tag == "unit":
                add_unit(child, ocp_book, version_title, dpath, specs)
            elif child.tag == "elipsis":
                inventory["ellipses"].append({
                    "ocp_book": ocp_book,
                    "version_title": version_title,
                    "source_ref": source_ref,
                    "parent_source_ref": source_ref,
                    "source_tag": child.tag,
                    "text": _plain_text(child),
                    "source_child_index": child_index,
                })
            elif child.tag == "reading":
                mss = child.get("mss", "")
                inventory["orphan_readings"].append({
                    "ocp_book": ocp_book,
                    "version_title": version_title,
                    "source_ref": source_ref,
                    "parent_source_ref": source_ref,
                    "source_tag": child.tag,
                    "source_child_index": child_index,
                    "option": child.get("option", ""),
                    "mss": mss.strip(),
                    "witnesses": sorted(part for part in mss.split() if part),
                    "linebreak": child.get("linebreak", ""),
                    "indent": child.get("indent", ""),
                    "text": _plain_text(child),
                    "xml": _inner_xml(child),
                })

    def add_legacy_text(text: ET.Element, ocp_book: str, version_title: str,
                        specs: tuple[DivisionSpec, ...]) -> None:
        for chapter in text.findall("chapter"):
            chapter_path = (chapter.get("number", ""),)
            inventory["divs"].append({
                "ocp_book": ocp_book, "version_title": version_title,
                "source_ref": _reference(chapter_path, specs),
                "number": chapter.get("number", ""), "fragment": chapter.get("fragment", ""),
                "level": 1, "label": "Chapter",
            })
            for verse in chapter.findall("verse"):
                verse_path = chapter_path + (verse.get("reference", ""),)
                inventory["divs"].append({
                    "ocp_book": ocp_book, "version_title": version_title,
                    "source_ref": _reference(verse_path, specs),
                    "number": verse.get("reference", ""), "fragment": verse.get("fragment", ""),
                    "level": 2, "label": "Verse",
                })
                for unit in verse.findall("unit"):
                    add_unit(unit, ocp_book, version_title, verse_path, specs)

    def add_specs(ocp_book: str, version_title: str, specs: tuple[DivisionSpec, ...]) -> None:
        for index, spec in enumerate(specs, 1):
            inventory["division_specs"].append({
                "ocp_book": ocp_book, "version_title": version_title, "index": index,
                "label": spec.label, "delimiter": spec.delimiter, "text": spec.text,
                "source_id": spec.source_id, "source_type": spec.source_type,
            })

    from .source import is_native_tei, is_separate_morphology

    raw_work_sources: dict[str, str] = {}
    for path in sorted(source_dir.glob("*.xml")):
        if is_separate_morphology(path):
            continue
        data = path.read_bytes()
        if path.name.startswith(".") or not data.strip():
            continue
        source_sha256 = hashlib.sha256(data).hexdigest()
        root = ET.fromstring(data)
        native = is_native_tei(path)
        if native:
            from .deathjos import project
            root = project(root, source_sha256)
        versions = root.findall("version")
        is_legacy = not versions and root.find("text/chapter") is not None
        try:
            validate_source_structure(
                root,
                legacy=is_legacy,
                source_path=path.name,
                source_sha256=source_sha256,
            )
        except SourceStructureError as exc:
            raise InvalidSourceError(str(exc)) from exc
        compact = is_compact_source(root)
        ocp_book = root.get("filename", "")
        if compact:
            ocp_book = ocp_book[:-4]
        # Independently check raw file ownership instead of inheriting the
        # parser/loader's identity assumption, which could conceal a source
        # collision in the source-to-graph semantic parity inventory.
        earlier = raw_work_sources.get(ocp_book)
        if earlier is not None:
            raise InvalidSourceError(
                f"duplicate OCP book filename {ocp_book!r} in "
                f"{earlier} and {path.name}"
            )
        raw_work_sources[ocp_book] = path.name
        inventory["files"].append({"file": path.name, "sha256": source_sha256})
        if versions:
            classified_versions: list[tuple[ET.Element, bool]] = []
            source_versions: list[ET.Element] = []
            for version in versions:
                try:
                    generated = _audit_is_generated_translation_version(version)
                except ValueError as exc:
                    raise InvalidSourceError(f"{path.name}: {exc}") from exc
                classified_versions.append((version, generated))
                if not generated:
                    source_versions.append(version)

            source_signatures = [
                Counter(_raw_translation_unit_identities(version, generated=False))
                for version in source_versions
            ]

            for version, generated in classified_versions:
                version_title = version.get("title", "")
                inventory["versions"].append({
                    "ocp_book": ocp_book,
                    "title": root.get("title", ""),
                    "text_structure": root.get("textStructure", ""),
                    "version_title": version_title,
                    "author": version.get("author", ""),
                    "language": version.get("lang", "") if compact else version.get("language", ""),
                    "fragment": version.get("fragment", ""),
                    "source_file": path.name,
                    "source_sha256": source_sha256,
                    "version_kind": (
                        "generated_translation" if generated else
                        "parallel_translation" if (compact and version.get("id") == "English")
                        or (native and version.get("language") == "English")
                        else "source"
                    ),
                    "source_format": "compact" if compact else "tei" if native else "",
                    "version_source_id": version.get("id", "") if compact else "",
                })

                if generated:
                    identities = _raw_translation_unit_identities(version, generated=True)
                    signature = Counter(identities)
                    candidates = [
                        source
                        for source, source_signature in zip(
                            source_versions, source_signatures, strict=True
                        )
                        if source_signature == signature
                    ]
                    whole_passage = False
                    if (not candidates and path.name == "ElMod.xml"
                            and ocp_book == "ElMod"
                            and source_sha256 == ELMOD_PASSAGE_SHA256
                            and len(source_versions) == 1
                            and version.get("language") in {"English", "French"}):
                        locus = ("Visions 2", "3", "4")
                        if (signature == Counter({(locus, "1"): 1})
                                and source_signatures[0] == Counter(
                                    {(locus, str(i)): 1 for i in range(1, 6)})):
                            candidates = source_versions[:]
                            whole_passage = True
                    common = {
                        "ocp_book": ocp_book,
                        "version_title": version_title,
                        "language": version.get("language", ""),
                        "source_file": path.name,
                    }
                    if len(candidates) != 1:
                        inventory["generated_translation_mapping_failures"].append({
                            **common,
                            "candidate_count": len(candidates),
                        })
                    else:
                        source = candidates[0]
                        inventory["generated_translations"].append({
                            **common,
                            "marker": GENERATED_TRANSLATION_MARKER,
                            "source_version_title": source.get("title", ""),
                            "source_version_language": source.get("language", ""),
                            "unit_count": len(identities),
                            "aligned_unit_count": len(identities),
                            **({"alignment_granularity": "passage"} if whole_passage else {}),
                        })

                if is_wrapped_legacy_version(version):
                    specs = (DivisionSpec("Chapter", ":"), DivisionSpec("Verse", ""))
                else:
                    divisions = version.find("divisions")
                    specs = tuple(
                        DivisionSpec(
                            d.get("title", "") if compact else d.get("label", ""),
                            "" if compact else d.get("delimiter", d.get("Delimiter", "")),
                            "" if compact else _plain_text(d),
                            source_id=d.get("id", "") if compact else "",
                            source_type=d.get("type", "") if compact else "",
                        )
                        for d in (
                            divisions.findall("division")
                            if divisions is not None
                            else []
                        )
                    )
                add_specs(ocp_book, version_title, specs)
                add_manuscripts(version, ocp_book, version_title)
                add_resources(version, ocp_book, version_title)
                text = version.find("text")
                if text is not None:
                    if is_wrapped_legacy_version(version):
                        add_legacy_text(text, ocp_book, version_title, specs)
                    else:
                        for div in text.findall("div"):
                            walk_div(div, ocp_book, version_title, specs, ())
        else:
            version_title = root.get("language", "") or "Default"
            inventory["versions"].append({
                "ocp_book": ocp_book,
                "title": root.get("title", ""),
                "text_structure": root.get("textStructure", ""),
                "version_title": version_title,
                "author": "",
                "language": root.get("language", ""),
                "fragment": "",
                "source_file": path.name,
                "source_sha256": source_sha256,
                "version_kind": "source",
                "source_format": "", "version_source_id": "",
            })
            specs = (DivisionSpec("Chapter", ":"), DivisionSpec("Verse", ""))
            add_specs(ocp_book, version_title, specs)
            add_manuscripts(root, ocp_book, version_title)
            add_resources(root, ocp_book, version_title)
            text = root.find("text")
            if text is not None:
                add_legacy_text(text, ocp_book, version_title, specs)
    return inventory


def _node_index(data: TFData) -> dict[str, list[int]]:
    """Build a deterministic node-type index in one pass over ``otype``."""

    index: dict[str, list[int]] = {}
    for node, kind in data.node_features["otype"].items():
        index.setdefault(kind, []).append(node)
    for nodes in index.values():
        nodes.sort()
    return index


def _nodes(
    data: TFData,
    kind: str,
    node_index: dict[str, list[int]] | None = None,
) -> list[int]:
    if node_index is not None:
        return node_index.get(kind, [])
    return sorted(n for n, value in data.node_features["otype"].items() if value == kind)


def _feature(data: TFData, name: str, node: int, default=""):
    return data.node_features.get(name, {}).get(node, default)


def _graph_inventory(
    data: TFData,
    node_index: dict[str, list[int]] | None = None,
) -> dict:
    inventory = {
        "versions": [], "division_specs": [], "divs": [], "units": [], "readings": [],
        "manuscripts": [], "resources": [], "annotated_words": [],
    }
    for node in _nodes(data, "book", node_index):
        ocp_book = _feature(data, "ocp_book", node)
        version_title = _feature(data, "version_title", node)
        inventory["versions"].append({
            "ocp_book": ocp_book,
            "title": _feature(data, "title", node),
            "text_structure": _feature(data, "text_structure", node),
            "version_title": version_title,
            "author": _feature(data, "author", node),
            "language": _feature(data, "language", node),
            "fragment": _feature(data, "version_fragment", node),
            "source_file": _feature(data, "source_file", node),
            "source_sha256": _feature(data, "source_sha256", node),
            "version_kind": _feature(data, "version_kind", node, "source"),
            "source_format": _feature(data, "source_format", node),
            "version_source_id": _feature(data, "version_source_id", node),
        })
        labels = json.loads(_feature(data, "division_labels", node, "[]"))
        delimiters = json.loads(_feature(data, "division_delimiters", node, "[]"))
        texts = json.loads(_feature(data, "division_texts", node, "[]"))
        source_ids = json.loads(_feature(data, "division_source_ids", node, "[]"))
        source_types = json.loads(_feature(data, "division_source_types", node, "[]"))
        for index, label in enumerate(labels, 1):
            inventory["division_specs"].append({
                "ocp_book": ocp_book, "version_title": version_title, "index": index,
                "label": label, "delimiter": delimiters[index - 1] if index <= len(delimiters) else "",
                "text": texts[index - 1] if index <= len(texts) else "",
                "source_id": source_ids[index - 1] if index <= len(source_ids) else "",
                "source_type": source_types[index - 1] if index <= len(source_types) else "",
            })
    for node in _nodes(data, "div", node_index):
        inventory["divs"].append({
            "ocp_book": _feature(data, "ocp_book", node),
            "version_title": _feature(data, "version_title", node),
            "source_ref": _feature(data, "source_ref", node),
            "number": _feature(data, "div_number", node),
            "fragment": _feature(data, "div_fragment", node),
            "level": _feature(data, "div_level", node, 0),
            "label": _feature(data, "div_label", node),
        })
    for node in _nodes(data, "unit", node_index):
        inventory["units"].append({
            "ocp_book": _feature(data, "ocp_book", node),
            "version_title": _feature(data, "version_title", node),
            "source_ref": _feature(data, "source_ref", node),
            "unit_id": _feature(data, "unit_id", node), "group": _feature(data, "group", node, "0"),
            "parallel": _feature(data, "parallel", node), "linebreak": _feature(data, "unit_linebreak", node),
        })
    witness_edges = data.edge_features.get("witness", {})
    for node in _nodes(data, "reading", node_index):
        witnesses = sorted(_feature(data, "ms_abbrev", target) for target in witness_edges.get(node, set()))
        inventory["readings"].append({
            "ocp_book": _feature(data, "ocp_book", node),
            "version_title": _feature(data, "version_title", node),
            "source_ref": _feature(data, "source_ref", node), "unit_id": _feature(data, "unit_id", node),
            "option": _feature(data, "reading_option_source", node), "mss": _feature(data, "mss", node),
            "witnesses": witnesses, "linebreak": _feature(data, "linebreak", node),
            "indent": _feature(data, "indent", node), "text": _feature(data, "reading_text", node),
            "xml": _feature(data, "reading_xml", node), "primary": _feature(data, "is_primary", node, 0) == 1,
        })
    for node in _nodes(data, "manuscript", node_index):
        if _feature(data, "undefined_manuscript", node, 0) == 1:
            continue
        inventory["manuscripts"].append({
            "ocp_book": _feature(data, "ocp_book", node), "version_title": _feature(data, "version_title", node),
            "abbrev": _feature(data, "ms_abbrev", node), "language": _feature(data, "ms_language", node),
            "show": _feature(data, "ms_show", node), "name": _feature(data, "ms_name", node),
            "name_xml": _feature(data, "ms_name_xml", node),
            "bibliography": json.loads(_feature(data, "bibliography", node, "[]")),
            "bibliography_xml": json.loads(_feature(data, "bibliography_xml", node, "[]")),
        })
    for node in _nodes(data, "resource", node_index):
        inventory["resources"].append({
            "ocp_book": _feature(data, "ocp_book", node), "version_title": _feature(data, "version_title", node),
            "name": _feature(data, "resource_name", node),
            "info": json.loads(_feature(data, "resource_info", node, "[]")),
            "url": _feature(data, "resource_url", node),
        })
    for node in sorted(data.node_features.get("w_annotated", {})):
        inventory["annotated_words"].append({
            "ocp_book": _feature(data, "ocp_book", node), "version_title": _feature(data, "version_title", node),
            "source_ref": _feature(data, "source_ref", node), "unit_id": _feature(data, "unit_id", node),
            "option": _feature(data, "reading_option_source", node), "text": _feature(data, "g_word_utf8", node),
            "morph": _feature(data, "morph", node), "lex": _feature(data, "lex", node),
            "style": _feature(data, "style", node), "lang": _feature(data, "w_lang", node),
        })
    return inventory


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u200b", "")).strip()


def _reconstruction_checks(
    data: TFData,
    node_index: dict[str, list[int]] | None = None,
) -> tuple[bool, bool]:
    reading_to_variants: dict[int, list[int]] = {}
    for variant, targets in data.edge_features.get("variant_word_of", {}).items():
        for reading in targets:
            reading_to_variants.setdefault(reading, []).append(variant)
    primary_ok = alternative_ok = True
    for reading in _nodes(data, "reading", node_index):
        expected = _normalize(str(_feature(data, "reading_text", reading)))
        if _feature(data, "is_primary", reading, 0) == 1:
            slots = sorted(data.edge_features["oslots"].get(reading, set()))
            actual = "".join(
                f"{_feature(data, 'prefix_utf8', slot)}{_feature(data, 'g_word_utf8', slot)}{_feature(data, 'trailer_utf8', slot)}"
                for slot in slots if _feature(data, "is_gap", slot, 0) != 1
            )
            primary_ok = primary_ok and _normalize(actual) == expected
        else:
            variants = sorted(reading_to_variants.get(reading, []), key=lambda n: int(_feature(data, "variant_position", n, 0)))
            actual = "".join(
                f"{_feature(data, 'prefix_utf8', node)}{_feature(data, 'g_word_utf8', node)}{_feature(data, 'trailer_utf8', node)}"
                for node in variants
            )
            alternative_ok = alternative_ok and _normalize(actual) == expected
    return primary_ok, alternative_ok


def _parent_linkage_ok(
    data: TFData,
    node_index: dict[str, list[int]] | None = None,
) -> bool:
    parent = data.edge_features.get("parent", {})
    div_nodes = set(_nodes(data, "div", node_index))
    for unit in _nodes(data, "unit", node_index):
        targets = parent.get(unit, set())
        if len(targets) != 1:
            return False
        target = next(iter(targets))
        if target not in div_nodes:
            return False
        div_ref = _feature(data, "source_ref", target)
        unit_ref = _feature(data, "source_ref", unit)
        if unit_ref == div_ref:
            continue
        if _feature(data, "source_format", unit) != "compact":
            return False
        # Compact XML locates a unit by its unique `unit/@id`, while the
        # parent div carries only the fragment number. Both source identities
        # are preserved independently without inventing a nested source div.
        try:
            parent_parts = json.loads(_feature(data, "source_ref_parts", target, "[]"))
            unit_parts = json.loads(_feature(data, "source_ref_parts", unit, "[]"))
        except (ValueError, TypeError):
            return False
        if (
            not isinstance(parent_parts, list)
            or not isinstance(unit_parts, list)
            or len(unit_parts) != len(parent_parts) + 1
            or unit_parts[:-1] != parent_parts
            or unit_parts[-1] != unit_ref
            or unit_ref != _feature(data, "unit_id", unit)
        ):
            return False
    return True


def build_conversion_report(source_dir: str | Path, books: list[Book], data: TFData) -> dict:
    """Return the canonical semantic parity report through the legacy entry point.

    The import is intentionally lazy because :mod:`semantic_audit` imports this
    module for low-level inventory helpers.
    """

    from .semantic_audit import build_conversion_report as semantic_report

    return semantic_report(source_dir, books, data)


def write_conversion_report(report: dict, path: str | Path) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
