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
    with TemporaryDirectory(prefix="ocp-december-") as tmp:
        target = Path(tmp) / "tf"
        assert main(["convert", str(docs), "--output", str(target),
                     "--upstream-commit", PIN]) == 0
        report = json.loads((target / "conversion-report.json").read_text())
        assert report["status"] == "ok", report
        assert report["source"]["readings"] == report["graph"]["readings"]
        assert report["provenance"]["upstream_commit"] == PIN
        api = Fabric(locations=[str(target)], modules=[""], silent="deep").load(
            "ocp_book version_id version_kind source_file source_sha256 source_ref",
            silent="deep")
        assert api is not None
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
        # A native TEI work may be explicitly deferred until #253, but never
        # silently dropped or imported twice.
        death = [n for n in api.F.otype.s("book") if api.F.ocp_book.v(n) == "DeathJos"]
        excluded = report["diagnostics"]["excluded_source_layers"]
        assert sum(row["path"] == "tei/DeathJos.xml" for row in excluded) == 1
        if not death:
            assert any(row["path"] == "DeathJos.xml" for row in excluded)
        else:
            assert len(death) == 1


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
