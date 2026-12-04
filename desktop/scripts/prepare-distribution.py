"""Validate preserved notices and stage client-only documents; never build an installer."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit


REPO = Path(__file__).resolve().parents[2]
GUIDES = ("CLIENT_GUIDE_EN.md",)
INPUTS = (
    "frontend-v2/package-lock.json", "desktop/package-lock.json",
    "requirements-runtime.txt", "requirements-build.txt",
)
VERSIONED_NOTICES = {"lightweight-charts-drawing": "0.2.1", "lazy-val": "1.0.5"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def notice_path(root, name):
    relative = PurePosixPath(name)
    forbidden = {"cache", "config", "profiles", "data", "credentials", "activation"}
    if (not name or "\\" in name or ":" in name or relative.is_absolute()
            or any(p in (".", "..") or p.startswith(".") or p.lower() in forbidden
                   or "activation" in p.lower() or "credential" in p.lower()
                   for p in relative.parts)):
        raise ValueError(f"Forbidden distribution path: {name}")
    result = root.joinpath(*relative.parts)
    if not result.resolve().is_relative_to(root.resolve()) or result.is_symlink():
        raise ValueError(f"Distribution path escapes source: {name}")
    return result


def reviewed_notice_references(components, notices):
    references = {}
    for package, version in VERSIONED_NOTICES.items():
        matches = [component for component in components if component["name"] == package]
        if len(matches) != 1 or matches[0]["version"] != version:
            raise ValueError(f"{package} notice requires explicit version-specific review")
        component = matches[0]
        proof = component["versionEvidence"]
        if component["provenance"] == "VERSION_TEXT_UNRESOLVED" and proof is None:
            continue
        if component["provenance"] != "VERSION_TEXT_VERIFIED" or not isinstance(proof, dict):
            raise ValueError(f"{package} notice requires explicit version-specific review")
        reference, file = proof.get("reference"), proof.get("file")
        if (not isinstance(reference, str) or not reference.strip() or not isinstance(file, str)
                or not any(notice["file"] == file for notice in component["notices"])
                or PurePosixPath(file).suffix.lower() not in {"", ".txt", ".md"}
                or not notice_path(notices, file).read_bytes().strip()):
            raise ValueError(f"{package} review must reference an inventoried license text")
        references[f"{package}@{version}"] = reference
    return references


def valid_public_contact(contact):
    if not isinstance(contact, str) or not contact or any(char.isspace() for char in contact):
        return False
    if re.fullmatch(r"[^@:/]+@[^@:/]+\.[^@:/]+", contact):
        return True
    try:
        url = urlsplit(contact)
    except ValueError:
        return False
    return url.scheme == "https" and bool(url.hostname) and url.username is None and url.password is None


def validate(repo, require_approved=False, public_beta=False):
    source = repo / "docs/distribution"
    inventory_path = source / "notices/inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    if inventory["status"] != "PREPARED_REQUIRES_DISTRIBUTION_REVIEW":
        raise ValueError("Unresolved provenance cannot be presented as validated")
    if set(inventory["inputs"]) != set(INPUTS):
        raise ValueError("Incomplete dependency input inventory")
    for name, expected in inventory["inputs"].items():
        if digest(repo / name) != expected:
            raise ValueError(f"Dependency input changed; refresh notice correlation: {name}")
    notices = source / "notices"
    files = inventory["files"]
    actual = {p.relative_to(notices).as_posix() for p in notices.rglob("*") if p.is_file()}
    if actual != set(files) | {"inventory.json"}:
        raise ValueError("Unlisted or missing notice file")
    for name, expected in files.items():
        if digest(notice_path(notices, name)) != expected:
            raise ValueError(f"Notice checksum mismatch: {name}")
    for component in inventory["components"]:
        if not component["notices"]:
            raise ValueError(f"Missing notice: {component['name']}")
        for notice in component["notices"]:
            if files.get(notice["file"]) != notice["sha256"]:
                raise ValueError(f"Unverified notice reference: {component['name']}")
    references = reviewed_notice_references(inventory["components"], notices)
    license_path = repo / "LICENSE"
    if require_approved:
        approval_path = source / "public-distribution-approval.json"
        if not approval_path.is_file() or approval_path.is_symlink():
            raise ValueError("Distribution blocked: approved license and component redistribution evidence required")
        approval = json.loads(approval_path.read_text(encoding="utf-8"))
        license_text = license_path.read_text(encoding="utf-8")
        versioned_components = {
            f"{name}@{version}" for name, version in VERSIONED_NOTICES.items()
        }
        allowed_components = {"highcharts", "futura"} | versioned_components
        # The Windows beta packager verifies that its ASAR contains no Node dependencies.
        beta_omissions = {f"lazy-val@{VERSIONED_NOTICES['lazy-val']}"} if public_beta else set()
        required_components = allowed_components - beta_omissions
        evidence = approval.get("componentEvidence", {})
        holder, contact = approval.get("holder"), approval.get("contact")
        holder_identified = isinstance(holder, str) and bool(holder.strip())
        if "publicAttribution" in approval:
            attribution = approval["publicAttribution"]
            attribution_matches = (
                holder_identified and isinstance(attribution, str) and bool(attribution.strip())
                and f"Public attribution — {attribution}" in license_text.splitlines()
                and (attribution == holder or holder.strip().casefold() not in license_text.casefold())
            )
        else:
            attribution_matches = holder_identified and holder in license_text
        if (approval.get("licenseSha256") != digest(license_path)
                or approval.get("noticesSha256") != digest(inventory_path)
                or not attribution_matches
                or not valid_public_contact(contact) or contact not in license_text
                or "Draft for approval" in license_text
                or not isinstance(evidence, dict) or not required_components <= set(evidence) <= allowed_components
                or any(not isinstance(value, str) or not value.strip() for value in evidence.values())):
            raise ValueError("Distribution approval does not match the license and current notices")
        required_reviews = required_components & versioned_components
        if any(references.get(name) != evidence[name] for name in required_reviews):
            raise ValueError("Distribution blocked: version-specific license texts and matching reviews required")
    selected = [(license_path, "LICENSE")]
    selected += [(source / name, name) for name in ("README.md", "NOTICE_STATUS.md")]
    selected += [(repo / "docs/desktop/windows-pilot" / name, name) for name in GUIDES]
    selected += [(notices / name, "notices/" + name) for name in sorted(files)]
    selected.append((inventory_path, "notices/inventory.json"))
    for path, _ in selected:
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Required distribution file missing or linked: {path.name}")
    return selected


def prepare(repo, destination, require_approved=False, public_beta=False):
    selected = validate(repo, require_approved, public_beta)
    destination = destination.resolve()
    if (repo.resolve().is_relative_to(destination)
            or destination.is_relative_to((repo / "docs").resolve())
            or destination.exists()):
        raise ValueError("Destination must be new and separate from sources; nothing overwritten")
    # Copy only the validated allowlist, never an entire profile or source directory.
    entries = []
    destination.mkdir(parents=True)
    for path, relative in selected:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        expected = digest(path)
        shutil.copyfile(path, target)
        if digest(target) != expected:
            raise ValueError(f"Staged checksum mismatch: {relative}")
        entries.append({"file": relative, "bytes": target.stat().st_size, "sha256": expected})
    manifest = {"schemaVersion": 1, "status": "PREPARED_REQUIRES_DISTRIBUTION_REVIEW",
                "fileCount": len(entries), "files": entries}
    (destination / "distribution-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def verify_staged(repo, destination, require_approved=False, public_beta=False):
    selected = validate(repo, require_approved, public_beta)
    expected = [{"file": name, "bytes": path.stat().st_size, "sha256": digest(path)}
                for path, name in selected]
    manifest = json.loads((destination / "distribution-manifest.json").read_text(encoding="utf-8"))
    if (manifest.get("schemaVersion") != 1
            or manifest.get("status") != "PREPARED_REQUIRES_DISTRIBUTION_REVIEW"
            or manifest.get("files") != expected or manifest.get("fileCount") != len(expected)):
        raise ValueError("Staged inventory differs from validated sources")
    actual = {p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()}
    if actual != {entry["file"] for entry in expected} | {"distribution-manifest.json"}:
        raise ValueError("Unexpected or missing staged file")
    for entry in expected:
        if digest(notice_path(destination, entry["file"])) != entry["sha256"]:
            raise ValueError(f"Staged checksum mismatch: {entry['file']}")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--destination", type=Path)
    operation.add_argument("--verify", type=Path)
    parser.add_argument("--require-approved", action="store_true")
    parser.add_argument("--public-beta", action="store_true")
    args = parser.parse_args()
    if args.public_beta and not args.require_approved:
        parser.error("--public-beta requires --require-approved")
    if args.verify:
        result = verify_staged(REPO, args.verify, args.require_approved, args.public_beta)
        print(json.dumps({"verifiedFiles": result["fileCount"]}))
    elif args.destination:
        result = prepare(REPO, args.destination, args.require_approved, args.public_beta)
        print(json.dumps({"status": result["status"], "fileCount": result["fileCount"]}))
    else:
        print(json.dumps({"validatedFiles": len(validate(REPO, args.require_approved, args.public_beta))}))
