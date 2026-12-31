"""December OCP acceptance: immutable, unmodified upstream checkout."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from pseudepigrapha_tf.cli import main
from tf.fabric import Fabric

PIN = "95da2588e0bf9caaf3dce924ecd55d187c139f49"
CHANGED = {"PenAdam", "THez", "ElMod", "OrMan", "TJob", "ThrenSeila"}


def verify_catalogue(repo, api):
    """Check all catalogue claims against disk, native source books and stubs."""
    import csv
    from pseudepigrapha_tf.catalog import catalog_lookup

    path = repo / "data/master_crosswalk.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    data = repo / "static/data"
    entries = json.loads((data / "catalog.json").read_text(encoding="utf-8"))
    stubs = {entry["id"]: entry for entry in entries}
    result = catalog_lookup(api, path.read_bytes())
    records = {r["ocp_canon_id"]: r for r in result["records"]}
    assert len(entries) == len(stubs) == len(rows) == 299
    assert stubs.keys() == records.keys()
    assert result["counts"] == {
        "catalog_records": 299, "exact_tf_match": 61, "matched_tf_files": 61,
        "declared_filename_not_in_tf": 28, "no_declared_filename": 210,
        "unmatched_tf_files": 8,
    }, result["counts"]
    docs = repo / "static/docs"
    sources = {p.name for p in docs.glob("*.xml")} - {"ApDan_TEI.xml"}
    assert set(result["unmatched_tf_files"]) == sources - {r["ocp_xml"] for r in rows}
    assert "PenAdam.xml" in result["unmatched_tf_files"]
    for row in rows:
        key, name = row["ocp_canon_id"], row["ocp_xml"]
        entry, record = stubs[key], records[key]
        live = name in sources
        expected = ("exact_tf_match" if live else "declared_filename_not_in_tf"
                    if name else "no_declared_filename")
        assert record["match_status"] == expected, key
        assert entry["filename"] == (name if live else ""), key
        assert entry["status"] == ("live" if live else "staged"
                                   if row["status"] == "In Progress / Staged" else "gap"), key
        override = data / "overrides" / (key + ".json")
        edits = json.loads(override.read_text(encoding="utf-8")) if override.exists() else {}
        for field, column in (("title", "standard_title"), ("lang", "primary_language"),
                              ("cant", "cant_no"), ("cavt", "cavt_no"),
                              ("section", "section"), ("dossier", "dossier")):
            assert entry[field] == edits.get(field, row[column]), (key, field)
        for ref in ("denis", "ditommaso", "otp", "apot", "aot"):
            column = "sparks" if ref == "aot" else ref
            assert entry["concordance"][ref] == row[column + "_ref"], (key, ref)
        if live:
            digest = sha256((docs / name).read_bytes()).hexdigest()
            assert {v["source_sha256"] for v in record["tf_source_versions"]} == {digest}, key
        else:
            assert not record["tf_source_versions"], key
    assert len(records["CAVT-117"]["tf_source_versions"]) == 2
    for key, name in {"117": "DeathJos", "121": "Amram", "133": "ElMod",
                      "166": "HistRech", "177": "THez"}.items():
        assert stubs["CAVT-" + key]["filename"] == name + ".xml"
    assert not records["CAVT-084"]["ocp_xml"] and not records["CAVT-168"]["ocp_xml"]


def verify_deathjos(docs: Path, target: Path):
    tf = Fabric(locations=[str(target)], modules=[""], silent="deep")
    nodes = tf.explore(silent="deep", show=True)["nodes"]
    features = [n for n in nodes if n.startswith("tei_")]
    api = tf.load(" ".join(features + [
        "tei_parent", "tei_unit", "ocp_book", "source_ref", "version_kind",
        "version_title", "translation_unit_of", "reading_of", "reading_text",
    ]), silent="deep")
    assert api
    F = api.F
    root, = F.otype.s("tei_TEI")
    assert F.tei_status.v(root) == "draft"
    assert len(F.otype.s("tei_lb")) == 653
    assert len(F.otype.s("tei_gap")) == 79
    assert len(F.otype.s("tei_choice")) == 14
    assert [sum(F.tei_layer.v(n) == layer for n in F.otype.s("tei_ab"))
            for layer in ("diplomatic", "normalized", "translation")] == [27, 14, 14]

    for page in F.otype.s("tei_pb"):
        folio = F.tei_attr_n.v(page)
        assert api.T.sectionFromNode(page)[1:] == (folio, "a")
    assert any(F.tei_has_gap.v(n) for n in F.otype.s("word"))

    def compare(element, node):
        assert F.otype.v(node) == "tei_" + element.tag.split("}")[1]
        for key, value in element.attrib.items():
            name = key.replace("{http://www.w3.org/XML/1998/namespace}", "xml_")
            assert getattr(F, "tei_attr_" + name).v(node) == value
        assert (F.tei_text.v(node) or "") == (element.text or "")
        assert (F.tei_tail.v(node) or "") == (element.tail or "")
        children = sorted(api.E.tei_parent.t(node), key=F.tei_order.v)
        for child, target_node in zip(element, children, strict=True):
            compare(child, target_node)

    compare(ET.parse(docs / "DeathJos.xml").getroot(), root)
    books = [n for n in F.otype.s("book") if F.ocp_book.v(n) == "DeathJos"]
    assert len(books) == 3 and any(F.ocp_book.v(n) == "ElMod" for n in F.otype.s("book"))
    for block in F.otype.s("tei_ab"):
        unit, = api.E.tei_unit.f(block)
        assert F.source_ref.v(unit) == F.tei_attr_n.v(block)
        section = api.T.sectionFromNode(unit)
        verse = api.T.nodeFromSection(section)
        assert unit in api.L.d(verse, otype="unit")
        if F.tei_layer.v(block) == "translation":
            source, = api.E.translation_unit_of.f(unit)
            assert F.version_title.v(source) == "Normalized (draft)"
            assert F.source_ref.v(source) == F.source_ref.v(unit)
        if F.tei_layer.v(block) == "diplomatic" and F.source_ref.v(unit) == "162r.a":
            reading, = api.E.reading_of.t(unit)
            assert "ወስብሐት" in F.reading_text.v(reading)
            assert "ግብጽ፡[illegible]፡ብእ" in F.reading_text.v(reading)


def verify_revised_sources(docs: Path):
    """Check editorial divisions and witness assignments against the pinned XML."""
    from collections import Counter
    from pseudepigrapha_tf.conversion import build_tf_data
    from pseudepigrapha_tf.parser import parse_bytes

    def parse(name):
        return parse_bytes((docs / name).read_bytes(), source_path=name)

    data = build_tf_data([parse(name + ".xml") for name in sorted(CHANGED - {"ElMod"})])
    f = data.node_features
    editions = {
        (f["ocp_book"][n], f["author"].get(n), tuple(json.loads(f["division_labels"][n])))
        for n, kind in f["otype"].items() if kind == "book"
    }
    assert {
        ("PenAdam", "Issaverdens 1901", ("Page",)),
        ("THez", "Charles 1900", ("Chapter", "Verse")),
        ("OrMan", "Ryle 1913", ("Chapter", "Verse")),
        ("ThrenSeila", "James 1893", ("Section",)),
        ("ThrenSeila", "James 1917", ("Section",)),
    } <= editions

    greek = ET.parse(docs / "TJob.xml").find("version[@title='Greek']")
    expected = Counter(
        (chapter.get("number") + ":" + verse.get("number"), unit.get("id"),
         reading.get("option"), witness)
        for chapter in greek.findall("text/div")
        for verse in chapter.findall("div")
        for unit in verse.findall("unit")
        for reading in unit.findall("reading")
        for witness in reading.get("mss", "").split()
    )
    actual = Counter(
        (f["source_ref"][n], f["unit_id"][n], f["reading_option_source"].get(n),
         f["ms_abbrev"][w])
        for n, targets in data.edge_features["witness"].items()
        if f["ocp_book"][n] == "TJob" and f["version_title"][n] == "Greek"
        for w in targets
    )
    assert sum(expected.values()) == 25255
    assert actual == expected


def verify(repo: Path):
    docs = repo / "static" / "docs"
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()
    assert git("rev-parse", "HEAD") == PIN
    assert not git("status", "--porcelain", "--untracked-files=all", "--", "static/docs")
    roots = {p.stem: ET.parse(p).getroot().tag for p in docs.glob("*.xml")}
    assert len(roots) == 70
    assert roots["DeathJos"] == "{http://www.tei-c.org/ns/1.0}TEI"
    assert all(roots[work] == "book" for work in CHANGED)
    assert (docs / "DeathJos.xml").read_bytes() == (docs / "tei/DeathJos.xml").read_bytes()
    verify_revised_sources(docs)
    from pseudepigrapha_tf.deathjos import tree_matches
    from pseudepigrapha_tf.source import load_source_directory
    from pseudepigrapha_tf.conversion import build_tf_data
    with TemporaryDirectory() as isolated:
        path = Path(isolated) / "DeathJos.xml"
        path.write_bytes((docs / path.name).read_bytes())
        native_books, _ = load_source_directory(isolated)
        native = build_tf_data(native_books)
        assert tree_matches(path, native)
        for name in ("tei_parent", "tei_unit"):
            mapping = native.edge_features[name]
            node, links = mapping.popitem()
            assert not tree_matches(path, native)
            mapping[node] = links
        assert tree_matches(path, native)
    # Independently establish the scope of the real ElMod translation.
    from pseudepigrapha_tf.parser import parse_bytes, parse_file
    elmod = docs / "ElMod.xml"
    xml = ET.parse(elmod).getroot()
    raw_versions = xml.findall("version")
    assert len(raw_versions) == 3
    assert [u.get("id") for u in raw_versions[0].iter("unit")] == ["1", "2", "3", "4", "5"]
    assert [[u.get("id") for u in v.iter("unit")] for v in raw_versions[1:]] == [["en_1"], ["fr_1"]]
    parsed = parse_bytes(elmod.read_bytes(), source_path=elmod.name)
    assert parse_file(elmod.resolve()).generated_translations == parsed.generated_translations
    assert len(parsed.versions) == 1
    assert len(parsed.generated_translations) == 2
    assert all(t.source_version_index == 0 for t in parsed.generated_translations)
    assert all(t.alignment_granularity == "passage" for t in parsed.generated_translations)
    from pseudepigrapha_tf.conversion import build_tf_data
    graph = build_tf_data([parsed])
    kinds = graph.node_features["version_kind"]
    units = {n for n, t in graph.node_features["otype"].items() if t == "unit"}
    original = {n for n in units if kinds[n] == "source"}
    # Compare each witness assignment and omission directly with the XML.
    from collections import Counter
    expected = Counter(
        (unit.get("id"), witness, text, not text)
        for unit in raw_versions[0].iter("unit")
        for reading in unit.findall("reading")
        for text in [(reading.text or "").strip()]
        for witness in reading.get("mss", "").split()
    )
    features = graph.node_features
    actual = Counter(
        (features["unit_id"][unit], features["ms_abbrev"][ms],
         features["reading_text"].get(reading, ""),
         features["is_omission"].get(reading) == 1)
        for unit in original
        for reading, targets in graph.edge_features["reading_of"].items() if unit in targets
        for ms in graph.edge_features["witness"][reading]
    )
    assert actual == expected and actual["2", "A", "", True] == 1
    translated = units - original
    assert len(original) == 5 and len(translated) == 2
    assert graph.edge_features["translation_passage_of"] == {
        n: original for n in translated
    }
    assert not any(n in graph.edge_features.get("translation_unit_of", {})
                   for n in translated)
    from pseudepigrapha_tf.audit import build_conversion_report
    with TemporaryDirectory() as single:
        (Path(single) / elmod.name).write_bytes(elmod.read_bytes())

        def alignment_ok():
            report = build_conversion_report(single, [parsed], graph)
            return report["semantic_checks"]["generated_translation_alignment"]

        assert alignment_ok()
        node = min(translated)
        passage = graph.edge_features["translation_passage_of"]
        exact = graph.edge_features.setdefault("translation_unit_of", {})
        complete = passage.pop(node)
        exact[node] = {next(n for n in original if features["unit_id"][n] == "1")}
        assert not alignment_ok()  # false exact match to unit 1
        assert build_conversion_report(single, [parsed], graph)["generated_translations"]["aligned_units"] == 1
        passage[node] = set()
        assert not alignment_ok()  # cleared key must not certify an exact link
        from pseudepigrapha_tf.conversion import _validate_generated_alignment
        try:
            _validate_generated_alignment(graph)
        except ValueError as exc:
            assert "whole-passage" in str(exc)
        else:
            raise AssertionError("empty passage with exact fallback accepted")
        passage[node] = complete
        assert not alignment_ok()  # mixed granularity
        del exact[node]
        passage[node] = complete - {max(original)}
        assert not alignment_ok()
        passage[node] = (complete - {max(original)}) | {node}
        assert not alignment_ok()  # right count, wrong owner
        passage[node] = complete
        first = min(original)
        parts = features["source_ref_parts"]
        saved = parts[first]
        parts[first] = '["Visions 2", "3", "5"]'
        assert not alignment_ok()
        parts[first] = saved
        assert alignment_ok()

    with TemporaryDirectory(prefix="ocp-december-") as tmp:
        target = Path(tmp) / "tf"
        manifest = json.loads((Path(__file__).resolve().parents[1] /
                               "agora.materializer.json").read_text())
        materializer, = manifest["materializers"]
        git_source, = (a for a in materializer["acquisition"] if a["type"] == "git")
        assert git_source["ref"] == PIN
        assert git_source["subpath"] == "static/docs"
        assert materializer["execution"]["module"] == "pseudepigrapha_tf.cli"
        args = [arg.format(source=docs, output=target, source_revision=PIN)
                for arg in materializer["execution"]["args"]]
        assert main(args) == 0
        verify_deathjos(docs, target)
        report = json.loads((target / "conversion-report.json").read_text())
        assert report["status"] == "ok", report
        assert report["source"]["readings"] == report["graph"]["readings"]
        assert report["provenance"]["upstream_commit"] == PIN
        api = Fabric(locations=[str(target)], modules=[""], silent="deep").load(
            "ocp_book version_id version_kind source_file source_sha256 source_ref",
            silent="deep")
        assert api is not None
        verify_catalogue(repo, api)
        from pseudepigrapha_tf.translations import Translations
        translation_api = Fabric(locations=[str(target)], modules=[""], silent="deep").load(
            " ".join((*Translations.REQUIRED_FEATURES, "translation_passage_of")), silent="deep")
        assert translation_api is not None
        translations = Translations(translation_api)
        versions = translations.versions(work="ElMod")
        assert len(versions) == 2
        for version in versions:
            records = translations.aligned_units(version["node"])
            assert len(records) == 1
            record = records[0]
            assert record["alignment_granularity"] == "passage"
            assert record["source_unit_ids"] == ("1", "2", "3", "4", "5")
            assert record["source_unit"] is None
            assert record["translation_text"]
            assert translations.aligned_to_source_units(version["node"], record["source_units"]) == records
            assert translations.aligned_to_source_units(
                version["node"], record["source_units"][:-1]) == ()

        from html import escape
        from pseudepigrapha_tf.web import load_local_comparison_web_app
        app = load_local_comparison_web_app(target, Path(__file__).resolve().parents[1] / "app")
        source_book = versions[0]["source_node"]
        verse, = api.L.d(source_book, otype="verse")
        section = api.T.sectionFromNode(verse)
        response = app.test_client().get("/compare", query_string={
            "work": "ElMod", "chapter": section[1], "verse": section[2],
        })
        page = response.get_data(as_text=True)
        assert response.status_code == 200, page[:500]
        assert page.count("Whole passage") == 2
        for version in versions:
            translated_text = translations.aligned_units(version["node"])[0]["translation_text"]
            assert page.count(escape(translated_text)) == 1
        for work in CHANGED:
            books = [n for n in api.F.otype.s("book") if api.F.ocp_book.v(n) == work]
            assert books, work
            for node in books:
                assert api.F.source_sha256.v(node) == sha256(
                    (docs / (work + ".xml")).read_bytes()).hexdigest()
            verses = [n for n in api.F.otype.s("verse") if api.F.ocp_book.v(n) == work]
            assert verses, work
            for verse in verses:
                assert api.T.nodeFromSection(api.T.sectionFromNode(verse)) == verse
        excluded = report["diagnostics"]["excluded_source_layers"]
        assert [row["path"] for row in excluded if row["path"].endswith("DeathJos.xml")] == ["tei/DeathJos.xml"]
        page = app.test_client().get("/compare", query_string={
            "work": "DeathJos", "chapter": "162r", "verse": "a",
        })
        assert page.status_code == 200
        html = page.get_data(as_text=True)
        assert "Diplomatic (draft)" in html and "Normalized (draft)" in html
        assert "the land of Egypt" in html and "[illegible]" in html
        later = app.test_client().get("/compare", query_string={
            "work": "DeathJos", "chapter": "168r", "verse": "a-lower",
        })
        assert later.status_code == 200 and "the land of Egypt" not in later.get_data(as_text=True)


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
