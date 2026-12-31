from __future__ import annotations


class Translations:
    """Source-linked generated and source-declared parallel OCP translations."""

    REQUIRED_FEATURES = (
        "book",
        "ocp_book",
        "version_title",
        "version_kind",
        "language",
        "generated_language",
        "generation_marker",
        "generation_method",
        "generation_model",
        "unit_id",
        "unit_index",
        "source_ref",
        "reading_text",
        "is_primary",
        "translation_of",
        "translation_unit_of",
        "reading_of",
    )

    # Minimal load contract for compact-only corpora without OCP-Trans
    # generation metadata. Generated-only callers may keep REQUIRED_FEATURES.
    PARALLEL_FEATURES = tuple(
        name for name in REQUIRED_FEATURES
        if name not in {"generated_language", "generation_marker", "generation_method", "generation_model"}
    )

    def __init__(self, api) -> None:
        self.api = api
        self._generated_books = None
        self._version_records_cache = {}

    def _feature(self, name: str, node: int, default=None):
        feature = getattr(self.api.F, name, None)
        if feature is None:
            return default
        value = feature.v(node)
        return default if value is None else value

    def _require_feature(self, name: str):
        feature = getattr(self.api.F, name, None)
        if feature is None:
            raise ValueError(f"feature {name!r} must be loaded for this Translations operation")
        return feature

    def _require_edge(self, name: str):
        edge = getattr(self.api.E, name, None)
        if edge is None:
            raise ValueError(f"edge feature {name!r} must be loaded for this Translations operation")
        return edge

    def _book_id(self, book_node: int) -> str:
        book_feature = getattr(self.api.F, "book", None)
        value = book_feature.v(book_node) if book_feature is not None else None
        if value:
            return str(value)
        section = self.api.T.sectionFromNode(book_node)
        if not section or not section[0]:
            raise ValueError(f"cannot resolve TF book id for node {book_node}")
        return str(section[0])

    def source_version(self, generated_book: int) -> int:
        version_kind = self._require_feature("version_kind")
        if version_kind.v(generated_book) not in {"generated_translation", "parallel_translation"}:
            raise ValueError(f"node {generated_book} is not a translation book")
        targets = tuple(self._require_edge("translation_of").f(generated_book))
        if len(targets) != 1:
            raise ValueError(
                f"generated translation book {generated_book} has {len(targets)} source versions; expected exactly 1"
            )
        return targets[0]

    def versions(
        self,
        *,
        work: str | None = None,
        language: str | None = None,
    ) -> tuple[dict[str, object], ...]:
        """List source-linked translations, retaining separate generation metadata."""

        otype = self._require_feature("otype")
        version_kind = self._require_feature("version_kind")
        work_key = None if work is None else str(work)
        language_key = None if language is None else str(language)
        cache_key = (work_key, language_key)

        if self._generated_books is None:
            all_generated: list[int] = []
            by_work: dict[str, list[int]] = {}
            for node in tuple(otype.s("book")):
                if version_kind.v(node) not in {"generated_translation", "parallel_translation"}:
                    continue
                node_work = str(self._feature("ocp_book", node, ""))
                all_generated.append(node)
                by_work.setdefault(node_work, []).append(node)
            self._generated_books = (
                tuple(all_generated),
                {key: tuple(nodes) for key, nodes in by_work.items()},
            )

        cached = self._version_records_cache.get(cache_key)
        if cached is not None:
            # Returned records are mutable; never expose the private cached copies.
            return tuple(record.copy() for record in cached)

        all_generated, by_work = self._generated_books
        nodes = all_generated if work_key is None else by_work.get(work_key, ())
        records: list[dict[str, object]] = []
        for node in nodes:
            node_work = str(self._feature("ocp_book", node, ""))
            target_language = str(
                self._feature("generated_language", node, self._feature("language", node, ""))
            )
            if work_key is not None and node_work != work_key:
                continue
            if language_key is not None and target_language != language_key:
                continue
            source = self.source_version(node)
            records.append(
                {
                    "node": node,
                    "id": self._book_id(node),
                    "work": node_work,
                    "title": str(self._feature("version_title", node, "")),
                    "language": target_language,
                    "source_node": source,
                    "source_id": self._book_id(source),
                    "generation_marker": str(self._feature("generation_marker", node, "")),
                    "generation_method": str(self._feature("generation_method", node, "")),
                    "generation_model": str(self._feature("generation_model", node, "")),
                }
            )
        sorted_records = tuple(
            sorted(records, key=lambda record: (str(record["work"]), str(record["id"])))
        )
        self._version_records_cache[cache_key] = sorted_records
        return tuple(record.copy() for record in sorted_records)

    def _primary_text(self, unit: int) -> str:
        reading_of = self._require_edge("reading_of")
        is_primary = self._require_feature("is_primary")
        reading_text = self._require_feature("reading_text")
        primary = [reading for reading in reading_of.t(unit) if is_primary.v(reading) == 1]
        if len(primary) != 1:
            raise ValueError(f"unit {unit} has {len(primary)} primary readings; expected exactly 1")
        return str(reading_text.v(primary[0]) or "")

    def _alignment_edges(self):
        edges = self.api.E
        exact = getattr(edges, "translation_unit_of", None)
        passage = getattr(edges, "translation_passage_of", None)
        available = getattr(getattr(self.api, "TF", None), "features", {}) or {}
        if passage is None and "translation_passage_of" in available:
            self._require_edge("translation_passage_of")
        if exact is None and (passage is None or "translation_unit_of" in available):
            self._require_edge("translation_unit_of")
        return exact, passage

    def _aligned_unit(self, generated_unit: int) -> dict[str, object]:
        exact, passage = self._alignment_edges()
        targets = tuple(exact.f(generated_unit)) if exact else ()
        span = tuple(passage.f(generated_unit)) if passage else ()
        if span:
            verses = tuple(self.api.L.u(span[0], otype="verse"))
            books = tuple(self.api.L.u(generated_unit, otype="book"))
            ref = self._require_feature("source_ref").v(generated_unit)
            if (targets or len(verses) != 1 or len(books) != 1 or not ref
                    or len(set(span)) < 2 or len(set(span)) != len(span)
                    or set(span) != set(self.api.L.d(verses[0], otype="unit"))
                    or tuple(self.api.L.u(verses[0], otype="book")) != (self.source_version(books[0]),)
                    or any(self.api.F.source_ref.v(n) != ref for n in span)):
                raise ValueError(f"invalid whole-passage alignment for unit {generated_unit}")
            index = self._require_feature("unit_index")
            ordered = tuple(sorted(span, key=lambda n: (index.v(n) or 0, n)))
            return {
                "alignment_granularity": "passage",
                "translation_unit": generated_unit,
                "translation_unit_id": str(self._feature("unit_id", generated_unit, "")),
                "source_unit": None,
                "source_unit_id": None,
                "source_units": ordered,
                "source_unit_ids": tuple(str(self._feature("unit_id", n, "")) for n in ordered),
                "source_ref": str(ref),
                "translation_text": self._primary_text(generated_unit),
                "source_text": " ".join(self._primary_text(n) for n in ordered),
            }
        if len(targets) != 1:
            raise ValueError(
                f"generated translation unit {generated_unit} has {len(targets)} source units; expected exactly 1"
            )
        source_unit = targets[0]
        return {
            "translation_unit": generated_unit,
            "source_unit": source_unit,
            "translation_unit_id": str(self._feature("unit_id", generated_unit, "")),
            "source_unit_id": str(self._feature("unit_id", source_unit, "")),
            "source_ref": str(self._feature("source_ref", source_unit, "")),
            "translation_text": self._primary_text(generated_unit),
            "source_text": self._primary_text(source_unit),
        }

    def aligned_units(self, generated_book: int) -> tuple[dict[str, object], ...]:
        """Return generated/source unit pairs in generated document order."""

        self.source_version(generated_book)
        units = tuple(self.api.L.d(generated_book, otype="unit"))
        unit_index = getattr(self.api.F, "unit_index", None)
        if unit_index is not None:
            units = tuple(sorted(units, key=lambda node: (unit_index.v(node) or 0, node)))
        return tuple(self._aligned_unit(unit) for unit in units)

    def aligned_to_source_units(
        self,
        generated_book: int,
        source_units,
    ) -> tuple[dict[str, object], ...]:
        """Return exact matches and each fully selected passage translation once.

        Source-unit identity, rather than a repeated section label, is the
        authoritative occurrence key. This matters when OCP preserves duplicate
        source citations and Text-Fabric disambiguates them with ``~N`` section
        suffixes independently in source and generated versions.
        """

        source_book = self.source_version(generated_book)
        edges = self._alignment_edges()
        requested = tuple(source_units)
        selected = frozenset(requested)
        seen_passages = set()
        result: list[dict[str, object]] = []
        for source_unit in requested:
            source_books = tuple(self.api.L.u(source_unit, otype="book"))
            if len(source_books) != 1:
                raise ValueError(
                    f"expected one containing source book for unit {source_unit}, found {source_books}"
                )
            if source_books[0] != source_book:
                raise ValueError(
                    f"source unit {source_unit} belongs to book {source_books[0]}, "
                    f"expected source book {source_book} for generated translation {generated_book}"
                )

            candidates: list[int] = []
            links = (n for edge in edges if edge is not None for n in edge.t(source_unit))
            for generated_unit in links:
                generated_books = tuple(self.api.L.u(generated_unit, otype="book"))
                if len(generated_books) != 1:
                    raise ValueError(
                        f"expected one containing generated book for unit {generated_unit}, "
                        f"found {generated_books}"
                    )
                if generated_books[0] == generated_book:
                    candidates.append(generated_unit)
            if len(candidates) > 1:
                raise ValueError(
                    f"generated translation book {generated_book} has {len(candidates)} units "
                    f"aligned to source unit {source_unit}; expected at most 1"
                )
            if candidates and candidates[0] not in seen_passages:
                record = self._aligned_unit(candidates[0])
                if record.get("alignment_granularity") == "passage":
                    seen_passages.add(candidates[0])
                    if not selected.issuperset(record["source_units"]):
                        continue
                result.append(record)
        return tuple(result)

    def passage(
        self,
        generated_book: str,
        chapter: str | int,
        verse: str | int,
    ) -> dict[str, object]:
        """Return one generated passage together with occurrence-aligned source units."""

        reference = (str(generated_book), str(chapter), str(verse))
        verse_node = self.api.T.nodeFromSection(reference)
        if verse_node is None:
            raise KeyError(f"Text-Fabric generated translation section not found: {reference!r}")
        book_nodes = tuple(self.api.L.u(verse_node, otype="book"))
        if len(book_nodes) != 1:
            raise ValueError(f"expected one containing generated book for {reference!r}, found {book_nodes}")
        book_node = book_nodes[0]
        source_book_node = self.source_version(book_node)
        units = tuple(self.api.L.d(verse_node, otype="unit"))
        unit_index = getattr(self.api.F, "unit_index", None)
        if unit_index is not None:
            units = tuple(sorted(units, key=lambda node: (unit_index.v(node) or 0, node)))
        return {
            "reference": reference,
            "book_node": book_node,
            "source_book_node": source_book_node,
            "units": tuple(self._aligned_unit(unit) for unit in units),
        }
