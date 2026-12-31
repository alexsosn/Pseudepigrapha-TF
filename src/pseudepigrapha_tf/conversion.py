from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Iterable

from .graph import (
    EDGE_FEATURE_CONTRACTS,
    TFData,
    _Builder,
    _add_version,
    _book_ids,
    _common,
    _ref_features,
    _slug,
)
PINNED_GENERATION_PROVENANCE = {
    "c939dcbacad78c5d18d2c4282cad23c47e19ac07": (
        "llm",
        "openrouter/google/gemini-3.7-flash",
    ),
}


from .release_identity import CONVERTER_VERSION

from .model import (
    Book,
    Div,
    Ellipsis,
    GeneratedTranslation,
    OrphanReading,
    Unit,
    Version,
    _is_validated_blank_unit_id,
)


@dataclass(frozen=True)
class _PendingMetadataVersion:
    book: Book
    version: Version
    version_id: str
    book_index: int
    version_index: int


@dataclass(frozen=True)
class _VersionTreeShape:
    has_units: bool
    has_non_core_items: bool
    known_blank_unit_refs: tuple[str, ...]


@dataclass(frozen=True)
class _SourceGraphVersion:
    version_id: str
    book_key: str
    units_by_identity: dict[tuple[tuple[str, ...], str], tuple[str, ...]]


def _is_known_blank_unit_id(unit: Unit) -> bool:
    """Accept only parser-marked blanks that already passed source validation."""

    return _is_validated_blank_unit_id(unit.unit_id)


def _validate_and_classify_model(
    books: Iterable[Book],
) -> tuple[tuple[_VersionTreeShape, ...], ...]:
    """Validate source identities and classify every source version in one tree pass."""

    book_shapes: list[tuple[_VersionTreeShape, ...]] = []
    seen_book_ids: set[str] = set()
    for book in books:
        if not book.filename.strip():
            raise ValueError("blank book filename")
        if book.filename in seen_book_ids:
            raise ValueError(f"duplicate OCP book filename {book.filename!r}")
        seen_book_ids.add(book.filename)
        version_shapes: list[_VersionTreeShape] = []
        for version in book.versions:
            has_units = False
            has_non_core_items = False
            known_blank_unit_refs: list[str] = []
            stack = [(div, ()) for div in version.divs]
            while stack:
                div, path = stack.pop()
                if not div.number.strip():
                    raise ValueError(f"{book.filename}/{version.title}: blank div number")
                dpath = path + (div.number,)
                for item in div.items:
                    if isinstance(item, Div):
                        stack.append((item, dpath))
                    elif isinstance(item, Unit):
                        has_units = True
                        if not item.unit_id.strip():
                            if not _is_known_blank_unit_id(item):
                                raise ValueError(f"{book.filename}/{version.title}: blank unit id")
                            known_blank_unit_refs.append(
                                str(_ref_features(dpath, version.divisions)["source_ref"])
                            )
                        for reading in item.readings:
                            if not reading.option.strip():
                                raise ValueError(
                                    f"{book.filename}/{version.title}: blank reading option"
                                )
                    else:
                        # Keep future/non-core model item types away from _add_version,
                        # which intentionally understands only Div and Unit children.
                        has_non_core_items = True
                        if isinstance(item, OrphanReading) and not item.reading.option.strip():
                            raise ValueError(
                                f"{book.filename}/{version.title}: blank reading option"
                            )
            version_shapes.append(
                _VersionTreeShape(
                    has_units,
                    has_non_core_items,
                    tuple(known_blank_unit_refs),
                )
            )
        book_shapes.append(tuple(version_shapes))
    return tuple(book_shapes)


def _validate_unique_manuscript_abbreviations(books: Iterable[Book]) -> None:
    """Reject ambiguous non-blank witness identity before graph mutation."""

    for book in books:
        versions = [*book.versions, *(item.version for item in book.generated_translations)]
        for version in versions:
            seen: set[str] = set()
            for manuscript in version.manuscripts:
                abbrev = manuscript.abbrev
                if not abbrev.strip():
                    continue
                if abbrev in seen:
                    raise ValueError(
                        f"{book.filename}/{version.title}: duplicate manuscript abbreviation {abbrev!r}"
                    )
                seen.add(abbrev)


def _stamp_version_identity(builder: _Builder, start: int, version_id: str) -> None:
    """Stamp source-derived version identity on nodes created for one version."""

    for index in range(start, len(builder.objects)):
        builder.objects[index].features["version_id"] = version_id


