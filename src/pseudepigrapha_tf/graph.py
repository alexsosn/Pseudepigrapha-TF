from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Iterable

from .model import Book, Div, DivisionSpec, Reading, Token, Unit, Version
from .provenance import corpus_license_metadata
from .release_identity import CONVERTER_VERSION, TF_DATA_VERSION

INT_FEATURES = {
    "tei_order", "tei_has_gap",
    "chapter_index", "div_index", "div_level", "historical_ocp_doc_id", "is_empty_div", "is_gap",
    "is_metadata_only", "is_missing_unit_id", "is_omission", "is_primary", "is_source_anomaly",
    "manuscript_index", "reading_index", "reading_option", "resource_index", "section_occurrence",
    "source_child_index", "synthetic_witness", "token_count", "undefined_manuscript", "unit_index",
    "variant_position", "verse_index", "w_annotated",
}

FEATURE_DESCRIPTIONS = {
    "author": "upstream author or editor attribution for the OCP version",
    "bibliography": "JSON array of plain-text bibliography entries declared for an OCP manuscript",
    "bibliography_xml": "JSON array preserving the mixed-XML bibliography entries declared for an OCP manuscript",
    "book": "BHSA-compatible book section identifier; one OCP version is one TF book",
    "boundary_utf8": "deterministic separator inserted between OCP units",
    "chapter": "BHSA-compatible chapter label; compound parent path for deep OCP references",
    "chapter_index": "1-based chapter occurrence index within one OCP version",
    "div_fragment": "literal upstream div/@fragment value",
    "div_index": "1-based source-order index of a div among sibling divs",
    "div_label": "upstream division-level label declared by the OCP version",
    "div_level": "1-based nesting depth of the preserved upstream div",
    "div_number": "literal upstream div/@number identifier",
    "div_path": "slash-joined sequence of upstream div numbers for the preserved div",
    "division_delimiters": "JSON array of upstream reference delimiters declared by the OCP version",
    "division_labels": "JSON array of upstream division labels declared by the OCP version",
    "division_texts": "JSON array of upstream division display texts declared by the OCP version",
    "ellipsis_text": "text content of an upstream <elipsis> structural omission marker",
    "g_word_utf8": "Unicode surface form, following the BHSA feature name",
    "generated_language": "target language recorded on the generated translation TF book",
    "generation_marker": "explicit upstream generated-translation provenance marker on the generated TF book",
    "generation_method": "upstream generation method recorded on the generated TF book",
    "generation_model": "upstream model recorded on the generated TF book for the pinned generated translation layer",
    "group": "literal upstream unit/@group value",
    "indent": "literal upstream reading indentation attribute",
    "is_empty_div": "1 for an empty source div preserved inside a textual OCP version; oslots is a technical anchor only",
    "is_gap": "1 for an anchor slot created for an empty primary reading",
    "is_metadata_only": "1 for metadata attached to an upstream version with no textual units",
    "is_missing_unit_id": "1 when the upstream unit explicitly has an empty id and no id is inferred",
    "is_omission": "1 when an OCP reading has no textual content",
    "is_primary": "1 for the reading selected as the primary text of its OCP unit",
    "is_source_anomaly": "1 for a preserved upstream structure or identity anomaly",
    "language": "effective language of the OCP version or token",
    "lex": "literal upstream lexical annotation on an OCP word when present",
    "linebreak": "literal upstream reading linebreak attribute",
    "manuscript_index": "1-based source-order index of a declared manuscript within an OCP version",
    "morph": "literal upstream morphological annotation on an OCP word when present",
    "ms_abbrev": "literal upstream manuscript abbreviation or preserved undeclared witness token",
    "ms_language": "literal upstream manuscript language value",
    "ms_name": "plain-text manuscript name derived from the upstream manuscript element",
    "ms_name_xml": "mixed XML content preserving the upstream manuscript name",
    "ms_show": "literal upstream manuscript show/display attribute",
    "mss": "literal upstream reading witness-list string",
    "ocp_book": "stable OCP work identifier derived from the source filename",
    "otype": "Text-Fabric node type (word slots and non-slot structural/metadata node types)",
    "parallel": "literal upstream unit/@parallel value",
    "prefix_utf8": "Unicode material preceding a word inside its OCP reading",
    "reading_index": "1-based source-order index of a reading within an OCP unit",
    "reading_option": "numeric reading option used by the converter for ordering and query ergonomics",
    "reading_option_source": "literal OCP reading/@option before numeric normalization",
    "reading_text": "plain-text content of the preserved OCP reading",
    "reading_xml": "mixed XML content inside the OCP reading",
    "resource_index": "1-based source-order index of a resource within an OCP version",
    "resource_info": "JSON array preserving upstream resource information strings",
    "resource_name": "literal upstream resource name",
    "resource_url": "literal upstream resource URL",
    "section_occurrence": "1-based occurrence of the exact upstream section address within an OCP version",
    "source_child_index": "1-based position of a preserved source child element within its parent",
    "source_file": "stable source path relative to the supplied OCP docs directory",
    "source_ref": "full OCP reference using every division and declared delimiter",
    "source_ref_parts": "JSON array of source division identifiers",
    "source_sha256": "SHA-256 digest of source XML bytes",
    "source_tag": "literal upstream XML element name",
    "style": "literal upstream style annotation on an OCP word when present",
    "synthetic_witness": "1 for a source-declared synthetic provenance witness rather than a historical manuscript",
    "text_structure": "literal upstream work text-structure declaration",
    "title": "upstream OCP work title",
    "token_count": "number of parsed word tokens in the preserved reading",
    "trailer_utf8": "Unicode material following a word inside its OCP reading",
    "undefined_manuscript": "1 for a citation-only manuscript node synthesized from an undeclared upstream witness abbreviation",
    "unit_id": "literal upstream unit/@id identifier; may be empty only for explicitly validated source anomalies",
    "unit_index": "1-based source-order index of a unit within an OCP version",
    "unit_linebreak": "literal upstream unit linebreak attribute",
    "variant_position": "1-based token position inside a non-primary reading",
    "verse": "BHSA-compatible verse label; later duplicate upstream addresses receive a technical ~N suffix",
    "verse_index": "1-based verse occurrence index within one OCP version",
    "version_fragment": "literal upstream version/@fragment value",
    "version_id": "stable converter identifier for the exact upstream version owning this node",
    "version_kind": "source, parallel_translation or generated_translation classification on version-owned TF nodes",
    "source_format": "source XML dialect, compact for source-declared 2026 compact editions",
    "version_source_id": "literal compact OCP version/@id, distinct from TF version_id",
    "division_source_ids": "JSON array of literal compact OCP division/@id values",
    "division_source_types": "JSON array of literal compact OCP division/@type values",
    "version_title": "literal upstream OCP version title",
    "w_annotated": "1 when the upstream OCP word explicitly carries annotation markup",
    "w_lang": "literal OCP <w>/@lang when present",
}

