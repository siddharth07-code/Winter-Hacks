import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import networkx as nx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

from ecdat.assessment import assess_path
from ecdat.cbom import generate_cbom
from ecdat.graph import graph_path, graphml
from ecdat.graph_inputs import GraphLimitError, GraphLimits
from ecdat.graph_models import EdgeKind, GraphNode, GraphReport, NodeKind, Resolution
from ecdat.ingestion import IngestionLimits, RepositoryIngestionError
from ecdat.scanner import scan_path


def _write(root: Path, files: dict[str, str | bytes]) -> None:
    for name, contents in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents.encode() if isinstance(contents, str) else contents)


def _node(report: GraphReport, kind: NodeKind, label: str) -> GraphNode:
    return next(node for node in report.nodes if node.type == kind and node.data.label == label)


def test_python_imports_relative_src_alias_and_ambiguous_names(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "src/pkg/__init__.py": "",
            "src/pkg/consumer.py": (
                "from .crypto import digest as calculate\n"
                "from . import helper as util\n"
                "import pkg.crypto as sibling\n"
                "import hashlib as hashes\n"
                "import cryptography\n"
                "import missing\n"
                "import duplicate\n"
                "# import invented\n"
            ),
            "src/pkg/crypto.py": "from hashlib import sha256\n",
            "src/pkg/helper.py": "",
            "src/duplicate.py": "",
            "duplicate.py": "",
            "pyproject.toml": '[project]\ndependencies = ["cryptography>=51"]\n',
        },
    )
    report = graph_path(tmp_path, impact=["src/pkg/consumer.py"])
    imports = {
        edge.data.evidence.line: edge
        for edge in report.edges
        if edge.type == EdgeKind.IMPORTS and edge.data.evidence.path == "src/pkg/consumer.py"
    }
    assert set(imports) == set(range(1, 8))
    crypto = _node(report, NodeKind.MODULE, "pkg.crypto")
    helper = _node(report, NodeKind.MODULE, "pkg.helper")
    assert imports[1].target == imports[3].target == crypto.id
    assert imports[1].data.resolution == Resolution.CONFIRMED
    assert imports[1].data.evidence.relative_level == 1
    assert imports[1].data.evidence.imported_member == "digest"
    assert imports[1].data.evidence.aliases == ("calculate",)
    assert imports[2].target == helper.id and imports[2].data.resolution == Resolution.INFERRED
    assert imports[3].data.resolution == Resolution.INFERRED
    assert imports[4].target == _node(report, NodeKind.LIBRARY, "hashlib").id
    assert imports[5].target == _node(report, NodeKind.LIBRARY, "cryptography").id
    assert imports[6].data.resolution == imports[7].data.resolution == Resolution.UNRESOLVED
    assert set(report.impacts[0].unresolved_dependencies) == {imports[6].target, imports[7].target}


def test_js_typescript_aliases_require_reexports_and_unresolved(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "tsconfig.json": '{"compilerOptions":{"baseUrl":".","paths":{"@/*":["src/*"]}}}',
            "src/app.ts": (
                'import { digest as hash } from "@/core";\n'
                'export { digest } from "./core.ts";\n'
                'const { digest: calculate } = require("./core");\n'
                'import * as secure from "node:crypto";\n'
                'import "@vendor/pkg/subpath";\n'
                'import "./missing";\n'
                'import "@alias/no-config";\n'
                "import(lookupName);\n"
                'import("https://example.org/secret-should-not-appear");\n'
                "const fake = \"require('something')\";\n"
            ),
            "src/core.ts": "export const digest = () => 1;\n",
            "src/loader.cjs": "const tool = require('./folder');\n",
            "src/folder/index.js": "module.exports = {};\n",
        },
    )
    report = graph_path(tmp_path)
    imports = {
        edge.data.evidence.line: edge
        for edge in report.edges
        if edge.type == EdgeKind.IMPORTS and edge.data.evidence.path == "src/app.ts"
    }
    assert set(imports) == set(range(1, 10))
    core = _node(report, NodeKind.MODULE, "src/core.ts")
    assert imports[1].target == imports[2].target == imports[3].target == core.id
    assert imports[1].data.resolution == Resolution.INFERRED
    assert imports[1].data.evidence.aliases == ("hash",)
    assert imports[2].data.resolution == Resolution.CONFIRMED
    assert imports[3].data.evidence.aliases == ("calculate",)
    assert imports[4].data.evidence.aliases == ("secure",)
    assert imports[4].target == _node(report, NodeKind.LIBRARY, "crypto").id
    assert imports[5].target == _node(report, NodeKind.LIBRARY, "@vendor/pkg").id
    assert imports[6].data.resolution == imports[8].data.resolution == Resolution.UNRESOLVED
    assert imports[9].data.evidence.specifier is None
    assert "secret-should-not-appear" not in json.dumps(report.to_dict())
    loader_import = next(
        edge
        for edge in report.edges
        if edge.type == EdgeKind.IMPORTS and edge.data.evidence.path == "src/loader.cjs"
    )
    assert loader_import.target == _node(report, NodeKind.MODULE, "src/folder/index.js").id
    assert loader_import.data.resolution == Resolution.INFERRED