def _stamp_version_kind(
    builder: _Builder,
    object_start: int,
    _slot_start: int,
    kind: str,
) -> None:
    """Stamp version classification only where runtime semantics consume it."""

    semantic_kinds = {"book", "unit", "version_metadata"}
    for index in range(object_start, len(builder.objects)):
        obj = builder.objects[index]
        if obj.kind in semantic_kinds:
            obj.features["version_kind"] = kind


def _stamp_generated_provenance(
    builder: _Builder,
    object_start: int,
    generation: GeneratedTranslation,
) -> None:
    """Attach version-owned generation provenance once, to its TF book."""

    objects = builder.objects[object_start:]
    books = [obj for obj in objects if obj.kind == "book"]
    if len(books) != 1:
        raise ValueError(
            f"generated translation produced {len(books)} TF book nodes; expected exactly 1"
        )

    values: dict[str, str | int] = {
        "generation_marker": generation.marker,
        "generated_language": generation.target_language,
    }
    if generation.generation_method:
        values["generation_method"] = generation.generation_method
    if generation.generation_model:
        values["generation_model"] = generation.generation_model
    books[0].features.update(values)

    for obj in objects:
        if obj.kind == "manuscript" and obj.features.get("ms_abbrev") == generation.marker:
            obj.features["synthetic_witness"] = 1


def _unit_key_index(
    builder: _Builder,
    object_start: int,
    *,
    strip_prefix: str = "",
) -> dict[tuple[tuple[str, ...], str], tuple[str, ...]]:
    grouped: dict[tuple[tuple[str, ...], str], list[str]] = defaultdict(list)
    for obj in builder.objects[object_start:]:
        if obj.kind != "unit":
            continue
        parts_raw = obj.features.get("source_ref_parts")
        unit_id = str(obj.features.get("unit_id", ""))
        if strip_prefix and unit_id.startswith(strip_prefix):
            unit_id = unit_id[len(strip_prefix) :]
        parts = tuple(json.loads(str(parts_raw))) if parts_raw else ()
        grouped[(parts, unit_id)].append(obj.key)
    return {identity: tuple(keys) for identity, keys in grouped.items()}


def _validate_generated_alignment(data: TFData) -> None:
    """Fail closed if generated provenance edges violate their semantic contract."""

    otype = data.node_features.get("otype", {})
    kind = data.node_features.get("version_kind", {})
    translation_of = data.edge_features.get("translation_of", {})
    translation_unit_of = data.edge_features.get("translation_unit_of", {})

    passage_edges = data.edge_features.get("translation_passage_of", {})
    version_ids = data.node_features.get("version_id", {})
    refs = data.node_features.get("source_ref_parts", {})
    unit_ids = data.node_features.get("unit_id", {})
    work_ids = data.node_features.get("ocp_book", {})
    books_by_version = {version_ids.get(n): n for n, t in otype.items() if t == "book"}
    errors: list[str] = []
    book_contract = EDGE_FEATURE_CONTRACTS["translation_of"]
    unit_contract = EDGE_FEATURE_CONTRACTS["translation_unit_of"]
    for node, node_kind in kind.items():
        node_type = otype.get(node)
        if node_kind not in {"generated_translation", "parallel_translation"}:
            continue
        if node_type == "book":
            targets = translation_of.get(node, set())
            if not book_contract["minTargets"] <= len(targets) <= book_contract["maxTargets"]:
                errors.append(f"generated book {node} has {len(targets)} translation_of targets; expected exactly 1")
            elif kind.get(next(iter(targets))) != "source":
                errors.append(f"generated book {node} translation_of target is not a source version")
        elif node_type == "unit":
            targets = translation_unit_of.get(node, set())
            coarse = passage_edges.get(node, set())
            if node in passage_edges:
                owner = books_by_version.get(version_ids.get(node))
                source_books = translation_of.get(owner, set())
                source_versions = {version_ids.get(n) for n in source_books}
                if (targets or node_kind != "generated_translation"
                        or work_ids.get(node) != "ElMod"
                        or len(coarse) != 5 or len(source_books) != 1
                        or {unit_ids.get(n) for n in coarse} != {"1", "2", "3", "4", "5"}
                        or any(otype.get(n) != "unit" or kind.get(n) != "source"
                               or version_ids.get(n) not in source_versions
                               or refs.get(n) != refs.get(node) for n in coarse)):
                    errors.append(f"invalid whole-passage alignment for unit {node}")
                continue
            if not unit_contract["minTargets"] <= len(targets) <= unit_contract["maxTargets"]:
                errors.append(
                    f"generated unit {node} has {len(targets)} translation_unit_of targets; expected exactly 1"
                )
            elif otype.get(next(iter(targets))) != "unit" or kind.get(next(iter(targets))) != "source":
                errors.append(f"generated unit {node} translation_unit_of target is not a source unit")

    for source, targets in translation_of.items():
        if otype.get(source) != "book" or kind.get(source) not in {"generated_translation", "parallel_translation"}:
            errors.append(f"translation_of source {source} is not a generated book")
        for target in targets:
            if otype.get(target) != "book" or kind.get(target) != "source":
                errors.append(f"translation_of target {target} is not a source book")
    for source, targets in translation_unit_of.items():
        if otype.get(source) != "unit" or kind.get(source) not in {"generated_translation", "parallel_translation"}:
            errors.append(f"translation_unit_of source {source} is not a generated unit")
        for target in targets:
            if otype.get(target) != "unit" or kind.get(target) != "source":
                errors.append(f"translation_unit_of target {target} is not a source unit")
    for node in passage_edges:
        if otype.get(node) != "unit" or kind.get(node) != "generated_translation":
            errors.append(f"invalid translation_passage_of source {node}")
    if errors:
        raise ValueError("invalid generated translation alignment: " + "; ".join(errors))