EDGE_DESCRIPTIONS = {
    "oslots": "Text-Fabric support edge from each non-slot node to occupied or technical-anchor word slots; technical anchors are not scholarly containment claims",
    "parent": "OCP structural parent relation from div/unit/ellipsis/orphan_reading nodes to div",
    "reading_of": "reading node to its OCP unit",
    "variant_word_of": "variant_word node to its reading",
    "witness": "reading/orphan_reading node to cited manuscript nodes",
    "manuscript_of": "manuscript node to its TF book/version",
    "resource_of": "resource node to its TF book/version",
    "translation_of": "source-linked generated or parallel translation TF book to its exact source-version TF book",
    "translation_unit_of": "source-linked generated or parallel translation unit to occurrence-aligned source unit",
    "translation_passage_of": "whole-passage generated translation unit to the source apparatus units collectively covered by it",
}

EDGE_FEATURE_CONTRACTS = {
    "oslots": {
        "sourceTypes": frozenset(),
        "targetTypes": frozenset({"word"}),
        "cardinality": "one or more",
        "technicalSupport": True,
        "corpusDependent": False,

        "cardinalityRules": (),
    },
    "parent": {
        "sourceTypes": frozenset({"div", "unit", "ellipsis", "orphan_reading"}),
        "targetTypes": frozenset({"div"}),
        "cardinality": "type-dependent",
        "technicalSupport": False,
        "corpusDependent": True,

        "cardinalityRules": (
            (frozenset({"unit", "ellipsis", "orphan_reading"}), 1, 1, "exactly 1"),
            (frozenset({"div"}), 0, 1, "at most 1"),
        ),
    },
    "reading_of": {
        "sourceTypes": frozenset({"reading"}), "targetTypes": frozenset({"unit"}),
        "cardinality": "exactly 1", "technicalSupport": False,
        "corpusDependent": True,

        "cardinalityRules": ((frozenset({"reading"}), 1, 1, "exactly 1"),),
    },
    "variant_word_of": {
        "sourceTypes": frozenset({"variant_word"}), "targetTypes": frozenset({"reading"}),
        "cardinality": "exactly 1", "technicalSupport": False,
        "corpusDependent": True,

        "cardinalityRules": ((frozenset({"variant_word"}), 1, 1, "exactly 1"),),
    },
    "witness": {
        "sourceTypes": frozenset({"reading", "orphan_reading"}), "targetTypes": frozenset({"manuscript"}),
        "cardinality": "zero or more", "technicalSupport": False,
        "corpusDependent": False,
 "cardinalityRules": (),
    },
    "manuscript_of": {
        "sourceTypes": frozenset({"manuscript"}), "targetTypes": frozenset({"book", "version_metadata"}),
        "cardinality": "exactly 1", "technicalSupport": False,
        "corpusDependent": False,

        "cardinalityRules": ((frozenset({"manuscript"}), 1, 1, "exactly 1"),),
    },
    "resource_of": {
        "sourceTypes": frozenset({"resource"}), "targetTypes": frozenset({"book", "version_metadata"}),
        "cardinality": "exactly 1", "technicalSupport": False,
        "corpusDependent": True,

        "cardinalityRules": ((frozenset({"resource"}), 1, 1, "exactly 1"),),
    },
    "translation_of": {
        "sourceTypes": frozenset({"book"}), "targetTypes": frozenset({"book"}),
        "cardinality": "exactly 1", "technicalSupport": False,
        "corpusDependent": True,

        "sourceQualifier": "version_kind=generated_translation|parallel_translation", "minTargets": 1, "maxTargets": 1,
        "cardinalityRules": (),
    },
    "translation_passage_of": {
        "sourceTypes": frozenset({"unit"}), "targetTypes": frozenset({"unit"}),
        "cardinality": "one or more", "technicalSupport": False,
        "corpusDependent": True,
        "cardinalityRules": (),
    },
    "translation_unit_of": {
        "sourceTypes": frozenset({"unit"}), "targetTypes": frozenset({"unit"}),
        "cardinality": "exactly 1", "technicalSupport": False,
        "corpusDependent": True,

        "sourceQualifier": "version_kind=generated_translation|parallel_translation", "minTargets": 1, "maxTargets": 1,
        "cardinalityRules": (),
    },
}