def test_java_static_and_go_package_relationships(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "go.mod": "module example.org/demo\ngo 1.24\n",
            "cmd/app.go": (
                'package main\nimport (\n signer "example.org/demo/signing"\n'
                ' "example.org/demo/missing"\n "crypto/rsa"\n)\n'
            ),
            "signing/one.go": "package signatures\n",
            "signing/two.go": "package signatures\n",
            "signing/one_test.go": "package signatures_test\n",
            "java/p/Alpha.java": (
                "package p;\nimport q.Bravo;\nimport static q.Bravo.sign;\n"
                "import q.*;\nimport java.security.MessageDigest;\nclass Alpha {}\n"
            ),
            "java/q/Bravo.java": "package q;\npublic class Bravo {}\n",
        },
    )
    report = graph_path(tmp_path)
    nodes = {node.id: node for node in report.nodes}
    go_imports = {
        edge.data.evidence.specifier: edge
        for edge in report.edges
        if edge.type == EdgeKind.IMPORTS and edge.data.evidence.path == "cmd/app.go"
    }
    signer = go_imports["example.org/demo/signing"]
    assert signer.data.resolution == Resolution.CONFIRMED and signer.data.evidence.aliases == (
        "signer",
    )
    assert {
        nodes[edge.target].data.path
        for edge in report.edges
        if edge.type == EdgeKind.DEFINED_IN and edge.source == signer.target
    } == {"signing/one.go", "signing/two.go"}
    assert go_imports["example.org/demo/missing"].data.resolution == Resolution.UNRESOLVED
    assert nodes[go_imports["crypto/rsa"].target].type == NodeKind.LIBRARY
    java_imports = {
        edge.data.evidence.line: edge
        for edge in report.edges
        if edge.type == EdgeKind.IMPORTS and edge.data.evidence.path == "java/p/Alpha.java"
    }
    assert (
        java_imports[2].target
        == java_imports[3].target
        == _node(report, NodeKind.MODULE, "q.Bravo").id
    )
    assert java_imports[3].data.evidence.imported_member == "sign"
    assert java_imports[4].data.evidence.imported_member == "*"
    assert java_imports[4].data.resolution == Resolution.UNRESOLVED
    assert (
        java_imports[5].target == _node(report, NodeKind.LIBRARY, "java.security.MessageDigest").id
    )


def test_impact_analyzes_direct_and_indirect_paths_and_confidence(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "entry.py": "import facade\n",
            "facade.py": "import adapter\n",
            "adapter.py": "import crypto_core as c\n",
            "crypto_core.py": 'import hashlib\nimport missing\nhashlib.md5(b"data")\n',
            "src/ts/app.ts": "import './core';\n",
            "src/ts/core.ts": "import './support.ts';\n",
            "src/ts/support.ts": "",
        },
    )
    initial = graph_path(tmp_path)
    algorithm = _node(initial, NodeKind.ALGORITHM, "MD5")
    report = graph_path(tmp_path, impact=[algorithm.id, "entry.py", "src/ts/core.ts"])
    graph_nodes = {node.id: node for node in report.nodes}

    def names(ids: tuple[str, ...]) -> set[str]:
        return {graph_nodes[node_id].data.label for node_id in ids}

    impacts = {item.subject: item for item in report.impacts}
    md5 = impacts[algorithm.id]
    assert names(md5.evidence_files) == {"crypto_core.py"}
    assert names(md5.seed_modules) == {"crypto_core"}
    assert names(md5.direct_dependents) == {"adapter"}
    assert names(md5.transitive_dependents) == {"facade", "entry"}
    assert names(md5.confirmed_structural_dependents) == {"adapter", "facade", "entry"}
    assert names(md5.structural_blast_radius) == {"crypto_core", "adapter", "facade", "entry"}
    assert names(md5.unresolved_dependencies) == {"missing"}
    assert md5.runtime_impact == "unknown"
    entry = impacts[_node(report, NodeKind.FILE, "entry.py").id]
    assert names(entry.direct_dependencies) == {"facade"}
    assert names(entry.transitive_dependencies) == {"adapter", "crypto_core", "hashlib"}
    ts = impacts[_node(report, NodeKind.FILE, "src/ts/core.ts").id]
    assert names(ts.direct_dependents) == {"src/ts/app.ts"}
    assert ts.confirmed_structural_dependents == ()
    missing = _node(report, NodeKind.UNRESOLVED, "missing")
    unresolved = graph_path(tmp_path, impact=[missing.id]).impacts[0]
    assert names(unresolved.unresolved_references) == {"crypto_core"}
    assert names(unresolved.evidence_files) == {"crypto_core.py"}
    assert unresolved.structural_blast_radius == ()