def _without_special_div_items(div: Div) -> Div:
    """Return only the Div/Unit structure understood by the core text builder."""

    return Div(
        number=div.number,
        fragment=div.fragment,
        items=tuple(
            _without_special_div_items(item) if isinstance(item, Div) else item
            for item in div.items
            if not isinstance(item, (Ellipsis, OrphanReading))
        ),
    )


def _textual_version_for_core_builder(
    version: Version,
    *,
    strip_non_core_items: bool,
) -> Version:
    has_blank_manuscript = any(not ms.abbrev.strip() for ms in version.manuscripts)
    if not strip_non_core_items and not has_blank_manuscript:
        return version

    manuscripts = (
        tuple(
            replace(ms, abbrev="") if not ms.abbrev.strip() else ms
            for ms in version.manuscripts
        )
        if has_blank_manuscript
        else version.manuscripts
    )
    divs = (
        tuple(_without_special_div_items(div) for div in version.divs)
        if strip_non_core_items
        else version.divs
    )
    return replace(version, manuscripts=manuscripts, divs=divs)


def _attach_orphan_witnesses(
    builder: _Builder,
    *,
    source_key: str,
    owner_key: str,
    anchor: set[int],
    book: Book,
    version: Version,
    vkey: str,
    witnesses: tuple[str, ...],
    manuscripts: dict[str, str],
) -> None:
    """Preserve orphan-reading witness citations without inventing a unit."""

    for abbrev in witnesses:
        mkey = manuscripts.get(abbrev)
        if mkey is None:
            mkey = f"{vkey}:ms:undefined:{_slug(abbrev)}"
            if mkey not in builder.by_key:
                builder.node(
                    mkey,
                    "manuscript",
                    anchor,
                    **_common(book, version),
                    ms_abbrev=abbrev,
                    undefined_manuscript=1,
                )
                builder.edge("manuscript_of", mkey, owner_key)
                builder.warnings.append(
                    f"{book.filename}/{version.title}: orphan reading cites undeclared manuscript {abbrev!r}"
                )
            manuscripts[abbrev] = mkey
        builder.edge("witness", source_key, mkey)


def _add_orphan_reading_node(
    builder: _Builder,
    *,
    key: str,
    parent_key: str,
    anchor: set[int],
    book: Book,
    version: Version,
    path: tuple[str, ...],
    source_child_index: int,
    orphan: OrphanReading,
    is_metadata_only: int = 0,
) -> None:
    reading = orphan.reading
    features: dict[str, object] = {
        **_common(book, version),
        **_ref_features(path, version.divisions),
        "source_tag": orphan.source_tag,
        "source_child_index": source_child_index,
        "reading_option_source": reading.option,
        "mss": reading.mss_raw.strip(),
        "linebreak": reading.linebreak,
        "indent": reading.indent,
        "reading_text": reading.text,
        "reading_xml": reading.content_xml,
        "is_source_anomaly": 1,
    }
    if is_metadata_only:
        features["is_metadata_only"] = 1
    builder.node(key, "orphan_reading", anchor, **features)
    builder.edge("parent", key, parent_key)