_EDGE_TYPE_CONTRACTS = {
    name: (contract["sourceTypes"], contract["targetTypes"])
    for name, contract in EDGE_FEATURE_CONTRACTS.items()
    if name != "oslots"
}
_EDGE_CARDINALITY_CONTRACTS = tuple(
    (name, source_types, minimum, maximum, expected)
    for name, contract in EDGE_FEATURE_CONTRACTS.items()
    for source_types, minimum, maximum, expected in contract["cardinalityRules"]
)


@dataclass
class TFData:
    node_features: dict[str, dict[int, str | int]]
    edge_features: dict[str, dict[int, set[int]]]
    metadata: dict[str, dict[str, str]]
    warnings: list[str] = field(default_factory=list)

    @property
    def max_slot(self) -> int:
        return max((n for n, k in self.node_features.get("otype", {}).items() if k == "word"), default=0)

    @property
    def max_node(self) -> int:
        return max(self.node_features.get("otype", {}), default=0)

    @property
    def oslots_edge_count(self) -> int:
        return sum(len(v) for v in self.edge_features.get("oslots", {}).values())

    def validate(self) -> list[str]:
        otype = self.node_features.get("otype", {})
        if not otype:
            return ["missing otype"]
        errors: list[str] = []

        # These properties scan the complete otype feature. Compute each bound
        # exactly once: using self.max_slot inside an edge generator turns this
        # otherwise-linear validation into O(nodes * oslots_edges).
        max_slot = self.max_slot
        max_node = self.max_node
        nodes = set(range(1, max_node + 1))
        nodes_by_type: dict[str, list[int]] = {}
        for node in range(1, max_node + 1):
            kind = otype.get(node)
            if kind is not None:
                nodes_by_type.setdefault(kind, []).append(node)

        if set(otype) != nodes:
            errors.append("otype node ids are not contiguous from 1")
        if any(otype.get(n) != "word" for n in range(1, max_slot + 1)):
            errors.append("word slots are not the first contiguous nodes")
        if any(otype.get(n) == "word" for n in range(max_slot + 1, max_node + 1)):
            errors.append("word slot found after non-slot nodes")

        # Text-Fabric indexes each non-slot type through its min/max node range.
        # Nodes of the same type therefore have to form one contiguous block;
        # interleaving types can make TF interpret unrelated nodes as sections.
        for kind, typed in sorted(nodes_by_type.items()):
            if kind == "word":
                continue
            typed = [node for node in typed if node > max_slot]
            if typed and typed != list(range(typed[0], typed[-1] + 1)):
                errors.append(f"non-slot node type {kind} does not occupy one contiguous node-id range")

        oslots = self.edge_features.get("oslots", {})
        if set(oslots) != set(range(max_slot + 1, max_node + 1)):
            errors.append("oslots does not map every non-slot node exactly once")
        if any(not slots for slots in oslots.values()):
            errors.append("oslots contains empty support for non-slot node")
        if any(not 1 <= s <= max_slot for slots in oslots.values() for s in slots):
            errors.append("oslots points outside slot range")
        for feature, values in self.edge_features.items():
            if feature == "oslots":
                continue
            if any(src not in nodes or any(dst not in nodes for dst in dsts) for src, dsts in values.items()):
                errors.append(f"edge feature {feature} refers to unknown nodes")

            contract = _EDGE_TYPE_CONTRACTS.get(feature)
            if contract is None:
                continue
            allowed_sources, allowed_targets = contract
            for source, targets in values.items():
                source_type = otype.get(source)
                if source_type is not None and source_type not in allowed_sources:
                    expected = ", ".join(sorted(allowed_sources))
                    errors.append(
                        f"edge feature {feature} source {source} has type {source_type}; expected one of {expected}"
                    )
                for target in targets:
                    target_type = otype.get(target)
                    if target_type is not None and target_type not in allowed_targets:
                        expected = ", ".join(sorted(allowed_targets))
                        errors.append(
                            f"edge feature {feature} target {target} has type {target_type}; expected one of {expected}"
                        )

        for feature, source_types, minimum, maximum, expected in _EDGE_CARDINALITY_CONTRACTS:
            values = self.edge_features.get(feature, {})
            for source_type in source_types:
                for source in nodes_by_type.get(source_type, ()):
                    count = len(values.get(source, set()))
                    if count < minimum or count > maximum:
                        errors.append(
                            f"edge feature {feature} source {source} has type {source_type} with {count} targets; "
                            f"expected {expected}"
                        )
        return errors


