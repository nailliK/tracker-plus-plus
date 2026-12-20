"""Downloads the newest WR2, JHNY effects and LarkOS synths, and lists what changed in each.

These can't be merged into our firmware, so they go to downloads/<name>-<version>/ to look at.
Nothing is installed or run. Called by update.sh; --check only says what's new.
"""
import hashlib, json, re, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOWN, SEEN = ROOT / "downloads", ROOT / ".extras-seen.json"
CHECK = "--check" in sys.argv


def curl(url, out=None):
    cmd = ["curl", "-fsSL", "--proto", "=https", "--retry", "2", "--max-time", "180", url]
    return subprocess.run(cmd + (["-o", str(out)] if out else []), check=True, capture_output=True).stdout


def api(path):
    return json.loads(curl("https://api.github.com/repos/" + path))


def version(name):
    return [int(n) for n in re.findall(r"\d+", name)]


# Each returns (version, [(file name, address)]).
def larkos():
    names = [x["path"] for x in api("lark-tracker/lark-os/git/trees/main")["tree"]]
    z = max((n for n in names if re.fullmatch(r"LarkOS-Synths-[\d.]+\.zip", n)), key=version)
    return z[len("LarkOS-Synths-"):-4], [(z, f"https://raw.githubusercontent.com/lark-tracker/lark-os/main/{z}")]


def jhny():
    for r in api("wkupmfkr/tracker-ce/releases?per_page=30"):  # newest first
        a = {x["name"]: x["browser_download_url"] for x in r["assets"]}
        if any(re.fullmatch(r"EditorFX.*\.zip", n) for n in a):
            return r["tag_name"], [(n, u) for n, u in a.items()
                                   if re.fullmatch(r"EditorFX.*\.zip|RELEASE-NOTES\.md|SHA256SUMS\.txt", n)]
    raise ValueError("no release with an EditorFX zip")


def wr2():
    sha = api("Psygoo/TrackerPlus-CT-Web/commits/HEAD")["sha"]
    return sha[:7], [("source.zip", f"https://codeload.github.com/Psygoo/TrackerPlus-CT-Web/zip/{sha}")]


SOURCES = [
    ("LarkOS synths", "larkos", larkos, "synth files for the card"),
    ("JHNY effects", "jhny", jhny, "effect files for the card"),
    ("WR2 (Psygoo)", "wr2", wr2, "our version was rewritten for CE, so changes have to be ported by hand"),
]


def files(folder):
    """Path -> checksum, leaving out a single top folder such as LarkOS-Synths-1.3.0/."""
    top = [p for p in folder.iterdir() if p.name not in ("__MACOSX", ".DS_Store")]
    if len(top) == 1 and top[0].is_dir():
        folder = top[0]
    def name(p):  # from System/ on, so a renamed folder above it doesn't count as a change
        parts = p.relative_to(folder).parts
        return "/".join(parts[parts.index("System"):] if "System" in parts else parts)
    return {name(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file() and not p.name.startswith("._")
            and p.name != ".DS_Store" and "__MACOSX" not in p.parts}


def download(dest, items):
    DOWN.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".partial-", dir=DOWN))
    try:
        for name, url in items:
            curl(url, tmp / name)
        if (tmp / "SHA256SUMS.txt").exists():
            for line in (tmp / "SHA256SUMS.txt").read_text().splitlines():
                want, _, name = line.partition("  ")
                f = tmp / Path(name.strip()).name
                if f.is_file() and hashlib.sha256(f.read_bytes()).hexdigest() != want:
                    raise ValueError(f"{f.name} doesn't match its published checksum")
        for z in list(tmp.glob("*.zip")):
            with zipfile.ZipFile(z) as f:
                f.extractall(tmp / "files")
        if dest.exists():
            raise ValueError(f"{dest} is already there")
        tmp.rename(dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
for name, key, find, note in SOURCES:
    try:
        ver, items = find()
        old = seen.get(key)
        if old and old["version"] == ver:
            print(f"{name}: nothing new ({ver})")
            continue
        print(f"{name}: NEW VERSION {ver}" + (f" (you have {old['version']})" if old else ""))
        if CHECK:
            continue
        dest = DOWN / f"{key}-{ver}"
        download(dest, items)
        print(f"    downloaded to downloads/{dest.name} ({note})")
        new = files(dest / "files")
        if old and (ROOT / old["files"]).is_dir():
            was = files(ROOT / old["files"])
            for label, names in (("new", new.keys() - was.keys()), ("gone", was.keys() - new.keys()),
                                 ("changed", {n for n in new.keys() & was.keys() if new[n] != was[n]})):
                for n in sorted(names)[:12]:
                    print(f"    {label}: {n}")
                if len(names) > 12:
                    print(f"    {label}: ...and {len(names) - 12} more")
        seen[key] = {"version": ver, "files": str((dest / "files").relative_to(ROOT))}
        SEEN.write_text(json.dumps(seen, indent=1) + "\n")
    except Exception as e:  # one source being down shouldn't stop the update
        why = e.stderr.decode(errors="replace").strip() if isinstance(e, subprocess.CalledProcessError) else e
        print(f"{name}: COULDN'T GET IT ({why})")