def _add_textual_source_anomalies(
    builder: _Builder,
    book: Book,
    version: Version,
    book_index: int,
    version_index: int,
    manuscripts: dict[str, str],
) -> None:
    """Attach preserved non-core source items after Div nodes have TF anchors."""

    vkey = f"book:{book_index}:version:{version_index}"
    specs = version.divisions
    owner_key = f"{vkey}:book"
    div_serial = 0
    ellipsis_serial = 0
    orphan_serial = 0

    def visit(div: Div, path: tuple[str, ...]) -> None:
        nonlocal div_serial, ellipsis_serial, orphan_serial
        div_serial += 1
        dkey = f"{vkey}:div:{div_serial}"
        dpath = path + (div.number,)
        parent = builder.by_key[dkey]
        if not parent.slots:
            raise ValueError(
                f"{book.filename}/{version.title}: special source item parent {dpath!r} has no TF anchor"
            )
        technical_anchor = {min(parent.slots)}
        for child_position, item in enumerate(div.items, 1):
            if isinstance(item, Div):
                visit(item, dpath)
            elif isinstance(item, Ellipsis):
                ellipsis_serial += 1
                ekey = f"{vkey}:ellipsis:{ellipsis_serial}"
                builder.node(
                    ekey,
                    "ellipsis",
                    technical_anchor,
                    **_common(book, version),
                    **_ref_features(dpath, specs),
                    source_tag=item.source_tag,
                    ellipsis_text=item.text,
                    source_child_index=child_position,
                )
                builder.edge("parent", ekey, dkey)
            elif isinstance(item, OrphanReading):
                orphan_serial += 1
                okey = f"{vkey}:orphan_reading:{orphan_serial}"
                _add_orphan_reading_node(
                    builder,
                    key=okey,
                    parent_key=dkey,
                    anchor=technical_anchor,
                    book=book,
                    version=version,
                    path=dpath,
                    source_child_index=child_position,
                    orphan=item,
                )
                _attach_orphan_witnesses(
                    builder,
                    source_key=okey,
                    owner_key=owner_key,
                    anchor=technical_anchor,
                    book=book,
                    version=version,
                    vkey=vkey,
                    witnesses=item.reading.witnesses,
                    manuscripts=manuscripts,
                )

    for div in version.divs:
        visit(div, ())


