import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from noxapp.character_package import validate_package


def manifest(**changes):
    value = {
        "name": "mock-character",
        "version": "1.0",
        "api_version": "1.0",
        "entry_point": {"module": "character.py", "factory": "create_character"},
        "assets": ["assets/idle.svg"],
        "dependencies": [],
    }
    value.update(changes)
    return value


class CharacterPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.package_index = 0

    def make_directory_package(self, doc=None, entry_source="def create_character(): pass\n", asset=b"<svg/>"):
        self.package_index += 1
        package = self.root / ("package-%d" % self.package_index)
        (package / "assets").mkdir(parents=True)
        (package / "character.json").write_text(json.dumps(doc if doc is not None else manifest()), encoding="utf-8")
        (package / "character.py").write_text(entry_source, encoding="utf-8")
        (package / "assets" / "idle.svg").write_bytes(asset)
        return package

    def test_valid_directory_and_zip_pass_without_importing_entrypoint(self):
        marker = self.root / "executed.txt"
        code = "from pathlib import Path\nPath(%r).write_text('ran')\ndef create_character(): pass\n" % str(marker)
        package = self.make_directory_package(entry_source=code)
        report = validate_package(package)
        self.assertTrue(report.valid)
        self.assertTrue(report.compatible)
        self.assertFalse(marker.exists())

        archive_path = self.root / "candidate.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            for path in package.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(package).as_posix())
        zipped = validate_package(archive_path)
        self.assertTrue(zipped.valid)
        self.assertFalse(marker.exists())

    def test_reports_missing_assets_entrypoint_and_incompatible_api(self):
        doc = manifest(api_version="2.0", assets=["assets/missing.png"],
                       entry_point={"module": "absent.py", "factory": "create_character"})
        report = validate_package(self.make_directory_package(doc=doc))
        codes = {issue.code for issue in report.issues}
        self.assertFalse(report.valid)
        self.assertFalse(report.compatible)
        self.assertTrue({"api_incompatible", "missing_asset", "missing_entry_point"} <= codes)

    def test_version_report_separates_major_minor_and_runtime_compatibility(self):
        older = validate_package(self.make_directory_package(doc=manifest(api_version="1.0")))
        self.assertTrue(older.valid)
        self.assertTrue(older.compatible)  # legacy field means same major
        self.assertTrue(older.minor_compatible)
        self.assertEqual(older.api_version_relation, "older_minor")
        self.assertFalse(older.runtime_features_verified)

        exact = validate_package(self.make_directory_package(doc=manifest(api_version="1.1")))
        self.assertTrue(exact.valid)
        self.assertTrue(exact.compatible)
        self.assertTrue(exact.minor_compatible)
        self.assertEqual(exact.api_version_relation, "exact")

        newer = validate_package(self.make_directory_package(doc=manifest(api_version="1.2")))
        self.assertTrue(newer.valid)  # accepted for same-major static preflight only
        self.assertTrue(newer.compatible)
        self.assertFalse(newer.minor_compatible)
        self.assertEqual(newer.api_version_relation, "newer_minor")
        self.assertFalse(newer.runtime_features_verified)

        # A 1.0 host can structurally accept a 1.1 ZIP for inspection, but cannot
        # activate it based on this major-only result.
        with patch("noxapp.character_package.CHARACTER_API_VERSION", "1.0"):
            package_11_on_host_10 = validate_package(
                self.make_directory_package(doc=manifest(api_version="1.1")))
        self.assertTrue(package_11_on_host_10.valid)
        self.assertTrue(package_11_on_host_10.compatible)
        self.assertFalse(package_11_on_host_10.minor_compatible)
        self.assertEqual(package_11_on_host_10.api_version_relation, "newer_minor")
        self.assertFalse(package_11_on_host_10.runtime_features_verified)

        other_major = validate_package(self.make_directory_package(doc=manifest(api_version="2.0")))
        self.assertFalse(other_major.valid)
        self.assertFalse(other_major.compatible)
        self.assertFalse(other_major.minor_compatible)
        self.assertEqual(other_major.api_version_relation, "incompatible_major")

    def test_api_version_parser_rejects_oversized_components_without_raising(self):
        for component, api_version in (
                ("major", "9" * 5000 + ".1"),
                ("minor", "1." + "9" * 5000),
                ("ordinary", "1.1.0"),
                ("ordinary", "v1.1"),
                ("ordinary", "1..1"),
                ("over_limit", "1.1234567")):
            with self.subTest(component=component, api_version=api_version[:24]):
                report = validate_package(self.make_directory_package(doc=manifest(api_version=api_version)),
                                          check_dependencies=False)
                self.assertFalse(report.valid)
                self.assertFalse(report.compatible)
                self.assertFalse(report.minor_compatible)
                self.assertEqual(report.api_version_relation, "invalid")
                self.assertIn("api_version_invalid", {issue.code for issue in report.issues})

    def test_valid_bounded_api_version_component_and_version_relations_remain_supported(self):
        boundary = validate_package(self.make_directory_package(
            doc=manifest(api_version="1.999999")), check_dependencies=False)
        self.assertTrue(boundary.valid)
        self.assertTrue(boundary.compatible)
        self.assertFalse(boundary.minor_compatible)
        self.assertEqual(boundary.api_version_relation, "newer_minor")

        for version, relation in (("1.0", "older_minor"), ("1.1", "exact")):
            with self.subTest(version=version):
                report = validate_package(self.make_directory_package(
                    doc=manifest(api_version=version)), check_dependencies=False)
                self.assertTrue(report.valid)
                self.assertTrue(report.compatible)
                self.assertTrue(report.minor_compatible)
                self.assertEqual(report.api_version_relation, relation)

        incompatible = validate_package(self.make_directory_package(
            doc=manifest(api_version="2.0")), check_dependencies=False)
        self.assertFalse(incompatible.valid)
        self.assertFalse(incompatible.compatible)
        self.assertEqual(incompatible.api_version_relation, "incompatible_major")

    def test_rejects_install_steps_unknown_fields_and_unsafe_assets(self):
        doc = manifest(install=["pip install unsafe"], unexpected=True, assets=["../outside.svg"])
        report = validate_package(self.make_directory_package(doc=doc))
        codes = {issue.code for issue in report.issues}
        self.assertTrue({"install_steps", "unknown_field", "unsafe_asset_path"} <= codes)

    def test_dependency_check_reports_missing_import_without_installing(self):
        doc = manifest(dependencies=[{"distribution": "missing-demo-package", "import": "nox_missing_demo_module"}])
        with patch("noxapp.character_package.importlib.util.find_spec", return_value=None) as find_spec:
            report = validate_package(self.make_directory_package(doc=doc))
        self.assertIn("missing_dependency", {issue.code for issue in report.issues})
        find_spec.assert_called_once_with("nox_missing_demo_module")

    def test_rejects_executable_payload_and_archive_path_traversal(self):
        archive_path = self.root / "bad.zip"
        doc = json.dumps(manifest()).encode("utf-8")
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("character.json", doc)
            archive.writestr("character.py", "def create_character(): pass")
            archive.writestr("assets/idle.svg", "<svg/>")
            archive.writestr("tools/installer.exe", b"not executable, still rejected")
            archive.writestr("../escape.txt", "outside")
        report = validate_package(archive_path)
        codes = {issue.code for issue in report.issues}
        self.assertIn("executable_rejected", codes)
        self.assertIn("unsafe_archive_path", codes)
        self.assertFalse(report.valid)

    def test_malformed_json_and_wrong_source_are_reported(self):
        package = self.make_directory_package()
        (package / "character.json").write_text("{oops", encoding="utf-8")
        self.assertIn("manifest_parse", {issue.code for issue in validate_package(package).issues})
        self.assertIn("source_type", {issue.code for issue in validate_package(self.root / "nope.txt").issues})


if __name__ == "__main__":
    unittest.main()
