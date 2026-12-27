#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Release bundle for the update from Fluidd: keys, building and signing (PC side).

    python tools/release.py keygen --out DIR        a new key pair (the secret stays with the owner, outside the repo)
    python tools/release.py make --secret FILE --out DIR [--version X.Y.Z]
                                                   build every module, write the three files of a release:
                                                   q2-update2-X.Y.Z.zip, q2-update2-X.Y.Z.manifest.json, ....manifest.json.sig
    python tools/release.py verify --public FILE MANIFEST SIG
                                                   check a release the way the printer does

The manifest (what the signature covers) holds the version, the SHA-256 and size of the zip and of every file in it,
the earlier results of every file (LOCK-history, so the printer can tell "ours, older" from "something else") and the
module definitions. Text edits are applied on the printer to the printer's own files, so each edit also lists the edits
of every earlier release (read from the git tags): the printer first takes the old ones out. For QIDI's code files the
manifest names the SHA-256 of QIDI's original, which is what must be left after taking them out. It also names the
release that first changed each file, so the printer can tell a new change from a missing one.
A release the printers cannot install from Fluidd (a removed module, changed actions, a new base of the screen
program) is listed with its reason in modules/NEEDS-PC.json, {"X.Y.Z": "why"}, and stays listed: every later manifest
carries the list, so a printer that skipped that release is still sent to the PC. "make" compares the modules with the
release before and stops when such a change is not listed.
Run "make" in a git checkout of the project with its release tags. Nothing here is sent anywhere. Python 3.9+.
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ed25519  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
FORMAT = 1
_TAG = re.compile(r"^v(\d{1,4})\.(\d{1,4})\.(\d{1,4})$")
FIRST_FOR_PRINTERS = (1, 5, 0)  # the first release the printers' updater can read (asset_names): nothing older is compared


