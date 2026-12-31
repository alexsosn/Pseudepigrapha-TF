from __future__ import annotations

import argparse
import sys
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from . import __version__
from .classifications import (
    attach_historical_classifications,
    augment_conversion_report_with_historical_classifications,
    load_historical_classifications,
)
from .conversion import build_tf_data
from .distribution import feature_directory_identity
from .metadata import (
    attach_public_metadata,
    augment_conversion_report_with_public_metadata,
    load_public_metadata,
)
from .provenance import attest_corpus_license_source_identity
from .release_identity import TF_DATA_VERSION
from .semantic_audit import build_conversion_report, write_conversion_report
from .source import detect_git_commit, git_source_is_clean, load_source_directory
from .web import run_local_comparison_browser
from .writer import _write_prevalidated_tf

UPSTREAM_REPOSITORY = "https://github.com/OnlineCriticalPseudepigrapha/Online-Critical-Pseudepigrapha"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Convert Online Critical Pseudepigrapha XML to Text-Fabric")
    sub = parser.add_subparsers(dest="command", required=True)
    native = sub.add_parser("deathjos", help="Convert the EMML 1939 draft to native TEI TF data")
    native.add_argument("docs", type=Path)
    native.add_argument("--output", required=True, type=Path)
    convert = sub.add_parser(
        "convert",
        help="convert all direct *.xml files plus public OCP work metadata in an OCP docs directory",
    )
    convert.add_argument("source", type=Path, help="path to OCP static/docs")
    convert.add_argument(
        "--output",
        type=Path,
        default=Path(f"tf/{TF_DATA_VERSION}"),
        help="Text-Fabric output directory",
    )
    convert.add_argument(
        "--upstream-commit",
        default=None,
        help="override the OCP Git commit recorded in provenance (auto-detected by default)",
    )
    convert.add_argument(
        "--report",
        type=Path,
        default=None,
        help="conversion report path (default: OUTPUT/conversion-report.json)",
    )

    browse = sub.add_parser(
        "browse",
        help="run the Text-Fabric browser with verse-level comparison",
    )
    browse.add_argument("data", type=Path, help="materialized Text-Fabric feature directory")
    browse.add_argument(
        "--app",
        type=Path,
        default=Path("app"),
        help="Text-Fabric app directory (default: ./app)",
    )
    browse.add_argument(
        "--version",
        default=TF_DATA_VERSION,
        help=f"Text-Fabric data version (default: {TF_DATA_VERSION})",
    )
    browse.add_argument("--port", type=int, default=8000, help="browser port (default: 8000)")
    browse.add_argument("--debug", action="store_true", help="enable Text-Fabric/Flask debug mode")

    morph = sub.add_parser(
        "apdan-morph",
        help="verify CC BY-NC ApDan TEI word alignment and optionally create an isolated local TF module",
    )
    morph.add_argument("data", type=Path, help="existing native Text-Fabric source edition feature directory")
    morph.add_argument("source_xml", type=Path, help="original OCP static/docs/ApDan.xml")
    morph.add_argument("morph_tei", type=Path, help="rights-restricted OCP static/docs/ApDan_TEI.xml")
    morph.add_argument("--output", type=Path, help="separate local CC BY-NC feature module (no default output)")
    morph.add_argument(
        "--accept-noncommercial", action="store_true",
        help="explicitly accept locally generating a restricted CC BY-NC feature module",
    )
    catalog = sub.add_parser(
        "catalog-lookup",
        help="look up local OCP clavis claims against exact native TF source filenames",
    )
    catalog.add_argument("data", type=Path, help="existing native Text-Fabric feature directory")
    catalog.add_argument("crosswalk", type=Path, help="local OCP data/master_crosswalk.csv")
    catalog.add_argument("--id", dest="canon_id", help="exact canonical ID (default: all records)")
    return parser


def _stage(name: str, started: float) -> float:
    now = perf_counter()
    print(f"timing: {name} {now - started:.3f}s", flush=True)
    return now


