import stat
import zipfile
from pathlib import Path

import pytest

from ecdat.cbom import generate_cbom
from ecdat.ingestion import IngestionLimits, RepositoryIngestionError, prepare_repository
from ecdat.scanner import scan_path


def _write_zip(path: Path, files: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def test_scans_zip_and_discovers_manifest_dependencies(tmp_path: Path) -> None:
    archive = tmp_path / "sample-repository.zip"
    _write_zip(
        archive,
        {
            "project/app.py": "import hashlib\ndigest = hashlib.md5(b'legacy')\n",
            "project/pyproject.toml": (
                "[project]\nname='sample'\nversion='0.1.0'\ndependencies=['cryptography>=43']\n"
            ),
            "project/node_modules/ignored.py": "import hashlib\nhashlib.sha1(b'x')\n",
        },
    )

    report = scan_path(archive)
    cbom = generate_cbom(archive)

    assert report.root == str(archive.resolve())
    assert report.scanned_files == 1
    assert [finding.algorithm for finding in report.findings] == ["MD5"]
    assert cbom["metadata"]["component"]["name"] == "sample-repository"
    assert any(component["name"] == "cryptography" for component in cbom["components"])


@pytest.mark.parametrize(
    "member_name",
    ["../escape.py", "/absolute.py", "folder/../../escape.py", "folder\\escape.py"],
)
def test_rejects_unsafe_zip_paths(tmp_path: Path, member_name: str) -> None:
    archive = tmp_path / "unsafe.zip"
    _write_zip(archive, {member_name: "print('unsafe')"})

    with pytest.raises(RepositoryIngestionError, match="Unsafe ZIP member path"):
        scan_path(archive)


def test_rejects_zip_symlinks(tmp_path: Path) -> None:
    archive = tmp_path / "symlink.zip"
    member = zipfile.ZipInfo("link.py")
    member.create_system = 3
    member.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(member, "../../outside.py")

    with pytest.raises(RepositoryIngestionError, match="symlinks are not allowed"):
        scan_path(archive)


def test_enforces_file_count_and_size_limits(tmp_path: Path) -> None:
    archive = tmp_path / "large.zip"
    _write_zip(archive, {"one.py": "1234", "two.py": "5678"})

    with pytest.raises(RepositoryIngestionError, match="more than 1 files"):
        with prepare_repository(archive, limits=IngestionLimits(max_files=1)):
            pass

    with pytest.raises(RepositoryIngestionError, match="member exceeds 3 bytes"):
        with prepare_repository(archive, limits=IngestionLimits(max_file_size=3)):
            pass


def test_temporary_extraction_is_cleaned_up(tmp_path: Path) -> None:
    archive = tmp_path / "repository.zip"
    _write_zip(archive, {"app.py": "print('ok')"})

    with prepare_repository(archive) as repository:
        extracted_root = repository.root
        assert extracted_root.exists()

    assert not extracted_root.exists()


@pytest.mark.parametrize(
    ("paths", "reason"),
    [
        ({"node_modules/CON.py": ""}, "unsafe member name"),
        ({"node_modules/CONIN$.py": ""}, "unsafe member name"),
        ({"folder/stream:alias.py": ""}, "unsafe member name"),
        ({"nested/./file.py": ""}, "unsafe member name"),
        ({"file.py": "", "FILE.py": ""}, "duplicate paths"),
        ({"folder": "", "folder/app.py": ""}, "used as a directory"),
    ],
)
def test_cli_shared_ingestion_checks_all_member_names(tmp_path, paths, reason):
    archive = tmp_path / "invalid.zip"
    _write_zip(archive, paths)
    with pytest.raises(RepositoryIngestionError, match=reason):
        scan_path(archive)


def test_cli_shared_ingestion_rejects_bomb_inside_ignored_directory(tmp_path):
    archive = tmp_path / "ratio.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as output:
        output.writestr("node_modules/ignored.txt", "X" * (1024 * 1024))
    with pytest.raises(RepositoryIngestionError, match="compression-ratio"):
        scan_path(archive)


def test_cli_shared_ingestion_bounds_directory_members(tmp_path):
    archive = tmp_path / "members.zip"
    _write_zip(archive, {"node_modules/first/": "", "node_modules/second/": ""})
    with pytest.raises(RepositoryIngestionError, match="ZIP metadata"):
        with prepare_repository(archive, limits=IngestionLimits(max_members=1)):
            pass


def test_cli_shared_ingestion_rejects_symlink_inside_ignored_directory(tmp_path):
    archive = tmp_path / "symlink-ignored.zip"
    member = zipfile.ZipInfo("node_modules/link.py")
    member.create_system = 3
    member.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(member, "untrusted-target")
    with pytest.raises(RepositoryIngestionError, match="symlinks are not allowed"):
        scan_path(archive)
