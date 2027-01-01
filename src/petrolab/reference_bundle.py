"""Validate a complete literature-library bundle, preview, atomically publish."""
from __future__ import annotations

from contextlib import closing, nullcontext
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import struct
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

from .import_preview import ImportCommandError
from .reference_library import (
    DATASET_ID, DICTIONARY_VERSION, DIGEST, MAX_DATA_BYTES, MAX_LINE, ReferenceLibrary,
    _exportable, _fail, _hash_json, _manifest, _obj, _parse, _str,
)

MAX_MEMBERS = 512
MAX_DATASETS_IN_BUNDLE = 100
MAX_TOTAL_BYTES = 1024**3
MAX_CHECKSUMS_BYTES = 1024 * 1024
ROOT_DOCS = {"CHECKSUMS.sha256", "INDEX.tsv", "README_RU.md", "LICENSES_AND_SOURCES.md",
             "COVERAGE.json", "COVERAGE.tsv"}


def _safe_name(name, directory=False):
    """Return exact POSIX member path components, reject platform aliases."""
    if not isinstance(name, str) or len(name.encode("utf-8")) > 512 or name.startswith("/"):
        raise ValueError("invalid bundle path")
    name = name[:-1] if directory and name.endswith("/") else name
    parts = name.split("/")
    for part in parts:
        if (not part or part in {".", ".."} or part.endswith((".", " "))
                or re.search(r'[\\\\:*?"<>|\x00-\x1f]', part)
                or re.fullmatch(r"(?i)(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part)):
            raise ValueError("unsafe bundle path")
    if directory:
        if parts == ["datasets"]:
            return parts
        if (len(parts) in (2, 3) and parts[0] == "datasets" and DATASET_ID.fullmatch(parts[1])
                and (len(parts) == 2 or parts[2] == "raw")):
            return parts
    elif len(parts) == 1 and parts[0] in ROOT_DOCS:
        return parts
    elif len(parts) in (3, 4) and parts[0] == "datasets" and DATASET_ID.fullmatch(parts[1]):
        if len(parts) == 3 and parts[2] in {"manifest.json", "analyses.ndjson"}:
            return parts
        if len(parts) == 4 and parts[2] == "raw":
            return parts
    raise ValueError("unexpected file or directory in reference bundle")


def _member_limit(parts):
    if parts == ["CHECKSUMS.sha256"]:
        return MAX_CHECKSUMS_BYTES
    if len(parts) == 1 or parts[-1] == "manifest.json":
        return MAX_LINE
    if len(parts) == 4:
        return 256 * 1024**2
    return MAX_DATA_BYTES


def _copy_member(source, parts, declared_size, dest, hashes, used):
    name = "/".join(parts)
    maximum = _member_limit(parts)
    if declared_size < 0 or declared_size > maximum or used + declared_size > MAX_TOTAL_BYTES:
        raise ValueError("bundle size limit exceeded")
    target = dest.joinpath(*parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    digest = sha256()
    # Destinations are in a newly-created private temporary directory.
    with target.open("xb") as output:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            total += len(chunk)
            if total > declared_size or total > maximum or used + total > MAX_TOTAL_BYTES:
                raise ValueError("bundle expanded beyond declared size")
            digest.update(chunk)
            output.write(chunk)
    if total != declared_size:
        raise ValueError("bundle file size mismatch")
    hashes[name] = digest.hexdigest()
    return used + total


def _preflight_zip(handle):
    """Bound ZIP central-directory parsing before ZipFile allocates members."""
    size = os.fstat(handle.fileno()).st_size
    if not 22 <= size <= MAX_TOTAL_BYTES:
        raise ValueError("ZIP exceeds size limit")
    tail_size = min(size, 22 + 65535)
    handle.seek(size-tail_size)
    tail = handle.read(tail_size)
    index = tail.rfind(b"PK\x05\x06")
    if index < 0 or len(tail) - index < 22:
        raise ValueError("invalid ZIP directory")
    _, disk, directory_disk, local_count, count, directory_bytes, directory_offset, comment_bytes = struct.unpack_from(
        "<4s4H2LH", tail, index)
    if (len(tail)-index != 22+comment_bytes or disk or directory_disk or local_count != count
            or not 1 <= count <= MAX_MEMBERS or directory_bytes > 4*1024**2
            or directory_offset + directory_bytes != size-tail_size+index):
        raise ValueError("unsupported or oversized ZIP directory")
    # ZIP64, disk spanning and self-extracting archives are deliberately not
    # supported: the documented bundle size/member limits do not need them.
    handle.seek(0)


def _zip_stage(source, dest):
    with source.open("rb") as stream:
        _preflight_zip(stream)
        return _zip_entries(stream, dest)


def _zip_entries(stream, dest):
    hashes = {}
    seen = set()
    used = 0
    with ZipFile(stream) as archive:
        members = archive.infolist()
        if not 1 <= len(members) <= MAX_MEMBERS:
            raise ValueError("bundle member count limit")
        if sum(m.file_size for m in members) > MAX_TOTAL_BYTES:
            raise ValueError("bundle expanded size limit")
        for info in members:
            # ZipInfo.filename truncates NUL; orig_filename retains it.
            if info.filename != info.orig_filename or info.flag_bits & 1:
                raise ValueError("unsafe or encrypted ZIP member")
            is_dir = info.is_dir()
            mode = (info.external_attr >> 16) & 0xFFFF
            kind = stat.S_IFMT(mode)
            if kind not in {0, stat.S_IFDIR if is_dir else stat.S_IFREG}:
                raise ValueError("ZIP symlinks or special files forbidden")
            if info.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
                raise ValueError("unsupported ZIP compression")
            parts = _safe_name(info.filename, is_dir)
            key = "/".join(parts).casefold()
            if key in seen:
                raise ValueError("duplicate or case-colliding ZIP member")
            seen.add(key)
            if is_dir:
                if info.file_size != 0:
                    raise ValueError("ZIP directory contains data")
                continue
            with archive.open(info) as handle:
                used = _copy_member(handle, parts, info.file_size, dest, hashes, used)
    return hashes


def _directory_stage(source, dest):
    hashes = {}
    seen = set()
    used = 0

    def walk(directory, prefix=()):
        nonlocal used
        with os.scandir(directory) as entries:
            for entry in entries:
                path = Path(entry.path)
                parts = (*prefix, entry.name)
                if ReferenceLibrary._unsafe_link(path):
                    raise ValueError("symlinks and reparse points forbidden")
                info = path.lstat()
                is_dir = stat.S_ISDIR(info.st_mode)
                validated = _safe_name("/".join(parts), is_dir)
                key = "/".join(validated).casefold()
                if key in seen or len(seen) >= MAX_MEMBERS:
                    raise ValueError("duplicate member or bundle member count limit")
                seen.add(key)
                if is_dir:
                    walk(path, tuple(validated))
                    continue
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("special file forbidden")
                fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
                with os.fdopen(fd, "rb") as handle:
                    opened = os.fstat(handle.fileno())
                    if not stat.S_ISREG(opened.st_mode) or opened.st_ino != info.st_ino or ReferenceLibrary._unsafe_link(path):
                        raise ValueError("bundle file changed during validation")
                    used = _copy_member(handle, validated, info.st_size, dest, hashes, used)
    walk(source)
    return hashes


def _validate_staged(dest, hashes):
    if "CHECKSUMS.sha256" not in hashes:
        raise ValueError("CHECKSUMS.sha256 is required")
    expected = {}
    for line in (dest / "CHECKSUMS.sha256").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            raise ValueError("invalid bundle checksum line")
        digest, name = match.groups()
        _safe_name(name)
        if name == "CHECKSUMS.sha256" or name in expected:
            raise ValueError("duplicate or self-referential checksum")
        expected[name] = digest
    if expected != {name: digest for name, digest in hashes.items() if name != "CHECKSUMS.sha256"}:
        raise ValueError("bundle file checksum mismatch or incomplete checksum list")
    ids = sorted({name.split("/")[1] for name in hashes if name.startswith("datasets/")})
    if not 1 <= len(ids) <= MAX_DATASETS_IN_BUNDLE:
        raise ValueError("bundle dataset count limit")
    for dataset_id in ids:
        base = f"datasets/{dataset_id}/"
        paths = {name[len(base):] for name in hashes if name.startswith(base)}
        if not {"manifest.json", "analyses.ndjson"} <= paths:
            raise ValueError("missing dataset manifest or analyses")
        manifest = _manifest(_parse((dest / base / "manifest.json").read_bytes()))
        if manifest["dataset_id"] != dataset_id:
            raise ValueError("manifest dataset ID differs from bundle directory")
        required = {"manifest.json", "analyses.ndjson"}
        if manifest.get("raw_filename"):
            required.add("raw/" + manifest["raw_filename"])
        if paths != required:
            raise ValueError("unexpected or missing dataset source file")
        if hashes[base + "analyses.ndjson"] != manifest["data_sha256"]:
            raise ValueError("manifest and bundle analysis checksum mismatch")
        if manifest.get("raw_filename") and hashes[base + "raw/" + manifest["raw_filename"]] != manifest["raw_sha256"]:
            raise ValueError("manifest and bundle raw-source checksum mismatch")
    return ids, _hash_json(sorted(hashes.items()))


def _prepare(path, staging, packed, library):
    try:
        if ReferenceLibrary._unsafe_link(path):
            raise ValueError("bundle path must not be a symbolic link")
        staging.mkdir()
        if path.is_dir():
            hashes = _directory_stage(path, staging)
        elif path.is_file() and path.suffix.casefold() == ".zip":
            hashes = _zip_stage(path, staging)
        else:
            raise ValueError("expected ZIP file or extracted bundle directory")
        ids, digest = _validate_staged(staging, hashes)
        candidates = []
        # Use the same installer (including raw/measurement integrity validation)
        # on an isolated temporary library; not a single live version is written.
        for dataset_id in ids:
            pack_path = staging / "datasets" / dataset_id
            manifest = _manifest(_parse((pack_path / "manifest.json").read_bytes()))
            selector = {k: manifest[k] for k in ("dataset_id", "version")}
            try:
                existing = library._installed_info(selector)
            except ImportCommandError:
                existing = None  # Candidate is fully built so preview can describe its conflict.
            if (existing is not None and existing["dictionary_version"] == DICTIONARY_VERSION
                    and library._same_manifest(existing, manifest)):
                # _validate_staged already checked exact source/data SHA for
                # every member; existing content is verified, same dictionary.
                candidates.append(existing)
                continue
            installed = packed.install(str(pack_path))
            candidate = installed["dataset"]
            # The source and manifest may be identical after a dictionary
            # upgrade, yet the temporary index fingerprint carries the new
            # dictionary tag. Compare complete verified rendered contents under
            # the already-installed tag. Never mutate the installed database.
            if (existing is not None and existing["dictionary_version"] != DICTIONARY_VERSION
                    and library._same_manifest(existing, manifest)):
                candidate_path=packed._filename(selector)
                with closing(packed._read(candidate_path)) as staged_db:
                    if library._same_rendered_content(existing, manifest, candidate["analysis_count"],
                                                      candidate["content_sha256"], staged_db):
                        candidate=existing
            candidates.append(candidate)
        return candidates, digest
    except ImportCommandError as error:
        _fail("REFERENCE_BUNDLE_INVALID", "Проверка архива справочных данных не пройдена.",
              reason=error.code, details=error.details)
    except (ValueError, OSError, UnicodeError, BadZipFile, RuntimeError) as error:
        _fail("REFERENCE_BUNDLE_INVALID", "Проверка архива справочных данных не пройдена.", reason=str(error))


def _preview(library, candidates, bundle_digest):
    existing = library.list()
    all_infos = [*existing["datasets"], *candidates]
    datasets = []
    for candidate in candidates:
        selector = {k: candidate[k] for k in ("dataset_id", "version")}
        duplicate = any(
            x["dataset_id"] != candidate["dataset_id"] and x["data_sha256"] == candidate["data_sha256"]
            for x in all_infos
        )
        status, reason = "new", None
        try:
            live = library._filename(selector)
            if live.exists() or ReferenceLibrary._unsafe_link(live):
                with closing(library._read(live)) as db:
                    info = library._info(db, live)
                if info == candidate:
                    status = "already_installed"
                else:
                    status, reason = "conflict", "version_content_conflict"
            if duplicate:
                status, reason = "conflict", "identical_content_other_dataset"
        except (ImportCommandError, OSError):
            status, reason = "conflict", "installed_version_unavailable_or_duplicate"
        datasets.append({**candidate, "status": status, "reason": reason, "exportable": _exportable(candidate)})
    counts = {status: sum(x["status"] == status for x in datasets)
              for status in ("new", "already_installed", "conflict")}
    result = {"bundle_sha256": bundle_digest, "datasets": datasets, "analysis_count": sum(x["analysis_count"] for x in datasets),
              "new_count": counts["new"], "already_installed_count": counts["already_installed"], "conflict_count": counts["conflict"],
              "new_analysis_count": sum(x["analysis_count"] for x in datasets if x["status"] == "new"),
              "can_install": counts["conflict"] == 0,
              "warnings": ["unavailable_installed_datasets"] if existing["unavailable"] else []}
    result["preview_sha256"] = _hash_json(result)
    return result


def install_bundle(library, params):
    _obj(dict(params), {"path"}, {"preview_sha256"})
    path = Path(_str(params["path"]))
    requested = params.get("preview_sha256")
    if requested is not None and not DIGEST.fullmatch(_str(requested, limit=64)):
        raise ValueError("preview_sha256")
    # Dry-run only uses a private system-temp directory, without even creating
    # the user's reference-library root. An approved install stages on the
    # destination filesystem to guarantee one atomic directory rename.
    try:
        if requested is not None:
            library.root.mkdir(parents=True, exist_ok=True)
        context = tempfile.TemporaryDirectory(prefix=".reference-bundle-", dir=library.root if requested else None,
                                              ignore_cleanup_errors=True)
    except OSError:
        _fail("REFERENCE_BUNDLE_INSTALL_FAILED", "Не удалось подготовить временный каталог. Ничего не установлено.")
    with context as temp:
        temp = Path(temp)
        staging = temp / "input"
        packed = ReferenceLibrary(temp / "verified")
        candidates, digest = _prepare(path, staging, packed, library)
        with (library._locked() if requested else nullcontext()):
            preview = _preview(library, candidates, digest)
            if requested is None:
                return {**preview, "installed": False, "installed_count": 0}
            if preview["preview_sha256"] != requested:
                _fail("REFERENCE_BUNDLE_PREVIEW_CHANGED", "Архив или состояние справочников изменилось. Повторите предварительную проверку.",
                      preview=preview)
            if not preview["can_install"]:
                _fail("REFERENCE_BUNDLE_CONFLICT", "Есть несовместимые версии справочников. Ничего не установлено.",
                      preview=preview)
            new = [x for x in preview["datasets"] if x["status"] == "new"]
            response = {**preview, "installed": True, "installed_count": len(new)}
            if not new:
                return response
            try:
                publish = temp / "publish"
                publish.mkdir()
                for item in new:
                    selector = {k: item[k] for k in ("dataset_id", "version")}
                    source = packed._filename(selector)
                    os.link(source, publish / source.name)
                bundle_name = "bundle-" + _hash_json(sorted((x["dataset_id"], x["version"], x["content_sha256"]) for x in new))
                destination = library.root / bundle_name
                if destination.exists() or ReferenceLibrary._unsafe_link(destination):
                    _fail("REFERENCE_BUNDLE_CONFLICT", "Не удалось безопасно опубликовать новый архив. Ничего не установлено.")
                # This is the only publication point. Readers enumerate bundle-*,
                # never .reference-bundle-*; all new versions appear together.
                os.rename(publish, destination)
            except OSError:
                _fail("REFERENCE_BUNDLE_INSTALL_FAILED", "Не удалось установить архив. Ни один новый набор не добавлен.")
            return response