def _add_metadata_version(
    builder: _Builder,
    book: Book,
    version: Version,
    version_id: str,
    book_index: int,
    version_index: int,
    anchor: int,
) -> None:
    """Preserve an upstream version that declares metadata but no textual units."""

    start = len(builder.objects)
    vkey = f"book:{book_index}:version:{version_index}"
    technical_anchor = {anchor}
    specs = version.divisions

    div_serial = 0
    ellipsis_serial = 0
    orphan_serial = 0
    pending_orphan_witnesses: list[tuple[str, OrphanReading]] = []

    def add_div(div: Div, level: int, sibling: int, path: tuple[str, ...], parent: str | None) -> None:
        nonlocal div_serial, ellipsis_serial, orphan_serial
        div_serial += 1
        dpath = path + (div.number,)
        dkey = f"{vkey}:div:{div_serial}"
        builder.node(
            dkey,
            "div",
            technical_anchor,
            **_common(book, version),
            **_ref_features(dpath, specs),
            div_number=div.number,
            div_level=level,
            div_label=specs[level - 1].label if level <= len(specs) else "",
            div_fragment=div.fragment,
            div_path="/".join(dpath),
            div_index=sibling,
            is_metadata_only=1,
        )
        if parent:
            builder.edge("parent", dkey, parent)
        child_index = 0
        for source_child_index, item in enumerate(div.items, 1):
            if isinstance(item, Div):
                child_index += 1
                add_div(item, level + 1, child_index, dpath, dkey)
            elif isinstance(item, Ellipsis):
                ellipsis_serial += 1
                ekey = f"{vkey}:ellipsis:{ellipsis_serial}"
                builder.node(
                    ekey,
                    "ellipsis",
                    technical_anchor,
                    **_common(book, version),
                    **_ref_features(dpath, specs),
                    source_tag=item.source_tag,
                    ellipsis_text=item.text,
                    source_child_index=source_child_index,
                    is_metadata_only=1,
                )
                builder.edge("parent", ekey, dkey)
            elif isinstance(item, OrphanReading):
                orphan_serial += 1
                okey = f"{vkey}:orphan_reading:{orphan_serial}"
                _add_orphan_reading_node(
                    builder,
                    key=okey,
                    parent_key=dkey,
                    anchor=technical_anchor,
                    book=book,
                    version=version,
                    path=dpath,
                    source_child_index=source_child_index,
                    orphan=item,
                    is_metadata_only=1,
                )
                pending_orphan_witnesses.append((okey, item))
            else:
                raise ValueError(
                    f"{book.filename}/{version.title}: metadata-only classification encountered textual unit"
                )

    for top_index, div in enumerate(version.divs, 1):
        add_div(div, 1, top_index, (), None)

    mkeys: list[str] = []
    manuscripts: dict[str, str] = {}
    for midx, ms in enumerate(version.manuscripts, 1):
        if ms.abbrev.strip() and ms.abbrev in manuscripts:
            raise ValueError(
                f"{book.filename}/{version.title}: duplicate manuscript abbreviation {ms.abbrev!r}"
            )
        mkey = f"{vkey}:ms:{midx}"
        builder.node(
            mkey,
            "manuscript",
            technical_anchor,
            **_common(book, version),
            ms_abbrev=ms.abbrev,
            ms_name=ms.name,
            ms_name_xml=ms.name_xml,
            ms_language=ms.language,
            ms_show=ms.show,
            bibliography=json.dumps(ms.bibliography, ensure_ascii=False),
            bibliography_xml=json.dumps(ms.bibliography_xml, ensure_ascii=False),
            manuscript_index=midx,
            is_metadata_only=1,
        )
        mkeys.append(mkey)
        if ms.abbrev.strip():
            manuscripts[ms.abbrev] = mkey

    target = f"{vkey}:metadata"
    builder.node(
        target,
        "version_metadata",
        technical_anchor,
        version_id=version_id,
        is_metadata_only=1,
        ocp_book=book.filename,
        title=book.title,
        text_structure=book.text_structure,
        version_title=version.title,
        author=version.author,
        language=version.language,
        version_fragment=version.fragment,
        source_file=book.source_path,
        source_sha256=book.source_sha256,
        division_labels=json.dumps([d.label for d in specs], ensure_ascii=False),
        division_delimiters=json.dumps([d.delimiter for d in specs], ensure_ascii=False),
        division_texts=json.dumps([d.text for d in specs], ensure_ascii=False),
    )
    for mkey in mkeys:
        builder.edge("manuscript_of", mkey, target)

    for okey, orphan in pending_orphan_witnesses:
        _attach_orphan_witnesses(
            builder,
            source_key=okey,
            owner_key=target,
            anchor=technical_anchor,
            book=book,
            version=version,
            vkey=vkey,
            witnesses=orphan.reading.witnesses,
            manuscripts=manuscripts,
        )

    for ridx, resource in enumerate(version.resources, 1):
        rkey = f"{vkey}:resource:{ridx}"
        builder.node(
            rkey,
            "resource",
            technical_anchor,
            **_common(book, version),
            resource_name=resource.name,
            resource_info=json.dumps(resource.info, ensure_ascii=False),
            resource_url=resource.url,
            resource_index=ridx,
            is_metadata_only=1,
        )
        builder.edge("resource_of", rkey, target)

    _stamp_version_identity(builder, start, version_id)


def _mark_known_missing_unit_ids(
    data: TFData,
    books: Iterable[Book],
    book_shapes: tuple[tuple[_VersionTreeShape, ...], ...],
) -> None:
    """Expose preflight-authorized blank unit ids without rescanning source trees."""

    expected: set[tuple[str, str, str]] = set()
    for book, shapes in zip(books, book_shapes):
        version_ids = _book_ids(book)
        for version_id, shape in zip(version_ids, shapes):
            for source_ref in shape.known_blank_unit_refs:
                expected.add((book.filename, version_id, source_ref))

    if not expected:
        return

    otype = data.node_features.get("otype", {})
    ocp_books = data.node_features.get("ocp_book", {})
    version_ids = data.node_features.get("version_id", {})
    source_refs = data.node_features.get("source_ref", {})
    unit_ids = data.node_features.get("unit_id", {})
    for ocp_book, version_id, source_ref in expected:
        matches = [
            node
            for node, node_kind in otype.items()
            if node_kind == "unit"
            and ocp_books.get(node) == ocp_book
            and version_ids.get(node) == version_id
            and source_refs.get(node) == source_ref
            and unit_ids.get(node, "") == ""
        ]
        if len(matches) != 1:
            raise ValueError(
                f"known missing unit id {ocp_book}/{version_id} at {source_ref}: "
                f"expected exactly one graph unit, found {len(matches)}"
            )
        node = matches[0]
        data.node_features.setdefault("is_missing_unit_id", {})[node] = 1
        data.node_features.setdefault("is_source_anomaly", {})[node] = 1


