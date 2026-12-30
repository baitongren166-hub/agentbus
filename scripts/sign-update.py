"""Build latest.json from locally reviewed release files. Run on a trusted signing host only."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import shutil
import re

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "darwin-aarch64": "aarch64.app.tar.gz",
    "darwin-x86_64": "x64.app.tar.gz",
    "windows-x86_64": "x64-setup.exe",
    "linux-x86_64-deb": "amd64.deb",
    "linux-x86_64-appimage": "amd64.AppImage",
}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--key",type=Path,required=True)
    args=parser.parse_args()
    cfg=json.loads((ROOT/"app/src-tauri/tauri.conf.json").read_text())
    version=cfg["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+",version):
        raise SystemExit("Expected stable version")
    key=args.key.resolve()
    output=args.directory.resolve()
    if key.is_relative_to(ROOT) or key.is_relative_to(output) or key.stat().st_mode & 0o077:
        raise SystemExit("Keep the private key outside the project, readable only by its owner")
    if Path(str(key)+".pub").read_text().strip()!=cfg["plugins"]["updater"]["pubkey"]:
        raise SystemExit("Wrong signing key")
    manifest={"version":version,"platforms":{}}
    with tempfile.TemporaryDirectory() as tmp:
        for target, suffix in TARGETS.items():
            name=f"agentbus_{version}_{suffix}"
            src=output/name
            if src.is_symlink() or not src.is_file() or src.stat().st_size<1024:
                raise SystemExit("Missing release artifact: "+name)
            copy=Path(tmp)/name
            shutil.copyfile(src,copy)
            subprocess.run([str(ROOT/"app/node_modules/.bin/tauri"),"signer","sign",
                            "-f",str(key),"--app-version",version,name],cwd=tmp,
                           check=True,stdout=subprocess.DEVNULL,stdin=subprocess.DEVNULL)
            sig=Path(str(copy)+".sig").read_text().strip()
            manifest["platforms"][target]=dict(signature=sig,url=f"https://github.com/baitongren166-hub/agentbus/releases/download/v{version}/{name}")
    with (output/"latest.json").open("x") as f:
        json.dump(manifest,f,indent=2)
        f.write("\n")


if __name__=="__main__":
    main()