@dataclass
class _Node:
    key: str
    kind: str
    slots: set[int]
    features: dict[str, str | int]


class _Builder:
    def __init__(self) -> None:
        self.next_slot = 1
        self.slot_features: dict[str, dict[int, str | int]] = {}
        self.objects: list[_Node] = []
        self.by_key: dict[str, _Node] = {}
        self.edges: list[tuple[str, str, str]] = []
        self.warnings: list[str] = []

    def slot(self, **features: str | int | None) -> int:
        node = self.next_slot
        self.next_slot += 1
        for name, value in features.items():
            if value not in (None, ""):
                self.slot_features.setdefault(name, {})[node] = value
        return node

    def set_slot_feature(self, node: int, name: str, value: str | int | None) -> None:
        if value not in (None, ""):
            self.slot_features.setdefault(name, {})[node] = value

    def node(self, key: str, kind: str, slots: Iterable[int], **features: str | int | None) -> str:
        if key in self.by_key:
            raise ValueError(f"duplicate graph object key: {key}")
        clean = {k: v for k, v in features.items() if v not in (None, "")}
        obj = _Node(key, kind, set(slots), clean)
        self.objects.append(obj)
        self.by_key[key] = obj
        return key

    def edge(self, feature: str, source: str, target: str) -> None:
        self.edges.append((feature, source, target))

    def finalize(self, *, upstream_repository: str, upstream_commit: str, converter_version: str) -> TFData:
        max_slot = self.next_slot - 1
        features = {name: dict(values) for name, values in self.slot_features.items()}
        otype = {n: "word" for n in range(1, max_slot + 1)}
        key_to_node: dict[str, int] = {}
        oslots: dict[int, set[int]] = {}

        # Text-Fabric's derived indexes use the first/last node id of each
        # non-slot otype as that type's support range. Build insertion-ordered
        # buckets in one global pass so first-seen kind order and source creation
        # order within each kind remain deterministic without repeated rescans.
        objects_by_kind: dict[str, list[_Node]] = {}
        for obj in self.objects:
            objects_by_kind.setdefault(obj.kind, []).append(obj)
        ordered_objects: list[_Node] = []
        for objects in objects_by_kind.values():
            ordered_objects.extend(objects)

        for node_id, obj in enumerate(ordered_objects, max_slot + 1):
            key_to_node[obj.key] = node_id
            otype[node_id] = obj.kind
            oslots[node_id] = set(obj.slots)
            for name, value in obj.features.items():
                features.setdefault(name, {})[node_id] = value
        features["otype"] = otype
        edges: dict[str, dict[int, set[int]]] = {"oslots": oslots}
        for feature, source, target in self.edges:
            edges.setdefault(feature, {}).setdefault(key_to_node[source], set()).add(key_to_node[target])
        data = TFData(
            features,
            edges,
            _metadata(features, edges, upstream_repository, upstream_commit, converter_version),
            self.warnings,
        )
        failures = data.validate()
        if failures:
            raise ValueError("invalid generated Text-Fabric graph: " + "; ".join(failures))
        return data