def test_sccs_self_cycles_and_dependency_first_risk_order(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "base.py": 'import hashlib\nhashlib.sha256(b"x")\n',
            "dependent.py": 'import base\nimport hashlib\nhashlib.md5(b"x")\n',
            "urgent.py": 'import hashlib\nhashlib.md5(b"y")\n',
            "cycle_a.py": "import cycle_b\n",
            "cycle_b.py": "import cycle_a\nimport base\n",
            "self_loop.py": "import self_loop\n",
            "tie_a.py": "",
            "tie_b.py": "",
        },
    )
    report = graph_path(tmp_path)
    modules = {node.id: node.data.label for node in report.nodes if node.type == NodeKind.MODULE}
    cycles = {
        frozenset(modules[module] for module in item.modules): len(item.cycle_edges)
        for item in report.strongly_connected_components
        if item.cyclic
    }
    assert cycles == {frozenset({"cycle_a", "cycle_b"}): 2, frozenset({"self_loop"}): 1}
    index = {
        modules[module]: position
        for position, item in enumerate(report.migration_order)
        for module in item.modules
    }
    assert index["urgent"] < index["base"] < index["dependent"]
    assert index["base"] < index["cycle_a"] == index["cycle_b"]
    dependent = report.migration_order[index["dependent"]]
    assert dependent.priority_score == 85
    assert dependent.prerequisite_components == (
        report.migration_order[index["base"]].component_id,
    )
    loop = report.migration_order[index["self_loop"]]
    assert loop.human_review and any("cycle" in reason for reason in loop.review_reasons)
    assert all(report.migration_order[index[name]].human_review for name in ("tie_a", "tie_b"))


def test_migration_plan_has_zero_candidates_for_non_crypto_modules(tmp_path: Path) -> None:
    _write(tmp_path, {"app.tsx": "export const App = () => <div />;\n"})
    report = graph_path(tmp_path)
    assert len(report.migration_order) == 1
    assert report.migration_plan is not None
    assert report.migration_plan.candidates == report.migration_plan.components == ()


