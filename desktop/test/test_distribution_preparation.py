"""Isolated preparation checks: no engine, user profile or installer is opened."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "distribution", Path(__file__).resolve().parents[1] / "scripts/prepare-distribution.py")
distribution = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(distribution)


class DistributionTests(unittest.TestCase):
    def setUp(self):
        artifacts = Path(__file__).resolve().parents[1] / "artifacts"
        artifacts.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="distribution-test-", dir=artifacts)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repo = self.root / "repo"
        self.source = self.repo / "docs/distribution"
        self.notices = self.source / "notices"
        self.notices.mkdir(parents=True)
        (self.repo / "LICENSE").write_text("Draft OptionMesh license", encoding="utf-8")
        self.inputs = {}
        for name in distribution.INPUTS:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("locked input", encoding="utf-8")
            self.inputs[name] = distribution.digest(path)
        for name in ("README.md", "NOTICE_STATUS.md"):
            (self.source / name).write_text("prepared, pending", encoding="utf-8")
        for name in distribution.GUIDES:
            path = self.repo / "docs/desktop/windows-pilot" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("guide", encoding="utf-8")
        notice = self.notices / "LICENSE.txt"
        notice.write_bytes(b"Original copyright\r\nDo not change.\r\n")
        sha = distribution.digest(notice)
        self.inventory = {
            "status": "PREPARED_REQUIRES_DISTRIBUTION_REVIEW", "inputs": self.inputs,
            "files": {"LICENSE.txt": sha},
            "components": [{"name": name, "version": version,
                            "provenance": "VERSION_TEXT_UNRESOLVED", "versionEvidence": None,
                            "notices": [{"file": "LICENSE.txt", "sha256": sha}]}
                           for name, version in distribution.VERSIONED_NOTICES.items()],
        }
        self.save_inventory()
        self.destination = self.root / "staged"

    def save_inventory(self):
        (self.notices / "inventory.json").write_text(json.dumps(self.inventory), encoding="utf-8")

    def prepare(self):
        return distribution.prepare(self.repo, self.destination)

    def save_approval_fixture(self, contact="fixture@example.invalid", public_attribution=None):
        license_file = self.repo / "LICENSE"
        credit = "Fixture Holder" if public_attribution is None else f"Public attribution — {public_attribution}"
        license_file.write_text(f"{credit}\n{contact}", encoding="utf-8")
        evidence = {"highcharts": "fixture-highcharts", "futura": "fixture-futura"}
        evidence.update({f"{name}@{version}": f"fixture-{name}"
                         for name, version in distribution.VERSIONED_NOTICES.items()})
        approval = {"holder": "Fixture Holder", "contact": contact,
                    "licenseSha256": distribution.digest(license_file),
                    "noticesSha256": distribution.digest(self.notices / "inventory.json"),
                    "componentEvidence": evidence}
        if public_attribution is not None:
            approval["publicAttribution"] = public_attribution
        (self.source / "public-distribution-approval.json").write_text(json.dumps(approval), encoding="utf-8")

    def test_roundtrip_preserves_bytes_and_exact_inventory(self):
        manifest = self.prepare()
        self.assertEqual(manifest["fileCount"], 6)
        self.assertEqual((self.destination / "LICENSE").read_bytes(), (self.repo / "LICENSE").read_bytes())
        self.assertEqual((self.destination / "notices/LICENSE.txt").read_bytes(),
                         (self.notices / "LICENSE.txt").read_bytes())
        self.assertEqual(distribution.verify_staged(self.repo, self.destination), manifest)

    def test_missing_guide_refused_before_writing(self):
        (self.repo / "docs/desktop/windows-pilot" / distribution.GUIDES[0]).unlink()
        with self.assertRaisesRegex(ValueError, "Required"):
            self.prepare()
        self.assertFalse(self.destination.exists())

    def test_bad_notice_hash_refused_before_writing(self):
        (self.notices / "LICENSE.txt").write_text("changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.prepare()
        self.assertFalse(self.destination.exists())

    def test_missing_notice_refused(self):
        (self.notices / "LICENSE.txt").unlink()
        with self.assertRaisesRegex(ValueError, "missing notice"):
            self.prepare()

    def test_dependency_change_requires_new_correlation(self):
        (self.repo / distribution.INPUTS[0]).write_text("new lock")
        with self.assertRaisesRegex(ValueError, "Dependency input changed"):
            self.prepare()

    def test_false_global_approval_refused(self):
        self.inventory["status"] = "VALIDATED"
        self.save_inventory()
        with self.assertRaisesRegex(ValueError, "cannot be presented"):
            self.prepare()

    def test_false_component_approval_refused(self):
        self.inventory["components"][0]["provenance"] = "VALIDATED"
        self.save_inventory()
        with self.assertRaisesRegex(ValueError, "version-specific review"):
            self.prepare()

    def test_commercial_preparation_blocked_honestly(self):
        with self.assertRaisesRegex(ValueError, "Distribution blocked"):
            distribution.prepare(self.repo, self.destination, require_approved=True)
        self.assertFalse(self.destination.exists())

    def test_review_receipt_cannot_substitute_for_versioned_notice(self):
        self.save_approval_fixture()
        with self.assertRaisesRegex(ValueError, "version-specific license texts"):
            distribution.prepare(self.repo, self.destination, require_approved=True)
        self.assertFalse(self.destination.exists())

    def test_approval_accepts_an_https_contact_page(self):
        for component in self.inventory["components"]:
            component["provenance"] = "VERSION_TEXT_VERIFIED"
            component["versionEvidence"] = {"reference": f"fixture-{component['name']}", "file": "LICENSE.txt"}
        self.save_inventory()
        self.save_approval_fixture("https://example.invalid/contact#professional")
        distribution.prepare(self.repo, self.destination, require_approved=True)
        for contact in ("http://example.invalid/contact", "https://account@example.invalid/contact", "https://"):
            with self.subTest(contact=contact):
                self.save_approval_fixture(contact)
                with self.assertRaisesRegex(ValueError, "approval does not match"):
                    distribution.validate(self.repo, require_approved=True)

    def test_public_attribution_matches_the_license_and_keeps_the_holder_private(self):
        for component in self.inventory["components"]:
            component["provenance"] = "VERSION_TEXT_VERIFIED"
            component["versionEvidence"] = {"reference": f"fixture-{component['name']}", "file": "LICENSE.txt"}
        self.save_inventory()
        self.save_approval_fixture(public_attribution="fixture-alias")
        receipt = self.source / "public-distribution-approval.json"
        approval = json.loads(receipt.read_text(encoding="utf-8"))
        license_file = self.repo / "LICENSE"
        licensed_text = license_file.read_text(encoding="utf-8")

        distribution.prepare(self.repo, self.destination, require_approved=True)
        self.assertIn("Public attribution — fixture-alias", (self.destination / "LICENSE").read_text(encoding="utf-8"))
        self.assertNotIn("Fixture Holder", (self.destination / "LICENSE").read_text(encoding="utf-8"))
        self.assertFalse(any(self.destination.rglob(receipt.name)))

        for license_text in (licensed_text.replace("fixture-alias", "other-alias"),
                             licensed_text + "\nfixture holder"):
            with self.subTest(license_text=license_text):
                license_file.write_text(license_text, encoding="utf-8")
                approval["licenseSha256"] = distribution.digest(license_file)
                receipt.write_text(json.dumps(approval), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "approval does not match"):
                    distribution.validate(self.repo, require_approved=True)

    def test_reviewed_notices_must_match_private_approval_and_remain_staged(self):
        for component in self.inventory["components"]:
            component["provenance"] = "VERSION_TEXT_VERIFIED"
            component["versionEvidence"] = {"reference": f"fixture-{component['name']}", "file": "LICENSE.txt"}
        self.save_inventory()
        self.save_approval_fixture()
        approval = self.source / "public-distribution-approval.json"
        approved = approval.read_text(encoding="utf-8")
        approval.write_text(approved.replace("fixture-lazy-val", "wrong-review"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "matching reviews"):
            distribution.prepare(self.repo, self.destination, require_approved=True)
        approval.write_text(approved, encoding="utf-8")
        manifest = distribution.prepare(self.repo, self.destination, require_approved=True)
        self.assertEqual(distribution.verify_staged(self.repo, self.destination, require_approved=True), manifest)
        self.assertFalse((self.destination / approval.name).exists())
        approval.unlink()
        with self.assertRaisesRegex(ValueError, "Distribution blocked"):
            distribution.verify_staged(self.repo, self.destination, require_approved=True)

    def test_public_beta_requires_approval_and_drawing_notice_without_lazy_val(self):
        drawing = next(component for component in self.inventory["components"]
                       if component["name"] == "lightweight-charts-drawing")
        drawing["provenance"] = "VERSION_TEXT_VERIFIED"
        drawing["versionEvidence"] = {"reference": "fixture-lightweight-charts-drawing", "file": "LICENSE.txt"}
        self.save_inventory()
        with self.assertRaisesRegex(ValueError, "approved license"):
            distribution.validate(self.repo, require_approved=True, public_beta=True)
        self.save_approval_fixture()
        path = self.source / "public-distribution-approval.json"
        approval = json.loads(path.read_text(encoding="utf-8"))
        del approval["componentEvidence"][f"lazy-val@{distribution.VERSIONED_NOTICES['lazy-val']}"]
        path.write_text(json.dumps(approval), encoding="utf-8")
        manifest = distribution.prepare(self.repo, self.destination, require_approved=True, public_beta=True)
        self.assertEqual(distribution.verify_staged(self.repo, self.destination, True, True), manifest)
        with self.assertRaisesRegex(ValueError, "approval does not match"):
            distribution.validate(self.repo, require_approved=True)
        approval["componentEvidence"][f"lightweight-charts-drawing@{drawing['version']}"] = "wrong-review"
        path.write_text(json.dumps(approval), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "matching reviews"):
            distribution.validate(self.repo, require_approved=True, public_beta=True)

    def test_unlisted_activation_file_refused(self):
        (self.notices / "activation.json").write_text("private")
        with self.assertRaisesRegex(ValueError, "Unlisted"):
            self.prepare()

    def test_even_listed_profile_and_escaping_paths_refused(self):
        for name in ("../secret", "C:/private", "profiles/notes.json", "activation.json", ".env"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                distribution.notice_path(self.notices, name)

    def test_existing_destination_is_never_overwritten(self):
        self.destination.mkdir()
        sentinel = self.destination / "sentinel"
        sentinel.write_text("keep")
        with self.assertRaisesRegex(ValueError, "nothing overwritten"):
            self.prepare()
        self.assertEqual(sentinel.read_text(), "keep")

    def test_modified_staged_document_refused(self):
        self.prepare()
        (self.destination / distribution.GUIDES[0]).write_text("wrong copy")
        with self.assertRaisesRegex(ValueError, "Staged checksum mismatch"):
            distribution.verify_staged(self.repo, self.destination)

    def test_unlisted_staged_profile_refused(self):
        self.prepare()
        (self.destination / "notes.json").write_text("private")
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            distribution.verify_staged(self.repo, self.destination)

    def test_modified_staged_inventory_refused(self):
        self.prepare()
        path = self.destination / "distribution-manifest.json"
        manifest = json.loads(path.read_text())
        manifest["fileCount"] = 0
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "inventory differs"):
            distribution.verify_staged(self.repo, self.destination)


if __name__ == "__main__":
    unittest.main()