def _metadata(node_features, edge_features, repo: str, commit: str, converter_version: str):
    generic = {
        "dataset": "Pseudepigrapha-TF",
        "datasetName": "Online Critical Pseudepigrapha Text-Fabric conversion",
        "source": "Online Critical Pseudepigrapha",
        "sourceUrl": repo,
        "upstreamRepository": repo,
        "version": TF_DATA_VERSION,
        "converterVersion": converter_version,
        "writtenBy": "Pseudepigrapha-TF converter",
    }
    if commit:
        generic["upstreamCommit"] = commit
    generic.update(corpus_license_metadata(repo, commit))
    meta = {
        "": generic,
        "otext": {
            "sectionTypes": "book,chapter,verse",
            "sectionFeatures": "book,chapter,verse",
            "fmt:text-orig-full": "{prefix_utf8}{g_word_utf8}{trailer_utf8}{boundary_utf8}",
            "fmt:reading-default": "{reading_text}",
            "fmt:variant_word-default": "{prefix_utf8}{g_word_utf8}{trailer_utf8}",
            "fmt:manuscript-default": "{ms_abbrev}",
            "fmt:resource-default": "{resource_name}",
        },
    }
    for feature in node_features:
        meta[feature] = {
            "valueType": "int" if feature in INT_FEATURES else "str",
            "description": FEATURE_DESCRIPTIONS.get(feature, f"OCP/TF feature {feature}"),
        }
    for feature in edge_features:
        meta[feature] = {"valueType": "str", "description": EDGE_DESCRIPTIONS.get(feature, feature)}
    return meta


def _slug(value: str) -> str:
    out, sep = [], False
    for char in value.strip():
        if char.isalnum():
            out.append(char)
            sep = False
        elif not sep:
            out.append("_")
            sep = True
    return "".join(out).strip("_") or "version"


def _book_ids(book: Book) -> list[str]:
    if len(book.versions) == 1:
        return [book.filename]
    seen: dict[str, int] = {}
    result: list[str] = []
    for version in book.versions:
        base = f"{book.filename}__{_slug(version.title)}"
        seen[base] = seen.get(base, 0) + 1
        result.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
    return result


def _option(reading: Reading, fallback: int) -> int:
    try:
        return int(reading.option)
    except (TypeError, ValueError):
        return fallback


def _common(book: Book, version: Version) -> dict[str, str]:
    return {"ocp_book": book.filename, "version_title": version.title}


def _reference(path: tuple[str, ...], specs: tuple[DivisionSpec, ...]) -> str:
    parts: list[str] = []
    for index, value in enumerate(path):
        parts.append(value)
        if index < len(path) - 1:
            parts.append(specs[index].delimiter if index < len(specs) else "/")
    return "".join(parts)


def _ref_features(path: tuple[str, ...], specs: tuple[DivisionSpec, ...]) -> dict[str, str]:
    return {"source_ref": _reference(path, specs), "source_ref_parts": json.dumps(path, ensure_ascii=False)}


def _surface(token: Token, book: Book, version: Version, unit: Unit, reading: Reading,
             option: int, ref_features: dict[str, str]) -> dict:
    return {
        "g_word_utf8": token.text,
        "trailer_utf8": token.trailer,
        "prefix_utf8": token.prefix,
        "language": token.lang or version.language,
        "w_lang": token.lang,
        "lex": token.lex,
        "morph": token.morph,
        "style": token.style,
        "w_annotated": 1 if token.annotated else None,
        "ocp_book": book.filename,
        "version_title": version.title,
        "unit_id": unit.unit_id,
        "reading_option": option,
        "reading_option_source": reading.option,
        **ref_features,
    }


def _boundary(linebreak: str) -> str:
    value = (linebreak or "").strip().lower()
    if value == "doublefollowing":
        return "\n\n"
    if value:
        return "\n"
    return ""