def test_migration_plan_keeps_transitive_context_and_cycles(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "crypto_base.py": 'import hashlib\nhashlib.md5(b"x")\n',
            "bridge.py": 'import crypto_base\nimport hashlib\nhashlib.sha256(b"x")\n',
            "upgrade.py": 'import bridge\nimport peer\nimport hashlib\nhashlib.md5(b"y")\n',
            "peer.py": "import upgrade\n",
            "consumer.py": "import upgrade\n",
            "unrelated.tsx": "export const App = () => <div />;\n",
        },
    )
    graph = graph_path(tmp_path)
    plan = graph.migration_plan
    assert plan is not None
    assert [(item.algorithm, item.priority.level) for item in plan.candidates] == [
        ("MD5", "immediate"),
        ("MD5", "immediate"),
    ]
    assert [(item.algorithm, item.priority.level) for item in plan.monitor] == [
        ("SHA-256", "monitor")
    ]
    assert graph_path(tmp_path).migration_plan == plan
    assert all(item.recommendations and item.evidence.occurrence_ref for item in plan.candidates)
    names = {node.id: node.data.label for node in graph.nodes}
    groups = {
        frozenset(names[module] for module in step.modules): step.component_id
        for step in graph.migration_order
    }
    base, bridge, cycle, consumer = (
        groups[frozenset(key)]
        for key in (
            ("crypto_base",),
            ("bridge",),
            ("upgrade", "peer"),
            ("consumer",),
        )
    )
    context = {item.component_id: item for item in plan.components}
    assert list(context) == [base, bridge, cycle, consumer]
    unrelated = {
        node.id
        for node in graph.nodes
        if node.type == NodeKind.MODULE and node.data.path == "unrelated.tsx"
    }
    assert unrelated
    assert all(
        not unrelated.intersection(step.modules)
        for step in graph.migration_order
        if step.component_id in context
    )
    assert context[cycle].prerequisite_components == (bridge,)
    assert context[bridge].prerequisite_components == (base,)
    assert context[cycle].consumer_components == (consumer,)
    assert not context[bridge].assessment_ids and not context[consumer].assessment_ids
    assert any("cycle" in reason for reason in context[cycle].structural_review_reasons)
    edges = {edge.id: edge for edge in graph.edges}
    cycle_imports = [edges[id_] for id_ in context[cycle].import_edges]
    assert any(edge.data.resolution == Resolution.INFERRED for edge in cycle_imports)
    assert any(edge.data.resolution == Resolution.CONFIRMED for edge in cycle_imports)
    assert all(
        edges[item.assessment_edge_id].data.evidence == item.evidence for item in plan.candidates
    )


def test_assessment_certificate_cbom_links_and_private_key_exclusion(tmp_path: Path) -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ECDAT fixture")])
    subject_key = ec.generate_private_key(ec.SECP256R1())
    issuer_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(subject_key.public_key())
        .serial_number(7)
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=1))
        .sign(issuer_key, hashes.SHA256())
    )
    _write(
        tmp_path,
        {
            "crypto.py": 'import hashlib\nhashlib.sha1(b"key-content-canary")\n',
            "certs/example.pem": certificate.public_bytes(serialization.Encoding.PEM),
            "certs/example.der": certificate.public_bytes(serialization.Encoding.DER),
            "certs/private.pem": (
                "-----BEGIN PRIVATE KEY-----\n"
                "private-key-material-canary\n"
                "-----END PRIVATE KEY-----\n"
            ),
        },
    )
    report = graph_path(tmp_path)
    graph_assessments = [node for node in report.nodes if node.type == NodeKind.ASSESSMENT]
    assert len(graph_assessments) == 5
    assessed = assess_path(tmp_path)
    assert {node.data.assessment_id for node in graph_assessments} == {
        f"{item.evidence.finding_id}/{item.role}" for item in assessed.assessments
    }
    assert {node.data.finding_id for node in graph_assessments} == {
        item.finding_id for item in scan_path(tmp_path).findings
    }
    cbom = generate_cbom(tmp_path)
    refs = {
        occurrence["bom-ref"]
        for component in cbom["components"]
        for occurrence in component.get("evidence", {}).get("occurrences", ())
    }
    assert {node.data.occurrence_ref for node in graph_assessments} == refs
    assert report.migration_plan is not None
    certificate_candidates = [
        item for item in report.migration_plan.candidates if item.role == "certificate_signature"
    ]
    assert len(certificate_candidates) == 2
    assert all(not item.source_modules for item in certificate_candidates)
    assert {item.evidence.path for item in certificate_candidates} == {
        "certs/example.pem",
        "certs/example.der",
    }
    assert all(item.evidence.occurrence_ref in refs for item in certificate_candidates)
    assert any(
        item.role == "certificate_subject_key"
        for item in report.migration_plan.insufficient_evidence
    )
    assert report.migration_plan.candidate_work_item_count == 2
    (work_item,) = report.migration_plan.certificate_work_items
    assert work_item.fingerprint_sha256 == certificate.fingerprint(hashes.SHA256()).hex()
    assert {action.role for action in work_item.actions} == {
        "certificate_signature",
        "certificate_subject_key",
    }
    entries = {
        item.assessment_id: item
        for item in (
            *report.migration_plan.candidates,
            *report.migration_plan.insufficient_evidence,
        )
    }
    for action in work_item.actions:
        occurrences = [entries[id_].evidence for id_ in action.assessment_ids]
        assert {evidence.path for evidence in occurrences} == {
            "certs/example.pem",
            "certs/example.der",
        }
        assert len({evidence.occurrence_ref for evidence in occurrences}) == 2
    certificates = [node for node in report.nodes if node.type == NodeKind.CERTIFICATE]
    assert len(certificates) == 1
    certificate_node = certificates[0]
    assert {edge.type for edge in report.edges if edge.source == certificate_node.id} == {
        EdgeKind.SUBJECT_KEY,
        EdgeKind.CERTIFICATE_SIGNATURE,
        EdgeKind.ASSESSED_BY,
    }
    result = graph_path(tmp_path, impact=[certificate_node.id]).impacts[0]
    assert len(result.evidence_files) == 2 and not result.structural_blast_radius
    for text in (json.dumps(report.to_dict()), graphml(report)):
        assert "key-material-canary" not in text and "key-content-canary" not in text
        assert "BEGIN CERTIFICATE" not in text and "BEGIN PRIVATE KEY" not in text