def _is_tf_path_within(candidate: Path, root: Path) -> bool:
    """Return whether a .tf path occupies the canonical output tree."""

    return candidate.suffix == ".tf" and (
        candidate == root or root in candidate.parents
    )


def _same_inode_as_tf_feature(candidate: Path, root: Path) -> bool:
    """Detect an existing pathname that aliases a TF feature via a hard link."""

    try:
        candidate_stat = candidate.stat()
    except FileNotFoundError:
        return False
    if not root.is_dir():
        return False

    candidate_identity = (candidate_stat.st_dev, candidate_stat.st_ino)
    for feature in root.rglob("*.tf"):
        try:
            feature_stat = feature.stat()
        except FileNotFoundError:
            continue
        if (feature_stat.st_dev, feature_stat.st_ino) == candidate_identity:
            return True
    return False


def _validate_report_path(report_path: Path, output: Path) -> Path:
    """Resolve report publication while keeping it outside the TF feature namespace."""

    resolved_output = output.resolve(strict=False)
    report_entry = report_path.parent.resolve(strict=False) / report_path.name
    publication_path = report_path.resolve(strict=False)
    if _is_tf_path_within(report_entry, resolved_output) or _is_tf_path_within(
        publication_path, resolved_output
    ) or _same_inode_as_tf_feature(report_path, resolved_output):
        raise ValueError(
            f"conversion report path {report_path} collides with Text-Fabric output {output}"
        )
    return publication_path


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "deathjos":
        from .deathjos import convert
        try:
            convert(args.docs, args.output)
        except (OSError, ValueError) as exc:
            print(f"DeathJos: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.command == "browse":
        return run_local_comparison_browser(
            args.data,
            args.app,
            version=args.version,
            port=args.port,
            debug=args.debug,
        )
    if args.command == "catalog-lookup":
        from tf.fabric import Fabric
        from .catalog import REQUIRED_FEATURES, catalog_lookup

        api = Fabric(locations=[str(args.data)], modules=[""], silent="deep").load(
            " ".join(REQUIRED_FEATURES), silent="deep",
        )
        if api is None:
            raise ValueError("cannot load the existing native TF corpus")
        result = catalog_lookup(api, args.crosswalk.read_bytes(), canon_id=args.canon_id)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    if args.command == "apdan-morph":
        from tf.fabric import Fabric
        from .apdan_morphology import align_apdan_morphology, write_apdan_morphology_module

        if args.output is not None and not args.accept_noncommercial:
            raise ValueError("writing an ApDan CC BY-NC module requires explicit --accept-noncommercial")
        api = Fabric(locations=[str(args.data)], modules=[""], silent="deep").load(
            "ocp_book version_title source_file source_sha256 source_ref "
            "g_word_utf8 version_kind", silent="deep",
        )
        if api is None:
            raise ValueError("cannot load the existing native TF corpus")
        alignment = align_apdan_morphology(
            api, args.source_xml.read_bytes(), args.morph_tei.read_bytes(),
        )
        if args.output is not None:
            write_apdan_morphology_module(
                alignment, base_tf_directory=args.data, output=args.output,
                accept_noncommercial=args.accept_noncommercial,
            )
        print(json.dumps(alignment.summary, ensure_ascii=False, sort_keys=True))
        return 0
    if args.command != "convert":
        return 2

    if args.output.is_symlink():
        raise ValueError(
            f"Text-Fabric output directory must not be a symlink: {args.output}"
        )

    total_started = stage_started = perf_counter()
    books, source_warnings = load_source_directory(args.source)
    public_metadata = (
        load_public_metadata(args.source, parsed_books=books)
        if (args.source / "intros.json").is_file()
        else None
    )
    historical_classifications = (
        load_historical_classifications()
        if public_metadata is not None
        else None
    )
    stage_started = _stage("load_source", stage_started)
    if not books:
        raise SystemExit("no non-empty OCP XML files found")

    detected_commit = detect_git_commit(args.source)
    source_tree_clean = git_source_is_clean(args.source) if detected_commit else False
    upstream_commit = args.upstream_commit if args.upstream_commit is not None else detected_commit
    data = build_tf_data(
        books,
        upstream_repository=UPSTREAM_REPOSITORY,
        upstream_commit=upstream_commit,
        converter_version=__version__,
    )
    attest_corpus_license_source_identity(
        data.metadata.setdefault("", {}),
        detected_commit,
        source_tree_clean=source_tree_clean,
    )
    identity_diagnostic = data.metadata[""].get("sourceIdentityDiagnostic")
    if identity_diagnostic:
        source_warnings.append(identity_diagnostic)
    if public_metadata is not None:
        attach_public_metadata(data, public_metadata)
    if historical_classifications is not None:
        attach_historical_classifications(data, historical_classifications)
    stage_started = _stage("build_graph", stage_started)
    for warning in [*source_warnings, *data.warnings]:
        print(f"warning: {warning}")

    report_path = args.report or (args.output / "conversion-report.json")
    publication_path = _validate_report_path(report_path, args.output)
    report = build_conversion_report(args.source, books, data)
    if public_metadata is not None:
        report = augment_conversion_report_with_public_metadata(report, args.source, data)
    if historical_classifications is not None:
        report = augment_conversion_report_with_historical_classifications(report, data)
    stage_started = _stage("semantic_audit", stage_started)
    if report["status"] != "ok":
        write_conversion_report(report, report_path)
        stage_started = _stage("write_report", stage_started)
        diagnostic = ""
        collisions = report.get("diagnostics", {}).get("duplicate_section_addresses", [])
        if collisions:
            diagnostic = "; duplicate section addresses: " + json.dumps(
                collisions[:10], ensure_ascii=False, separators=(",", ":")
            )
        raise SystemExit(
            f"semantic parity audit failed ({', '.join(report['failed_checks'])}); "
            f"report: {report_path}{diagnostic}"
        )

    # Preserve the historical behavior of explicit report symlinks: writing to
    # the path updates the symlink target rather than replacing the symlink.
    # Resolve and validate that publication target before installing new TF data
    # so deterministic report-path errors cannot leave a newer corpus paired
    # with an older report.
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if publication_path.is_dir():
        raise IsADirectoryError(str(report_path))

    with TemporaryDirectory(prefix=".pseudepigrapha-tf-report-", dir=publication_path.parent) as report_stage_dir:
        staged_report = Path(report_stage_dir) / publication_path.name
        write_conversion_report(report, staged_report)
        stage_started = _stage("write_report", stage_started)
        intended_report_bytes: bytes | None = None

        def publish_matching_report() -> None:
            nonlocal intended_report_bytes
            # Snapshot the small *final* report before the atomic rename.
            # A signal can arrive after the OS rename but before a Python
            # "published = True" assignment: that flag cannot safely decide
            # whether old TF files should be restored.
            report["text_fabric"] = feature_directory_identity(args.output)
            write_conversion_report(report, staged_report)
            intended_report_bytes = staged_report.read_bytes()
            staged_report.replace(publication_path)

        def report_is_committed() -> bool:
            if intended_report_bytes is None:
                return False
            try:
                return publication_path.read_bytes() == intended_report_bytes
            except FileNotFoundError:
                # The target can be absent on a first failed publication.
                return False

        if not _write_prevalidated_tf(
            data, args.output,
            after_install=publish_matching_report,
            publication_committed=report_is_committed,
        ):
            raise SystemExit("Text-Fabric refused the generated dataset")
        stage_started = _stage("write_text_fabric", stage_started)

    metadata_count = sum(
        1 for kind in data.node_features.get("otype", {}).values() if kind == "document_metadata"
    )
    metadata_summary = f", {metadata_count} public metadata records" if public_metadata is not None else ""
    classification_summary = (
        f", {len(historical_classifications.documents)} historical classification records"
        if historical_classifications is not None
        else ""
    )
    print(f"timing: total {perf_counter() - total_started:.3f}s", flush=True)
    print(
        f"converted {len(books)} OCP files to {args.output} "
        f"({data.max_slot} word slots, {data.max_node} total nodes, "
        f"{data.oslots_edge_count} oslots edges{metadata_summary}{classification_summary}); "
        f"parity report: {report_path}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