def _add_unit(builder: _Builder, book: Book, version: Version, vkey: str, unit: Unit, index: int,
              manuscripts: dict[str, str], path: tuple[str, ...], specs: tuple[DivisionSpec, ...],
              parent_div: str, endings: list[tuple[int, str]]) -> set[int]:
    if not unit.readings:
        raise ValueError(f"{book.filename}/{version.title}: unit {unit.unit_id!r} has no readings")
    ref_features = _ref_features(path, specs)
    if version.source_format == "compact":
        # The source's exact unit citation is unit/@id ("2.7"), not merely
        # its containing div number ("2"). Preserve the parent on the edge.
        ref_features = {
            "source_ref": unit.unit_id,
            "source_ref_parts": json.dumps([*path, unit.unit_id], ensure_ascii=False),
        }
    pidx = next((i for i, r in enumerate(unit.readings) if r.option == "0"), 0)
    if unit.readings[pidx].option != "0":
        builder.warnings.append(
            f"{book.filename}/{version.title} unit {unit.unit_id}: no option=0; using first reading as primary"
        )
    primary = unit.readings[pidx]
    poption = _option(primary, pidx)
    ordered = [
        builder.slot(**_surface(t, book, version, unit, primary, poption, ref_features))
        for t in primary.tokens
    ]
    if not ordered:
        ordered = [builder.slot(
            is_gap=1, language=version.language, ocp_book=book.filename, version_title=version.title,
            unit_id=unit.unit_id, reading_option=poption, reading_option_source=primary.option,
            **ref_features,
        )]
    slots = set(ordered)
    ukey = f"{vkey}:unit:{index}"
    builder.node(
        ukey, "unit", slots, **_common(book, version), **ref_features,
        unit_id=unit.unit_id, unit_index=index, group=unit.group, parallel=unit.parallel,
        unit_linebreak=unit.linebreak,
        source_format=version.source_format,
    )
    builder.edge("parent", ukey, parent_div)

    for ridx, reading in enumerate(unit.readings, 1):
        option = _option(reading, ridx - 1)
        primary_flag = ridx - 1 == pidx
        rkey = f"{ukey}:reading:{ridx}"
        builder.node(
            rkey, "reading", slots, **_common(book, version), **ref_features,
            unit_id=unit.unit_id, reading_option=option, reading_option_source=reading.option,
            reading_index=ridx, reading_text=reading.text, reading_xml=reading.content_xml,
            mss=reading.mss_raw.strip(), linebreak=reading.linebreak, indent=reading.indent,
            token_count=len(reading.tokens), is_omission=1 if not reading.text else None,
            is_primary=1 if primary_flag else None,
        )
        builder.edge("reading_of", rkey, ukey)
        for abbrev in reading.witnesses:
            mkey = manuscripts.get(abbrev)
            if mkey is None:
                mkey = f"{vkey}:ms:undefined:{_slug(abbrev)}"
                if mkey not in builder.by_key:
                    builder.node(
                        mkey, "manuscript", (), **_common(book, version),
                        ms_abbrev=abbrev, undefined_manuscript=1,
                    )
                    builder.warnings.append(
                        f"{book.filename}/{version.title}: reading cites undeclared manuscript {abbrev!r}"
                    )
                manuscripts[abbrev] = mkey
            builder.edge("witness", rkey, mkey)
        if not primary_flag:
            anchor = {ordered[0]}
            for pos, token in enumerate(reading.tokens, 1):
                wkey = f"{rkey}:word:{pos}"
                surface = _surface(token, book, version, unit, reading, option, ref_features)
                surface.pop("ocp_book", None)
                surface.pop("version_title", None)
                builder.node(
                    wkey, "variant_word", anchor, **_common(book, version), **surface,
                    variant_position=pos,
                )
                builder.edge("variant_word_of", wkey, rkey)
    endings.append((ordered[-1], primary.linebreak or unit.linebreak))
    return slots