def test_folder_zip_determinism_and_graphml_round_trip(tmp_path: Path) -> None:
    folder = tmp_path / "repo"
    files = {
        "core.py": 'import hashlib\nhashlib.md5(b"x")\n',
        "consumer.py": "import core\nimport core as other\n",
    }
    _write(folder, files)
    archive = tmp_path / "repo.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for path, source in reversed(list(files.items())):
            zipped.writestr(path, source.replace("\n", "\r\n"))
    report = graph_path(folder, impact=["core.py"])
    zipped_report = graph_path(archive, impact=["core.py"])
    assert (
        report.to_dict()
        == zipped_report.to_dict()
        == graph_path(folder, impact=["core.py"]).to_dict()
    )
    assert graphml(report) == graphml(zipped_report)
    parsed = nx.parse_graphml(graphml(report), force_multigraph=True)
    assert parsed.is_directed()
    assert set(parsed.nodes()) == {node.id for node in report.nodes}
    assert {key for _, _, key in parsed.edges(keys=True)} == {edge.id for edge in report.edges}
    assert len([edge for edge in report.edges if edge.type == EdgeKind.IMPORTS]) == 3


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        (GraphLimits(max_entries=1), "entry limit"),
        (GraphLimits(ingestion=IngestionLimits(max_files=1)), "file count limit"),
        (GraphLimits(ingestion=IngestionLimits(max_file_size=2)), "input size limit"),
        (GraphLimits(max_imports=0), "import observation limit"),
        (GraphLimits(max_findings=0), "finding limit"),
        (GraphLimits(max_nodes=1), "node limit"),
        (GraphLimits(max_edges=0), "edge limit"),
    ],
)
def test_graph_limits_are_enforced(tmp_path: Path, limits: GraphLimits, message: str) -> None:
    _write(tmp_path, {"a.py": "import hashlib\nhashlib.md5(b'x')\n", "b.py": ""})
    with pytest.raises(GraphLimitError, match=message):
        graph_path(tmp_path, limits=limits)


def test_graph_ignores_symlinks_and_rejects_unsafe_zip(tmp_path: Path) -> None:
    folder = tmp_path / "repo"
    _write(folder, {"ok.py": ""})
    outside = tmp_path / "outside.py"
    outside.write_text("import secrets\n", encoding="utf-8")
    (folder / "shortcut.py").symlink_to(outside)
    assert {node.data.path for node in graph_path(folder).nodes if node.type == NodeKind.FILE} == {
        "ok.py"
    }
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("../escape.py", "import os\n")
    with pytest.raises(RepositoryIngestionError, match="Unsafe ZIP"):
        graph_path(archive)


def test_empty_and_partial_graphs_produce_consistent_reports(tmp_path: Path) -> None:
    empty = graph_path(tmp_path)
    assert empty.nodes == empty.edges == empty.migration_order == ()
    _write(
        tmp_path,
        {
            "broken.ts": "import './good.ts';\nconst incomplete =",
            "undecodable.py": b"\xff",
            "good.ts": "export const valid = true;",
        },
    )
    report = graph_path(tmp_path, impact="good.ts")
    assert set(report.errors) == {
        "broken.ts: syntax errors may limit graph coverage",
        "undecodable.py: UnicodeDecodeError while reading or parsing graph input",
    }
    assert len(report.impacts[0].direct_dependents) == 1
    assert _node(report, NodeKind.FILE, "undecodable.py").data.path == "undecodable.py"