class ReleaseError(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def keygen(out_dir):
    out = Path(out_dir)
    secret_file, public_file = out / "q2-release.secret", out / "q2-release.public"
    if secret_file.exists() or public_file.exists():
        raise ReleaseError("%s already holds a key; refusing to overwrite it" % out)
    out.mkdir(parents=True, exist_ok=True)
    secret = os.urandom(32)
    fd = os.open(str(secret_file), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(secret.hex() + "\n")
    public_file.write_text(ed25519.public_key(secret).hex() + "\n", encoding="utf-8")
    return secret_file, public_file


def read_key(path):
    try:
        key = bytes.fromhex(Path(path).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        raise ReleaseError("cannot read a key from %s" % path)
    if len(key) != 32:
        raise ReleaseError("%s is not a 32-byte key in hex" % path)
    return key


def manifest_bytes(manifest):
    """One exact byte form, so the signature and the printer see the same thing."""
    return (json.dumps(manifest, indent=1, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")


def _git(repo, args, data=None):
    try:
        return subprocess.run(["git", "-C", str(repo)] + args, input=data, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        said = getattr(exc, "stderr", b"") or b""
        raise ReleaseError("git is needed to read the earlier releases: %s"
                           % (said.decode("utf-8", "replace").strip() or exc))


def _released_modules(repo):
    """(version, module.json) of every release tag vX.Y.Z, newest release first."""
    tags = [t for t in _git(repo, ["tag", "--list", "v*"]).decode().split() if _TAG.match(t)]
    tags.sort(key=lambda t: tuple(int(x) for x in _TAG.match(t).groups()), reverse=True)
    wanted = []
    for tag in tags:
        for name in _git(repo, ["ls-tree", "-r", "--name-only", tag, "--", "modules"]).decode("utf-8").splitlines():
            if name.endswith("/module.json") and name.count("/") == 2:
                wanted.append((tag[1:], "%s:%s" % (tag, name)))
    if not wanted:
        return []
    out = _git(repo, ["cat-file", "--batch"], "".join(w + "\n" for _, w in wanted).encode("utf-8"))
    found, at = [], 0
    for version, name in wanted:  # "<object> blob <size>", a line end, the content and a line end, in the order asked
        end = out.index(b"\n", at)
        header = out[at:end].split()
        if len(header) != 3:
            raise ReleaseError("git cannot read %s" % name)
        size = int(header[2])
        found.append((version, json.loads(out[end + 1:end + 1 + size].decode("utf-8"))))
        at = end + 1 + size + 1
    return found


def released_edits(repo):
    """{(module id, path): [edits, ...]} of every release, newest release first."""
    found = {}
    for _, module in _released_modules(repo):
        for path, spec in module.get("files", {}).items():
            if spec.get("edits"):
                found.setdefault((module.get("id"), path), []).extend([spec["edits"]] + spec.get("previous", []))
    return found


def first_releases(repo):
    """{(module id, path): version of the first release in which the module had that file}."""
    found = {}
    for version, module in _released_modules(repo):  # newest first, so the oldest one wins
        for path in module.get("files", {}):
            found[(module.get("id"), path)] = version
    return found


def since(modules, found, version):
    """{path: {module id: version}} for every file a module changes by text edits: the release that first had it (this
    one when no release had it yet). The printer applies a change that is newer than what it has installed."""
    out = {}
    for module in modules:
        for path, spec in module.get("files", {}).items():
            if spec.get("edits"):
                out.setdefault(path, {})[module["id"]] = found.get((module["id"], path), version)
    return out


def with_released_edits(modules, repo=REPO, found=None):
    """Copies of the modules whose "previous" also lists the edits of every release."""
    found = released_edits(repo) if found is None else found
    out = []
    for module in modules:
        module = dict(module)
        if "files" in module:
            module["files"] = {path: dict(spec) for path, spec in module["files"].items()}
        for path, spec in module.get("files", {}).items():
            if not spec.get("edits"):
                continue
            known = [spec["edits"]] + list(spec.get("previous", []))
            added = []
            for edits in found.get((module["id"], path), []):
                if edits not in known:
                    known.append(edits)
                    added.append(edits)
            if added:
                spec["previous"] = list(spec.get("previous", [])) + added
        out.append(module)
    return out


def originals(modules, stock_index):
    """{path: SHA-256 of QIDI's file} for QIDI's code files this project changes by text edits: after taking the edits
    out, the printer's copy must be exactly that file again, or the update leaves it alone. Configuration files (base
    "printer") hold the owner's own settings and have no such original."""
    own = {p for m in modules for p, s in m.get("files", {}).items() if "source" in s}
    configs = {p for m in modules for p, s in m.get("files", {}).items() if s.get("base") == "printer"}
    found = {}
    for module in modules:
        for path, spec in module.get("files", {}).items():
            if not spec.get("edits") or "source" in spec or path in configs:
                continue
            if path in own:
                raise ReleaseError("%s is ours as a whole and also edited: the update cannot handle that" % path)
            found[path] = stock_index[path]["sha256"]
    return found


def dropped_edits(modules, found, code_files):
    """[{"id", "path", "versions"}] for QIDI code files: edits an earlier release made that the module no longer makes.
    The printer has to take them out too, otherwise the file does not go back to QIDI's original."""
    now = {(m["id"], path) for m in modules for path, s in m.get("files", {}).items() if s.get("edits")}
    out = []
    for (mid, path), versions in sorted(found.items()):
        if path in code_files and (mid, path) not in now:
            unique = []
            for edits in versions:
                if edits not in unique:
                    unique.append(edits)
            out.append({"id": mid, "path": path, "versions": unique})
    return out


def standard_since(modules, version, repo=REPO):
    """{module id: the first release that had it as part of every install} (`version` when no release had it so). The
    printer cannot add a module: a release newer than the installed one that brings such a module installs nothing."""
    found, releases = {}, _released_modules(repo)
    if not releases:
        raise ReleaseError("no release tag vX.Y.Z is here (a shallow clone?): get the tags first, git fetch --tags")
    for released, module in releases:  # newest first, so the oldest one wins
        if module.get("default", True):
            found[module.get("id")] = released
    return {m["id"]: found.get(m["id"], version) for m in modules if m.get("default", True)}


def _number(text):
    found = _TAG.match("v%s" % text)
    return tuple(int(x) for x in found.groups()) if found else None


def listed_for_pc(repo):
    """{release: why} of modules/NEEDS-PC.json."""
    path = Path(repo) / "modules" / "NEEDS-PC.json"
    try:
        listed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ReleaseError("cannot read modules/NEEDS-PC.json")
    if not isinstance(listed, dict) or not all(_number(v) and isinstance(why, str) and why.strip()
                                               for v, why in listed.items()):
        raise ReleaseError('modules/NEEDS-PC.json must look like {"1.5.1": "why"}')
    return listed


def updater_removes_retired(repo, version):
    """Whether the updater that a release put on the printers takes off the modules the release lists as retired."""
    name = "modules/self-update/files/q2_update.py"
    if not _git(repo, ["ls-tree", "v" + version, "--", name]):
        return False
    return b'manifest.get("retired"' in _git(repo, ["cat-file", "blob", "v%s:%s" % (version, name)])


def computer_changes(modules, previous, can_add=True, retired=(), can_remove=True):
    """What differs from the modules of the release before and no printer can do, or even notice, by itself.
    can_add: the updater in the release before adds new modules (the one in 1.5.3 and older refuses them).
    retired: the ids of modules that left the project and are listed in install.RETIRED; can_remove: the updater in the
    release before takes those off (the printer then does it from Fluidd, otherwise only the PC installer does)."""
    import firmware
    import install
    now, found = {m["id"]: m for m in modules}, []
    for mid, new in sorted(now.items()):  # new to every install: the printer adds only some kinds
        if new.get("default", True) and (mid not in previous or not previous[mid].get("default", True)):
            if not install.printer_can_add(new, firmware.load_index()["files"]):
                found.append("%s: a new module the printer cannot add" % mid)
            elif not can_add:
                found.append("%s: a new module, and the updater in the release before cannot add any: make a release "
                             "without new modules first" % mid)
    edited = {p for m in modules for p, s in m.get("files", {}).items() if s.get("edits")}
    for mid, old in sorted(previous.items()):
        new = now.get(mid)
        if new is None:
            if mid in retired and can_remove:
                continue  # listed in install.RETIRED: the update from Fluidd takes its files off
            found.append("%s: the module was removed%s" % (mid, "" if mid not in retired else
                         ", and the updater in the release before cannot take retired modules off: make a release "
                         "without removed modules first"))
            continue
        for key in ("actions", "generate"):
            if old.get(key) != new.get(key):
                found.append('%s: "%s" changed' % (mid, key))
        had, has = old.get("files", {}), new.get("files", {})
        for path in sorted(set(had) | set(has)):
            before, after = had.get(path, {}), has.get(path, {})
            if "generator" in before or "generator" in after:
                if before != after:  # a new one too: the printer passes over a whole module that has one
                    found.append("%s: the generated file %s changed" % (mid, path))
            elif before.get("byte_edits") != after.get("byte_edits"):
                found.append("%s: the byte edits of %s changed" % (mid, path))  # the printer never writes bytes
            elif path in had and path not in has:
                # an edit of one of QIDI's code files is taken out by the printer, as long as some module still edits it
                if not before.get("edits") or before.get("base") == "printer" or path not in edited:
                    found.append("%s: %s is no longer its file" % (mid, path))
        if had and not any("source" in s for s in had.values()) and any("source" in s for s in has.values()):
            # the printer takes a module none of whose own files is there for absent: an installed one would be skipped
            found.append("%s: its first file of its own" % mid)
    return found


def updater_adds_modules(repo, version):
    """Whether the updater that a release put on the printers can add a new module."""
    name = "modules/self-update/files/q2_update.py"
    if not _git(repo, ["ls-tree", "v" + version, "--", name]):
        return False
    return b"printer_can_add(" in _git(repo, ["cat-file", "blob", "v%s:%s" % (version, name)])


def kept_out(modules):
    """Downloaded files a release must not carry: their author allows own use only ("no_redistribution" in module.json,
    today Automm3AdaptivePA). The manifest still names them with their sums; a printer keeps the copy the PC installer
    fetched from the author."""
    found = set()
    for module in modules:
        if module.get("no_redistribution"):
            listed = json.loads((module["_dir"] / module["sources"]).read_text(encoding="utf-8"))
            found.update(spec["target"] for spec in listed)
    return found


def fetched_changes(modules, before, repo):
    """The update cannot bring a kept-out file: a changed pin of one needs the installer on the PC."""
    found = []
    for module in modules:
        if not module.get("no_redistribution"):
            continue
        name = "modules/%s/%s" % (module["id"], module["sources"])
        if not _git(repo, ["ls-tree", "v" + before, "--", name]):
            continue  # a new module: computer_changes says so itself
        old = json.loads(_git(repo, ["cat-file", "blob", "v%s:%s" % (before, name)]).decode("utf-8"))
        new = json.loads((module["_dir"] / module["sources"]).read_text(encoding="utf-8"))
        if {(s["target"], s["sha256"]) for s in old} != {(s["target"], s["sha256"]) for s in new}:
            found.append("%s: its downloaded files changed, and a release may not carry them" % module["id"])
    return found


def needs_pc(modules, version, repo=REPO):
    """{release: why} up to `version`, for the manifest. ReleaseError when this release has changes only the PC
    installer can make and is not listed."""
    wanted = _number(version)
    listed = {v: why for v, why in listed_for_pc(repo).items() if _number(v) <= wanted}
    releases = _released_modules(repo)  # newest first
    before = next((v for v, _ in releases if _number(v) < wanted), None)
    if wanted > FIRST_FOR_PRINTERS and (before is None or _number(before) < FIRST_FOR_PRINTERS):
        raise ReleaseError("the tag of the release before %s is not here, so nothing can be compared: git fetch --tags"
                           % version)
    if before and _number(before) >= FIRST_FOR_PRINTERS and version not in listed:
        import install
        found = computer_changes(modules, {m["id"]: m for v, m in releases if v == before},
                                 can_add=updater_adds_modules(repo, before),
                                 retired={m["id"] for m in install.RETIRED},
                                 can_remove=updater_removes_retired(repo, before))
        found += fetched_changes(modules, before, repo)
        if found:
            raise ReleaseError("release %s needs the computer, compared with %s:\n  %s\nWrite \"%s\": \"why\" into "
                               "modules/NEEDS-PC.json, commit it and make the release again."
                               % (version, before, "\n  ".join(found), version))
    return listed


def make_manifest(version, firmware_version, files, owners, modules, history, stock_index, zip_name, zip_data,
                  originals=None, dropped=None, since=None, added=None, needs_pc=None, retired=None):
    return {
        "format": FORMAT,
        "version": version,
        "added": added or {},
        "needs_pc": dict(needs_pc or {}),
        "firmware": firmware_version,
        "zip": {"name": zip_name, "sha256": sha256(zip_data), "size": len(zip_data)},
        "files": {p: {"sha256": sha256(d), "size": len(d), "modules": sorted(owners[p])}
                  for p, d in sorted(files.items())},
        "modules": [{k: v for k, v in m.items() if not k.startswith("_")} for m in modules],
        "history": history,
        "stock_index": {p: {"sha256": stock_index[p]["sha256"]} for p in sorted(files) if p in stock_index},
        "originals": dict(originals or {}),
        "dropped": list(dropped or []),
        "retired": [dict(m) for m in (retired or ())],
        "since": dict(since or {}),
    }


def make_zip(files):
    """Deterministic zip: sorted names, fixed time stamp."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path in sorted(files):
            info = zipfile.ZipInfo("files/" + path.lstrip("/"), date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, files[path])
    return buf.getvalue()


def check_version_files(modules, version):
    """Every module that installs a VERSION file must hold this release's number: the printer reads it to know what it
    has, so a forgotten one would offer the same update again and again."""
    for module in modules:
        for spec in module.get("files", {}).values():
            if str(spec.get("source", "")).endswith("/VERSION"):
                have = (module["_dir"] / spec["source"]).read_text(encoding="utf-8").strip()
                if have != version:
                    raise ReleaseError("%s/%s says %s, the release is %s" % (module["id"], spec["source"], have, version))


def check_release_key(modules, secret):
    """The key the printers will check releases with must belong to the secret that signs this one."""
    public = ed25519.public_key(secret)
    for module in modules:
        for spec in module.get("files", {}).values():
            source = str(spec.get("source", ""))
            if source.endswith("release.public") and read_key(module["_dir"] / source) != public:
                raise ReleaseError("%s/%s is not the public key of the secret key: printers would refuse this release"
                                   % (module["id"], source))


def check_lock(files, lock):
    """Every file of this release must be recorded in modules/LOCK.json: the next release then lists it as an earlier
    result of ours. A file that was never recorded looks like somebody else's to the printers, which then refuse to
    update it."""
    recorded = json.loads(lock.read_text(encoding="utf-8")) if lock.is_file() else {}
    missing = sorted(path for path, data in files.items() if recorded.get(path) != sha256(data))
    if missing:
        raise ReleaseError("modules/LOCK.json does not record %d file(s) of this release (%s%s): run "
                           "tools/build.py --update-lock and commit it first"
                           % (len(missing), missing[0], ", ..." if len(missing) > 1 else ""))


def make(secret, out_dir, version=None):
    import build
    import firmware
    mods = build.load_modules()
    version = version or (REPO / "VERSION").read_text(encoding="utf-8").strip()
    check_version_files(mods, version)
    check_release_key(mods, secret)
    for_pc = needs_pc(mods, version)
    files, owners = build.build(mods)
    check_lock(files, build.LOCK)
    stock = firmware.load_index()["files"]
    # Only files that are ours as a whole travel in the zip. A file that modules EDIT (QIDI's own files, the owner's
    # configuration) is never shipped: the printer applies the module edits (text edits, byte edits) to its own copy,
    # so the owner's calibration and the other modules' edits in the same file stay.
    edited = {p for m in mods for p, spec in m.get("files", {}).items() if spec.get("edits") or spec.get("byte_edits")}
    shipped = {p: d for p, d in files.items() if p not in edited}
    history_path = build.MODULES / "LOCK-history.json"
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.is_file() else {}
    names = asset_names(version)
    zip_name = names["zip"]
    theirs = kept_out(mods)  # named in the manifest, never in the zip
    zip_data = make_zip({p: d for p, d in shipped.items() if p not in theirs})
    earlier = released_edits(REPO)
    code = originals(mods, stock)
    import install
    retired = [dict(m, files=list(m["files"])) for m in install.RETIRED]
    known = set(shipped) | {path for m in retired for path in m["files"]}  # a retired module's files stay known as ours
    manifest = make_manifest(version, firmware.VERSION, shipped, owners, with_released_edits(mods, found=earlier),
                             {p: h for p, h in history.items() if p in known}, stock, zip_name, zip_data,
                             originals=code, dropped=dropped_edits(mods, earlier, code),
                             since=since(mods, first_releases(REPO), version),
                             added=standard_since(mods, version), needs_pc=for_pc, retired=retired)
    body = manifest_bytes(manifest)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / zip_name).write_bytes(zip_data)
    (out / names["manifest"]).write_bytes(body)
    (out / names["sig"]).write_bytes(ed25519.sign(secret, body))
    return manifest


def asset_names(version):
    """The three files of a release, as the printers from 1.5.0 on look for them (q2_update.py says why "update2")."""
    return {"zip": "q2-update2-%s.zip" % version, "manifest": "q2-update2-%s.manifest.json" % version,
            "sig": "q2-update2-%s.manifest.json.sig" % version}


def verify_manifest(body, signature, public):
    """The parsed manifest, or ReleaseError. The signature is checked BEFORE the text is parsed."""
    if not ed25519.verify(public, body, signature):
        raise ReleaseError("the signature does not match: this release is not from the owner of the key")
    try:
        manifest = json.loads(body.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        raise ReleaseError("the manifest is not valid text")
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise ReleaseError("unknown manifest format")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out", required=True)
    m = sub.add_parser("make")
    m.add_argument("--secret", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--version")
    v = sub.add_parser("verify")
    v.add_argument("--public", required=True)
    v.add_argument("manifest")
    v.add_argument("sig")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "keygen":
            s, p = keygen(args.out)
            print("Secret key: %s  (keep it outside the repository and make a copy somewhere safe)\nPublic key: %s" % (s, p))
        elif args.cmd == "make":
            man = make(read_key(args.secret), args.out, args.version)
            print("Release %s: %d files, zip %d bytes" % (man["version"], len(man["files"]), man["zip"]["size"]))
        else:
            man = verify_manifest(Path(args.manifest).read_bytes(), Path(args.sig).read_bytes(), read_key(args.public))
            print("OK: signature valid, version %s, %d files" % (man["version"], len(man["files"])))
    except ReleaseError as exc:
        print("FAILED:", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