def _add_version(builder: _Builder, book: Book, version: Version, book_id: str,
                 book_index: int, version_index: int) -> dict[str, str]:
    vkey = f"book:{book_index}:version:{version_index}"
    manuscripts: dict[str, str] = {}
    declared_manuscript_keys: list[str] = []
    for midx, ms in enumerate(version.manuscripts, 1):
        key = f"{vkey}:ms:{midx}"
        if ms.abbrev and ms.abbrev in manuscripts:
            raise ValueError(
                f"{book.filename}/{version.title}: duplicate manuscript abbreviation {ms.abbrev!r}"
            )
        if ms.abbrev:
            manuscripts[ms.abbrev] = key
        builder.node(
            key, "manuscript", (), **_common(book, version), ms_abbrev=ms.abbrev,
            ms_name=ms.name, ms_name_xml=ms.name_xml, ms_language=ms.language, ms_show=ms.show,
            bibliography=json.dumps(ms.bibliography, ensure_ascii=False),
            bibliography_xml=json.dumps(ms.bibliography_xml, ensure_ascii=False),
            manuscript_index=midx,
        )
        declared_manuscript_keys.append(key)

    specs = version.divisions
    version_slots: set[int] = set()
    unit_counter = chapter_counter = verse_counter = div_serial = 0
    endings: list[tuple[int, str]] = []
    chapter_level = max(1, len(specs) - 1)
    verse_level = max(1, len(specs))
    section_occurrences: dict[tuple[str, str], int] = {}
    empty_div_parents: dict[str, str | None] = {}
    # For a three-or-more-level source, some textual units can occur directly
    # under the chapter-level div (T12P's patriarch/Title). Group sibling
    # shallow leaves under one projected TF chapter without creating an OCP div.
    shallow_chapters: dict[tuple[str, ...], str] = {}

    def normalized_verse(dpath: tuple[str, ...]) -> tuple[str, int]:
        source_verse = dpath[-1]
        chapter = "1" if len(specs) == 1 else _reference(dpath[:-1], specs)
        key = (chapter, source_verse)
        occurrence = section_occurrences.get(key, 0) + 1
        section_occurrences[key] = occurrence
        if occurrence == 1:
            return source_verse, occurrence
        label = f"{source_verse}~{occurrence}"
        builder.warnings.append(
            f"{book.filename}/{version.title}: duplicate source section "
            f"{_reference(dpath, specs)!r}; exposed as TF {chapter}:{label} while preserving source_ref"
        )
        return label, occurrence

    def visit(div: Div, level: int, sibling: int, path: tuple[str, ...], parent: str | None) -> set[int]:
        nonlocal unit_counter, chapter_counter, verse_counter, div_serial
        div_serial += 1
        dpath = path + (div.number,)
        dkey = f"{vkey}:div:{div_serial}"
        slots: set[int] = set()
        child_slots: set[int] = set()
        own_slots: set[int] = set()
        child_index = 0
        for item in div.items:
            if isinstance(item, Div):
                child_index += 1
                nested = visit(item, level + 1, child_index, dpath, dkey)
                child_slots.update(nested)
                slots.update(nested)
            else:
                unit_counter += 1
                direct = _add_unit(
                    builder, book, version, vkey, item, unit_counter, manuscripts,
                    dpath, specs, dkey, endings,
                )
                own_slots.update(direct)
                slots.update(direct)
                if version.source_format == "compact":
                    if level != 1 or not isinstance(item, Unit):
                        raise ValueError("compact sections require direct units in one-level divs")
                    verse_counter += 1
                    chapter_name = div.number
                    verse_name = item.unit_id
                    address = (chapter_name, verse_name)
                    occurrence = section_occurrences.get(address, 0) + 1
                    section_occurrences[address] = occurrence
                    if occurrence != 1:
                        raise ValueError(f"duplicate compact TF unit section {address!r}")
                    builder.node(
                        f"{dkey}:unit-verse:{unit_counter}", "verse", direct,
                        **_common(book, version),
                        source_ref=item.unit_id,
                        source_ref_parts=json.dumps([div.number, item.unit_id], ensure_ascii=False),
                        verse=verse_name, verse_index=verse_counter,
                        section_occurrence=occurrence,
                    )
        label = specs[level - 1].label if level <= len(specs) else ""
        is_empty = not slots
        builder.node(
            dkey, "div", slots, **_common(book, version), **_ref_features(dpath, specs),
            div_number=div.number, div_level=level, div_label=label,
            div_fragment=div.fragment, div_path="/".join(dpath), div_index=sibling,
            is_empty_div=1 if is_empty else None,
        )
        if is_empty:
            empty_div_parents[dkey] = parent
        if parent:
            builder.edge("parent", dkey, parent)

        # A structurally empty source div is preserved above, but it does not
        # assert a textual section. Creating a chapter/verse here would invent a
        # passage that OCP does not actually supply.
        if slots:
            if len(specs) == 1 and level == 1:
                if version.source_format == "compact":
                    chapter_counter += 1
                    builder.node(
                        f"{dkey}:chapter", "chapter", slots, **_common(book, version),
                        **_ref_features(dpath, specs),
                        chapter=div.number, chapter_index=chapter_counter,
                    )
                else:
                    verse_counter += 1
                    verse_label, occurrence = normalized_verse(dpath)
                    builder.node(
                        f"{dkey}:verse", "verse", slots, **_common(book, version), **_ref_features(dpath, specs),
                        verse=verse_label, verse_index=verse_counter, section_occurrence=occurrence,
                    )
            elif len(specs) >= 2 and level == chapter_level:
                # In a three-level hierarchy, a shallow textual leaf is
                # addressed by its real parent and its own div number, e.g.
                # T12P "Reuben / Title". It must not disappear from TF's
                # verse coverage or be counted inside the deeper "Reuben 1"
                # chapter. Keep the original source_ref on its verse.
                if len(specs) >= 3 and own_slots:
                    shallow_parent = dpath[:-1]
                    shallow_key = shallow_chapters.get(shallow_parent)
                    if shallow_key is None:
                        chapter_counter += 1
                        shallow_key = f"{vkey}:shallow-chapter:{len(shallow_chapters) + 1}"
                        builder.node(
                            shallow_key, "chapter", own_slots,
                            **_common(book, version),
                            **_ref_features(shallow_parent, specs),
                            chapter=_reference(shallow_parent, specs),
                            chapter_index=chapter_counter,
                        )
                        shallow_chapters[shallow_parent] = shallow_key
                    else:
                        builder.by_key[shallow_key].slots.update(own_slots)
                    verse_counter += 1
                    verse_label, occurrence = normalized_verse(dpath)
                    builder.node(
                        f"{dkey}:shallow-verse", "verse", own_slots,
                        **_common(book, version), **_ref_features(dpath, specs),
                        verse=verse_label, verse_index=verse_counter,
                        section_occurrence=occurrence,
                    )
                chapter_slots = child_slots if len(specs) >= 3 else slots
                if chapter_slots:
                    chapter_counter += 1
                    builder.node(
                        f"{dkey}:chapter", "chapter", chapter_slots,
                        **_common(book, version), **_ref_features(dpath, specs),
                        chapter=_reference(dpath, specs), chapter_index=chapter_counter,
                    )
            elif len(specs) >= 2 and level == verse_level:
                verse_counter += 1
                verse_label, occurrence = normalized_verse(dpath)
                builder.node(
                    f"{dkey}:verse", "verse", slots, **_common(book, version), **_ref_features(dpath, specs),
                    verse=verse_label, verse_index=verse_counter, section_occurrence=occurrence,
                )
        return slots

    for top_index, div in enumerate(version.divs, 1):
        version_slots.update(visit(div, 1, top_index, (), None))
    if len(specs) == 1 and version.source_format != "compact":
        builder.node(
            f"{vkey}:synthetic-chapter", "chapter", version_slots, **_common(book, version),
            chapter="1", chapter_index=1,
        )

    for i, (last_slot, linebreak) in enumerate(endings):
        boundary = _boundary(linebreak)
        if not boundary and i < len(endings) - 1:
            boundary = " "
        builder.set_slot_feature(last_slot, "boundary_utf8", boundary)

    if not version_slots:
        raise ValueError(f"{book.filename}/{version.title}: version has no primary word/gap slots")
    version_anchor = min(version_slots)
    technical_anchor = {version_anchor}

    # Text-Fabric 13.1 rejects empty oslots. Empty source divs therefore receive
    # one technical anchor but remain marked is_empty_div=1 and never become TF
    # text sections. Memoize the nearest nonempty structural ancestor so deeply
    # nested empty source trees remain linear rather than repeatedly walking up.
    anchor_cache: dict[str, int] = {}

    def resolve_div_anchor(dkey: str) -> int:
        cached = anchor_cache.get(dkey)
        if cached is not None:
            return cached
        slots = builder.by_key[dkey].slots
        if slots:
            anchor = min(slots)
        else:
            parent = empty_div_parents.get(dkey)
            anchor = version_anchor if parent is None else resolve_div_anchor(parent)
        anchor_cache[dkey] = anchor
        return anchor

    for dkey in empty_div_parents:
        builder.by_key[dkey].slots.add(resolve_div_anchor(dkey))

    bkey = f"{vkey}:book"
    builder.node(
        bkey, "book", version_slots, book=book_id, ocp_book=book.filename, title=book.title,
        text_structure=book.text_structure, version_title=version.title, author=version.author,
        language=version.language, version_fragment=version.fragment, source_file=book.source_path,
        source_sha256=book.source_sha256,
        source_format=version.source_format,
        version_source_id=version.source_id,
        division_source_ids=(
            json.dumps([d.source_id for d in specs], ensure_ascii=False)
            if version.source_format == "compact" else None
        ),
        division_source_types=(
            json.dumps([d.source_type for d in specs], ensure_ascii=False)
            if version.source_format == "compact" else None
        ),
        division_labels=json.dumps([d.label for d in specs], ensure_ascii=False),
        division_delimiters=json.dumps([d.delimiter for d in specs], ensure_ascii=False),
        division_texts=json.dumps([d.text for d in specs], ensure_ascii=False),
    )

    # TF 13.1 serialization rejects empty oslots for non-slot nodes. Metadata-like
    # nodes therefore receive one O(1) technical anchor, never a fabricated span.
    manuscript_keys = dict.fromkeys([*declared_manuscript_keys, *manuscripts.values()])
    for mkey in manuscript_keys:
        builder.by_key[mkey].slots.update(technical_anchor)
        builder.edge("manuscript_of", mkey, bkey)

    for ridx, resource in enumerate(version.resources, 1):
        rkey = f"{vkey}:resource:{ridx}"
        builder.node(
            rkey, "resource", technical_anchor, **_common(book, version), resource_name=resource.name,
            resource_info=json.dumps(resource.info, ensure_ascii=False), resource_url=resource.url,
            resource_index=ridx,
        )
        builder.edge("resource_of", rkey, bkey)

    return manuscripts


def build_tf_data(
    books: Iterable[Book], *,
    upstream_repository: str = "https://github.com/OnlineCriticalPseudepigrapha/Online-Critical-Pseudepigrapha",
    upstream_commit: str = "", converter_version: str = CONVERTER_VERSION,
) -> TFData:
    builder = _Builder()
    for bidx, book in enumerate(books, 1):
        for vidx, (version, book_id) in enumerate(zip(book.versions, _book_ids(book)), 1):
            _add_version(builder, book, version, book_id, bidx, vidx)
    return builder.finalize(
        upstream_repository=upstream_repository,
        upstream_commit=upstream_commit,
        converter_version=converter_version,
    )