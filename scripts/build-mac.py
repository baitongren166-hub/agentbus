"""构建 macOS 精简包。--standalone 在构建副本中切换独立身份，不连接开发机的日常服务。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "AgentBus Capsule"
PORT = "18937"


def replace(path, pairs):
    source = path.read_text(encoding="utf-8")
    for old, new in pairs:
        if old not in source:
            raise ValueError(f"独立版配置与源码不符 {path} {old}")
        source = source.replace(old, new)
    path.write_text(source, encoding="utf-8")


def standalone(tree):
    if tree.resolve() == ROOT:
        raise ValueError("独立身份只写入临时构建目录")
    tauri = tree / "app/src-tauri"
    conf = tauri / "tauri.conf.json"
    cfg = json.loads(conf.read_text())
    cfg.update(productName=NAME, identifier="app.agentbus.desktop.capsule1228")
    conf.write_text(json.dumps(cfg, indent=2))
    replace(tauri / "capabilities/default.json", [(":8790/", f":{PORT}/")])
    main = tauri / "src/main.rs"
    rust = main.read_text()
    # 此变体始终使用包内服务，不尝试 ~/agentbus 或继承来的 AGENTBUS_CORE。
    start = rust.index("fn service_script(")
    end = rust.index("/// 用哪个 Python", start)
    rust = rust[:start] + "fn service_script(_: &AppHandle) -> Option<PathBuf> { None }\n\n" + rust[end:]
    main.write_text(rust)
    replace(main, [("8790", PORT), ("agentbus-app.log", "agentbus-capsule1228-app.log"),
                   ("agentbus-service.log", "agentbus-capsule1228-service.log"), ('.title("agentbus', '.title("' + NAME),
                   ('.tooltip("agentbus")', '.tooltip("' + NAME + '")'), ("退出 agentbus", "退出 " + NAME),
                   ('c.env("AGENTBUS_UI",', '''c.env_remove("AGENTBUS_HOME");
            c.env_remove("AGENTBUS_CORE");
            c.env("AGENTBUS_PORT", "18937");
            c.env("AGENTBUS_UI",''')])
    for path in [*(tree / "core").glob("*.py"), tree / "ui/app.js", tree / "ui/hud.js"]:
        s = path.read_text()
        # 仅调整 AgentBus 本身的地址、默认目录与界面提示。
        new = (s.replace("8790", PORT).replace("~/.agentbus", "~/.agentbus-capsule1228")
               .replace('"/.agentbus/', '"/.agentbus-capsule1228/').replace('".agentbus"', '".agentbus-capsule1228"'))
        if new != s:
            path.write_text(new)
    replace(tree / "core/pf.py", [('KC_SERVICE = "agentbus-wallet"', 'KC_SERVICE = "agentbus-capsule1228-wallet"'),
            ("app.agentbus.login", "app.agentbus.capsule1228.login"), ('["open", "-a", "agentbus"]', '["open", "-a", "' + NAME + '"]'),
            ("<string>agentbus</string>", "<string>" + NAME + "</string>")])
    shutil.copy(tree/"scripts/desk_preview.py",tree/"core/desk_preview.py")
    shutil.copy(tree/"scripts/desk-scene.json",tree/"core/desk-scene.json")
    (tree/"core/entry.py").write_text('''import sys
import desk_preview
if __name__ == "__main__":
    if len(sys.argv)>1 and sys.argv[1] != "serve":
        sys.exit("本程序为离线演示，仅支持本地预览。")
    desk_preview.serve(18937)
''')
    replace(tree/"scripts/build-core.py", [('    for m in MODS:', '''    cmd += ["--add-data", f"{ROOT / 'core' / 'desk-scene.json'}{SEP}."]
    for m in MODS:''')])
    replace(tree/"ui/hud.js", [('class="tt">agentbus<span>', 'class="tt">离线演示<span>')])
    replace(tree/"ui/desk.js", [('btn("take","接管")','btn("step","推进示例")+btn("network","模拟异常")')])
    replace(tree/"ui/app.js",[('<h1>基地</h1>','<h1>基地 <small style="font-size:12px;color:var(--accent);font-weight:500">离线演示</small></h1>')])
    replace(main,[('            // 主窗口不预先建','            show_main(&handle, Some("base"));\n            // 主窗口不预先建')])


def restore_core(dist, app):
    # Tauri 的资源复制会解引用 Python.framework 和 PIL 的相对链接。
    # 以 PyInstaller 原始目录为准，逐一检查闭合性后在签名前恢复链接。
    target = app / "Contents/Resources/core-bin"
    if not (target / "agentbus-core").is_file() or not (dist / "agentbus-core").is_file():
        raise FileNotFoundError("缺少打包服务")
    for path in dist.rglob("*"):
        if path.is_symlink():
            if Path(os.readlink(path)).is_absolute() or not path.resolve(strict=True).is_relative_to(dist.resolve()):
                raise ValueError(f"外部链接 {path}")
    copy = target.with_name("core-checked")
    shutil.copytree(dist, copy, symlinks=True)
    for path in copy.rglob("*"):
        if path.is_symlink():
            path.resolve(strict=True).relative_to(copy.resolve())
    shutil.rmtree(target)
    copy.rename(target)


def build(isolated):
    product = NAME if isolated else "agentbus"
    out = ROOT / "release" / (product + ".app")
    if out.exists():
        raise FileExistsError(f"请先移走旧构建 {out}")
    out.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="agentbus-build-") as tmp:
        tree = Path(tmp)
        for name in ["app","scripts","ui","core"]:
            shutil.copytree(ROOT / name, tree / name, symlinks=True,
                            ignore=shutil.ignore_patterns("target","__pycache__","._*",".DS_Store"))
        if isolated:
            standalone(tree)
        subprocess.run([sys.executable, "scripts/build-core.py"], cwd=tree, check=True)
        env = os.environ.copy()
        target = Path(env.get("CARGO_TARGET_DIR", ROOT / "app/src-tauri/target")).resolve()
        env["CARGO_TARGET_DIR"] = str(target)
        subprocess.run(["./node_modules/.bin/tauri","build","--bundles","app","--ci","--","--locked"],
                       cwd=tree/"app",env=env,check=True)
        app = target / "release/bundle/macos" / out.name
        restore_core(tree / "build/dist/agentbus-core", app)
        subprocess.run(["codesign","--force","--sign","-","--timestamp=none",str(app)],check=True)
        subprocess.run(["codesign","--verify","--deep","--strict",str(app)],check=True)
        shutil.copytree(app, out, symlinks=True)
    print(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--standalone", action="store_true")
    build(parser.parse_args().standalone)