def _generated_version_id(
    source_version_id: str,
    translation: GeneratedTranslation,
    seen: dict[str, int],
) -> str:
    base = f"{source_version_id}__translation__{_slug(translation.target_language)}"
    seen[base] = seen.get(base, 0) + 1
    return base if seen[base] == 1 else f"{base}_{seen[base]}"


def _add_generated_translation(
    builder: _Builder,
    *,
    book: Book,
    translation: GeneratedTranslation,
    generated_version_id: str,
    book_index: int,
    graph_version_index: int,
    source_graph: _SourceGraphVersion,
) -> None:
    object_start = len(builder.objects)
    slot_start = builder.next_slot
    _add_version(
        builder,
        book,
        translation.version,
        generated_version_id,
        book_index,
        graph_version_index,
    )
    _stamp_version_identity(builder, object_start, generated_version_id)
    _stamp_version_kind(
        builder,
        object_start,
        slot_start,
        "generated_translation",
    )
    _stamp_generated_provenance(builder, object_start, translation)

    generated_vkey = f"book:{book_index}:version:{graph_version_index}"
    generated_book_key = f"{generated_vkey}:book"
    builder.edge("translation_of", generated_book_key, source_graph.book_key)

    language = translation.target_language.strip().lower()
    prefix = f"{language[:2]}_" if language else ""
    generated_units = _unit_key_index(builder, object_start, strip_prefix=prefix)
    source_units = source_graph.units_by_identity
    if translation.alignment_granularity == "passage":
        locus = ("Visions 2", "3", "4")
        # A coarse link covers all five units, not an arbitrary first unit.
        from .parser import ELMOD_PASSAGE_SHA256
        if (book.filename != "ElMod" or book.source_sha256 != ELMOD_PASSAGE_SHA256
                or set(generated_units) != {(locus, "1")}
                or set(source_units) != {(locus, str(i)) for i in range(1, 6)}
                or any(len(keys) != 1 for keys in
                       (*generated_units.values(), *source_units.values()))):
            raise ValueError("unreviewed or ambiguous passage alignment")
        generated_key = generated_units[(locus, "1")][0]
        for keys in source_units.values():
            builder.edge("translation_passage_of", generated_key, keys[0])
        return
    if translation.alignment_granularity != "unit":
        raise ValueError("unknown translation alignment granularity")
    if set(generated_units) != set(source_units):
        missing = sorted(set(source_units) - set(generated_units), key=repr)[:3]
        extra = sorted(set(generated_units) - set(source_units), key=repr)[:3]
        raise ValueError(
            f"{book.filename}/{translation.version.title}: generated/source unit identity mismatch; "
            f"missing={missing!r}; extra={extra!r}"
        )
    for identity, generated_keys in generated_units.items():
        source_keys = source_units[identity]
        if len(generated_keys) != len(source_keys):
            raise ValueError(
                f"{book.filename}/{translation.version.title}: generated/source multiplicity mismatch "
                f"for {identity!r}: {len(generated_keys)} != {len(source_keys)}"
            )
        for generated_key, source_key in zip(generated_keys, source_keys):
            builder.edge("translation_unit_of", generated_key, source_key)


