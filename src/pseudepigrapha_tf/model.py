from __future__ import annotations

from dataclasses import dataclass, field


class _ValidatedBlankUnitId(str):
    """Internal marker for a source blank accepted by XML provenance validation."""

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        if self is _VALIDATED_BLANK_UNIT_ID:
            return (_validated_blank_unit_id, ())
        return (type(self), (str(self),))


_VALIDATED_BLANK_UNIT_ID = _ValidatedBlankUnitId("")


def _validated_blank_unit_id() -> str:
    return _VALIDATED_BLANK_UNIT_ID


def _is_validated_blank_unit_id(value: object) -> bool:
    return value is _VALIDATED_BLANK_UNIT_ID


@dataclass
class Token:
    text: str
    prefix: str = ""
    trailer: str = ""
    morph: str | None = None
    lex: str | None = None
    style: str | None = None
    lang: str | None = None
    annotated: bool = False


@dataclass(frozen=True)
class DivisionSpec:
    label: str
    delimiter: str = ""
    text: str = ""
    source_id: str = ""
    source_type: str = ""


@dataclass(frozen=True)
class Resource:
    name: str
    info: tuple[str, ...]
    url: str = ""


@dataclass(frozen=True)
class Manuscript:
    abbrev: str
    language: str
    show: str
    name: str
    name_xml: str
    bibliography: tuple[str, ...]
    bibliography_xml: tuple[str, ...]


@dataclass
class Reading:
    option: str
    witnesses: tuple[str, ...]
    mss_raw: str
    linebreak: str
    indent: str
    text: str
    content_xml: str
    tokens: tuple[Token, ...]


@dataclass
class Unit:
    unit_id: str
    group: str
    parallel: str
    linebreak: str
    readings: tuple[Reading, ...]


@dataclass(frozen=True)
class Ellipsis:
    """OCP structural omission marker; upstream spells the element ``elipsis``."""

    text: str = ""
    source_tag: str = "elipsis"


@dataclass
class OrphanReading:
    """Reading found directly under a div, outside the source DTD's unit wrapper."""

    reading: Reading
    source_tag: str = "reading"


@dataclass
class Div:
    number: str
    fragment: str
    items: tuple["Div | Unit | Ellipsis | OrphanReading", ...] = ()

    @property
    def children(self) -> tuple["Div", ...]:
        return tuple(item for item in self.items if isinstance(item, Div))

    @property
    def units(self) -> tuple[Unit, ...]:
        return tuple(item for item in self.items if isinstance(item, Unit))

    @property
    def ellipses(self) -> tuple[Ellipsis, ...]:
        return tuple(item for item in self.items if isinstance(item, Ellipsis))

    @property
    def orphan_readings(self) -> tuple[OrphanReading, ...]:
        return tuple(item for item in self.items if isinstance(item, OrphanReading))


@dataclass
class Version:
    title: str
    author: str
    language: str
    fragment: str
    divisions: tuple[DivisionSpec, ...]
    resources: tuple[Resource, ...]
    manuscripts: tuple[Manuscript, ...]
    divs: tuple[Div, ...]
    source_id: str = ""
    source_format: str = ""
    kind: str = "source"


@dataclass(frozen=True)
class GeneratedTranslationExclusion:
    """Deprecated compatibility record for source-declared generated OCP translations.

    Generated translations are represented explicitly from #76 onward.  The
    field remains on ``Book`` for downstream code that may still inspect it,
    but new parses leave the collection empty.
    """

    version_title: str
    language: str
    marker: str = "OCP-Trans"


@dataclass(frozen=True)
class GeneratedTranslation:
    """One source-declared machine-generated translation and its source mapping."""

    version: Version
    target_language: str
    source_version_index: int
    source_version_title: str
    source_version_language: str
    marker: str = "OCP-Trans"
    # Method/model come from repository history, not from the XML marker.
    # They remain unknown until conversion is tied to an evidenced snapshot.
    generation_method: str = ""
    generation_model: str = ""
    # "passage" is an explicitly reviewed whole-locus alignment, not an
    # inferred correspondence between individual apparatus units.
    alignment_granularity: str = "unit"


@dataclass
class Book:
    filename: str
    title: str
    text_structure: str
    versions: tuple[Version, ...]
    source_path: str = ""
    source_sha256: str = ""
    excluded_generated_translations: tuple[GeneratedTranslationExclusion, ...] = ()
    generated_translations: tuple[GeneratedTranslation, ...] = ()
    native_tei: bytes = b""