def build_tf_data(
    books: Iterable[Book],
    *,
    upstream_repository: str = "https://github.com/OnlineCriticalPseudepigrapha/Online-Critical-Pseudepigrapha",
    upstream_commit: str = "",
    converter_version: str = CONVERTER_VERSION,
) -> TFData:
    """Build TF with source versions and an explicitly provenance-marked translation layer."""

    books = list(books)
    book_shapes = _validate_and_classify_model(books)
    _validate_unique_manuscript_abbreviations(books)
    builder = _Builder()
    pending: list[_PendingMetadataVersion] = []

    for bidx, (book, shapes) in enumerate(zip(books, book_shapes), 1):
        tei_start = len(builder.objects)
        version_ids = _book_ids(book)
        book_anchor: int | None = None
        metadata: list[_PendingMetadataVersion] = []
        source_graphs: dict[int, _SourceGraphVersion] = {}

        # Source textual versions go first so their existing TF book ids and
        # source order remain stable when generated translations are added.
        for vidx, (version, version_id, shape) in enumerate(
            zip(book.versions, version_ids, shapes),
            1,
        ):
            if shape.has_units:
                first_slot = builder.next_slot
                start = len(builder.objects)
                core_version = _textual_version_for_core_builder(
                    version,
                    strip_non_core_items=shape.has_non_core_items,
                )
                manuscripts = _add_version(
                    builder,
                    book,
                    core_version,
                    version_id,
                    bidx,
                    vidx,
                )
                if shape.has_non_core_items:
                    _add_textual_source_anomalies(
                        builder,
                        book,
                        version,
                        bidx,
                        vidx,
                        manuscripts,
                    )
                _stamp_version_identity(builder, start, version_id)
                if version.kind not in {"source", "parallel_translation"}:
                    raise ValueError(f"{book.filename}/{version.title}: invalid source kind {version.kind!r}")
                if version.kind == "parallel_translation" and version.source_format != "compact" and not book.native_tei:
                    raise ValueError("parallel translation must have validated compact source format")
                _stamp_version_kind(builder, start, first_slot, version.kind)
                vkey = f"book:{bidx}:version:{vidx}"
                version_graph = _SourceGraphVersion(
                    version_id=version_id,
                    book_key=f"{vkey}:book",
                    units_by_identity=_unit_key_index(builder, start),
                )
                if version.kind == "source":
                    source_graphs[vidx - 1] = version_graph
                else:
                    # A source-declared parallel English translation is *not*
                    # OCP-Trans generated content or a historical witness.
                    source_graph = source_graphs.get(0)
                    if source_graph is None:
                        raise ValueError(
                            f"{book.filename}/{version.title}: no original source version"
                        )
                    builder.edge("translation_of", version_graph.book_key, source_graph.book_key)
                    if set(version_graph.units_by_identity) != set(source_graph.units_by_identity):
                        raise ValueError(
                            f"{book.filename}/{version.title}: parallel/source unit identity mismatch"
                        )
                    for identity, translated_keys in version_graph.units_by_identity.items():
                        source_keys = source_graph.units_by_identity[identity]
                        if len(translated_keys) != len(source_keys):
                            raise ValueError(
                                f"{book.filename}/{version.title}: parallel/source unit multiplicity mismatch at {identity!r}"
                            )
                        for translated_key, source_key in zip(translated_keys, source_keys):
                            builder.edge("translation_unit_of", translated_key, source_key)
                    for obj in builder.objects[start:]:
                        if obj.kind == "manuscript":
                            obj.features["synthetic_witness"] = 1
                if book_anchor is None and builder.next_slot > first_slot:
                    book_anchor = first_slot
            else:
                metadata.append(_PendingMetadataVersion(book, version, version_id, bidx, vidx))

        if book.native_tei:
            from .deathjos import attach
            attach(builder, book, tei_start)
        generated_id_counts: dict[str, int] = {}
        generation_method, generation_model = PINNED_GENERATION_PROVENANCE.get(
            upstream_commit, ("", "")
        )
        for generated_index, translation in enumerate(book.generated_translations, 1):
            if generation_method or generation_model:
                translation = replace(
                    translation,
                    generation_method=generation_method,
                    generation_model=generation_model,
                )
            source_graph = source_graphs.get(translation.source_version_index)
            if source_graph is None:
                raise ValueError(
                    f"{book.filename}/{translation.version.title}: generated translation source version "
                    f"{translation.source_version_index} is not textual"
                )
            generated_version_id = _generated_version_id(
                source_graph.version_id,
                translation,
                generated_id_counts,
            )
            _add_generated_translation(
                builder,
                book=book,
                translation=translation,
                generated_version_id=generated_version_id,
                book_index=bidx,
                graph_version_index=len(book.versions) + generated_index,
                source_graph=source_graph,
            )

        if book_anchor is None:
            pending.extend(metadata)
        else:
            for item in metadata:
                start = len(builder.objects)
                _add_metadata_version(
                    builder,
                    item.book,
                    item.version,
                    item.version_id,
                    item.book_index,
                    item.version_index,
                    book_anchor,
                )
                _stamp_version_kind(builder, start, builder.next_slot, "source")

    # A work with only metadata can reuse a corpus-level technical anchor. This
    # does not create a section or claim textual containment. A corpus with no
    # textual slots at all cannot form a Text-Fabric warp and fails explicitly.
    if pending:
        if builder.next_slot == 1:
            names = ", ".join(f"{item.book.filename}/{item.version.title}" for item in pending)
            raise ValueError(f"metadata-only corpus has no word slot for TF anchoring: {names}")
        for item in pending:
            start = len(builder.objects)
            _add_metadata_version(
                builder,
                item.book,
                item.version,
                item.version_id,
                item.book_index,
                item.version_index,
                1,
            )
            _stamp_version_kind(builder, start, builder.next_slot, "source")

    data = builder.finalize(
        upstream_repository=upstream_repository,
        upstream_commit=upstream_commit,
        converter_version=converter_version,
    )
    _mark_known_missing_unit_ids(data, books, book_shapes)
    _validate_generated_alignment(data)

    if any(
        value == "generated_translation"
        for value in data.node_features.get("version_kind", {}).values()
    ):
        # Generic TF metadata is copied into every serialized feature's metadata.
        # This corpus capability marker therefore remains discoverable through
        # the always-loaded otype feature even when provenance features are not
        # part of a researcher's selective load.
        data.metadata[""]["generatedTranslationLayer"] = "1"
    if any(
        value == "parallel_translation"
        for value in data.node_features.get("version_kind", {}).values()
    ):
        data.metadata[""]["parallelTranslationLayer"] = "1"

    data.metadata["otext"]["fmt:version_metadata-default"] = "{version_title}"
    data.metadata["otext"]["fmt:ellipsis-default"] = "{ellipsis_text}"
    data.metadata["otext"]["fmt:orphan_reading-default"] = "{reading_text}"
    if "is_metadata_only" in data.metadata:
        data.metadata["is_metadata_only"]["valueType"] = "int"
        data.metadata["is_metadata_only"]["description"] = (
            "1 for metadata attached to an upstream version with no textual units"
        )
    if "is_source_anomaly" in data.node_features:
        data.metadata.setdefault("is_source_anomaly", {})["valueType"] = "int"
        data.metadata["is_source_anomaly"]["description"] = (
            "1 for a preserved upstream structure or identity anomaly"
        )
    if "is_missing_unit_id" in data.node_features:
        data.metadata["is_missing_unit_id"] = {
            "valueType": "int",
            "description": "1 when the upstream unit explicitly has an empty id and no id is inferred",
        }
    if "synthetic_witness" in data.node_features:
        data.metadata["synthetic_witness"] = {
            "valueType": "int",
            "description": "1 for a source-declared synthetic provenance witness rather than a historical manuscript",
        }
    if "version_kind" in data.metadata:
        data.metadata["version_kind"]["description"] = (
            "source, parallel_translation or generated_translation classification stored on version-owned TF nodes"
        )
    if "generation_marker" in data.metadata:
        data.metadata["generation_marker"]["description"] = "explicit upstream generated-translation provenance marker on the generated TF book"
    if "generation_method" in data.metadata:
        data.metadata["generation_method"]["description"] = "upstream generation method recorded on the generated TF book"
    if "generation_model" in data.metadata:
        data.metadata["generation_model"]["description"] = "upstream model recorded on the generated TF book for the pinned generated translation layer"
    if "generated_language" in data.metadata:
        data.metadata["generated_language"]["description"] = "target language recorded on the generated translation TF book"
    data.metadata["translation_of"] = {
        "valueType": "str",
        "description": "source-declared translation TF book to its exact source-version TF book",
    }
    data.metadata["translation_unit_of"] = {
        "valueType": "str",
        "description": "source-declared translation unit to occurrence-aligned source unit",
    }
    if "version_id" in data.metadata:
        data.metadata["version_id"]["description"] = (
            "stable converter identifier for the exact upstream version owning this node"
        )
    if "source_child_index" in data.metadata:
        data.metadata["source_child_index"]["valueType"] = "int"
        data.metadata["source_child_index"]["description"] = (
            "1-based position of a preserved source child element within its parent"
        )
    if "source_tag" in data.metadata:
        data.metadata["source_tag"]["description"] = "literal upstream XML element name"
    if "ellipsis_text" in data.metadata:
        data.metadata["ellipsis_text"]["description"] = (
            "text content of an upstream <elipsis> structural omission marker"
        )
    return data
