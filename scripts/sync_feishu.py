#!/usr/bin/env python3
"""Mirror the Feishu animation library, with its inline images and attachments."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
from unicodedata import normalize
from urllib.parse import quote
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://my.feishu.cn/docx/VsqydAN97o66VyxEbIqcGfVFntd"
MANIFEST = Path("library/manifest.json")
HORIZONTAL_PAGES = {
    "转场模板": "transitions",
    "图形与特效组件": "effects",
    "逐镜动画指令": "shot-by-shot",
    "录屏动作": "screen-recording",
    "关键帧对照": "keyframes",
}
ALLOWED_TAGS = {
    "root", "title", "h1", "h2", "h3", "h4", "p", "b", "i", "strong", "em",
    "br", "a", "img", "figure", "source", "table", "colgroup", "col",
    "thead", "tbody", "tr", "th", "td",
}


def run_cli(args, cwd=ROOT):
    result = subprocess.run(["lark-cli", *args, "--as", "user"], cwd=cwd,
                            capture_output=True, text=True)
    if result.returncode:
        error = result.stderr or result.stdout
        raise RuntimeError(error.strip())
    reply = json.loads(result.stdout)
    if not reply.get("ok"):
        raise RuntimeError("Feishu CLI returned an unsuccessful result.")
    return reply["data"]


def parse(document):
    content = ET.fromstring("<root>" + document["content"] + "</root>")
    unsupported = {node.tag for node in content.iter()} - ALLOWED_TAGS
    if unsupported:
        raise ValueError(f"Add export support for these Feishu elements: {sorted(unsupported)}")
    rows = [row for table in content.iter("table") for row in table.findall("tbody/tr")]
    counts = {"tables": len(list(content.iter("table"))), "rows": len(rows),
              "images": len(list(content.iter("img"))), "attachments": len(list(content.iter("source")))}
    return content, counts


def checksum(path):
    with path.open("rb") as handle:
        digest = sha256()
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def asset_inventory(content):
    nodes, assets, paths = {}, {}, set()
    for node in content.iter():
        if node.tag not in {"img", "source"}:
            continue
        token = node.get("src") or node.get("token")
        if not token:
            raise ValueError(f"Missing source token for {node.get('name')}")
        key = sha256(token.encode()).hexdigest()
        if key not in assets:
            original = node.get("name") or f"{key[:12]}.jpg"
            name = normalize("NFC", re.sub(r'[/\\<>:"|?*\x00-\x1f]', "_", original)).strip(". ")
            if not name:
                raise ValueError(f"Unusable asset name {original!r}")
            folder = "images" if node.tag == "img" else "attachments"
            path = Path("assets/feishu") / folder / name
            if path.as_posix().casefold() in paths:
                path = path.with_name(f"{path.stem}-{key[:10]}{path.suffix}")
            paths.add(path.as_posix().casefold())
            assets[key] = {"path": path.as_posix(), "name": original, "token": token,
                           "declared_bytes": int(node.get("size", 0))}
        nodes[node] = assets[key]
    return nodes, assets


def relative(target, page):
    return quote(Path(os.path.relpath(target, page.parent)).as_posix(), safe="/.-_")


def escape_text(text, cell):
    return text.replace("|", "&#124;").replace("\n", " " if cell else "\n")


def rendering(el, page, assets, cell=False):
    tag = el.tag
    if tag in {"img", "source"}:
        asset = assets[el]
        name = escape_text(asset["name"], cell).replace("[", r"\[").replace("]", r"\]")
        url = relative(asset["path"], page)
        image = f"![{name}]({url})"
        return f"[{image}]({url})" if tag == "img" else f"[下载原件 · {name}]({url})"
    if tag == "br":
        return "<br>"
    children = [escape_text(el.text or "", cell)]
    for child in el:
        children.append(rendering(child, page, assets, cell))
        children.append(escape_text(child.tail or "", cell))
    result = "".join(children)
    if tag in {"b", "strong"}:
        return f"**{result}**"
    if tag in {"em", "i"}:
        return f"*{result}*"
    if tag == "a":
        return f"[{result}]({el.attrib['href']})"
    return result


def table_text(table, page, assets):
    heads = table.findall("thead/tr")
    if len(heads) != 1:
        raise ValueError("Unsupported table header layout.")
    rows = heads + table.findall("tbody/tr")
    if any(cell.get("rowspan") or cell.get("colspan") for row in rows for cell in row):
        raise ValueError("Merged cells need explicit export support.")
    matrix = [
        ["<br>".join(rendering(block, page, assets, cell=True) for block in cell)
         if len(cell) else rendering(cell, page, assets, cell=True) for cell in row]
        for row in rows
    ]
    if any(len(row) != len(matrix[0]) for row in matrix):
        raise ValueError("Inconsistent number of columns in Feishu table.")
    matrix.insert(1, ["---"] * len(matrix[0]))
    return "\n".join("| " + " | ".join(row) + " |" for row in matrix)


def plan_pages(content):
    home = Path("library/README.md")
    pages = {home: []}
    parents = {}
    active = home
    area = None
    outfit = None
    for node in content:
        label = "".join(node.itertext()).strip() if node.tag.startswith("h") else ""
        parent, target = None, None
        if node.tag == "h1" and label.startswith("横屏动画库"):
            area, outfit = Path("library/landscape"), None
            parent, target = home, area / "README.md"
        elif node.tag == "h1" and label.startswith("竖屏动画库"):
            area, outfit = Path("library/portrait"), None
            parent, target = home, area / "README.md"
        elif area == Path("library/landscape") and node.tag == "h1" and label in HORIZONTAL_PAGES:
            parent, target = area / "README.md", area / (HORIZONTAL_PAGES[label] + ".md")
        elif area == Path("library/portrait") and node.tag == "h2" and re.match(r"[A-Z] 风格", label):
            outfit = area / label[0].lower()
            parent, target = area / "README.md", outfit / "README.md"
        elif outfit and node.tag == "h3" and re.match(r"V\d+｜", label):
            parent, target = outfit / "README.md", outfit / (label.split("｜", 1)[0] + ".md")
        if target:
            if target in pages:
                raise ValueError(f"Duplicate chapter destination: {target}")
            parents[target] = parent
            active = target
            pages[active] = []
        pages[active].append(node)
    return pages, parents


def export_pages(content, assets, stage):
    pages, parents = plan_pages(content)
    children = {page: [] for page in pages}
    for page, parent in parents.items():
        children[parent].append(page)
    for page, elements in pages.items():
        lines = []
        first = elements[0]
        start_level = int(first.tag[1:]) if first.tag.startswith("h") else 0
        lines.append("# " + (rendering(first, page, assets) or "AI 剪辑动画库"))
        if page in parents:
            lines.append(f"[返回上级]({relative(parents[page], page)})")
        for child in children[page]:
            lines.append(f"- [{rendering(pages[child][0], page, assets)}]({relative(child, page)})")
        for el in elements[1:]:
            if el.tag == "table":
                lines.append(table_text(el, page, assets))
            elif el.tag.startswith("h"):
                level = min(6, max(2, int(el.tag[1:]) - start_level + 1))
                lines.append("#" * level + " " + rendering(el, page, assets))
            else:
                lines.append(rendering(el, page, assets))
        dest = stage / page
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
    return [page.as_posix() for page in pages]


def download(key, asset, stage, previous):
    relpath = Path(asset["path"])
    target = stage / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    old = previous.get(key, {})
    existing = ROOT / old.get("path", asset["path"])
    if existing.is_file() and old.get("sha256") == checksum(existing):
        shutil.copy2(existing, target)
    else:
        for attempt in range(4):
            try:
                run_cli(["docs", "+media-download", "--token", asset["token"],
                         "--output", "./" + relpath.as_posix(), "--overwrite"], cwd=stage)
                break
            except RuntimeError as exc:
                if attempt == 3:
                    raise RuntimeError(f"Cannot download {asset['name']}: {exc}") from exc
                time.sleep(2 ** attempt)
    size = target.stat().st_size
    if size == 0 or asset["declared_bytes"] not in (0, size):
        raise ValueError(f"Unexpected byte count for {asset['name']}: {size}")
    return {"path": asset["path"], "name": asset["name"], "bytes": size, "sha256": checksum(target)}


def verify():
    data = json.loads((ROOT / MANIFEST).read_text())
    for asset in data["assets"].values():
        path = ROOT / asset["path"]
        if not path.is_file() or path.stat().st_size != asset["bytes"] or checksum(path) != asset["sha256"]:
            raise ValueError(f"Missing or modified asset: {asset['path']}")
    for page, digest in data["pages"].items():
        path = ROOT / page
        if not path.is_file() or checksum(path) != digest:
            raise ValueError(f"Missing or modified library page: {page}")
    print(f"Verified revision {data['revision']} with {len(data['assets'])} assets and {len(data['pages'])} pages.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="Use an already fetched docs +fetch JSON response.")
    parser.add_argument("--verify", action="store_true", help="Check the local mirror without reading Feishu.")
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 17), metavar="1–16")
    args = parser.parse_args()
    if args.verify:
        verify()
        return
    if args.snapshot:
        document = json.loads(args.snapshot.read_text())["data"]["document"]
    else:
        document = run_cli(["docs", "+fetch", "--doc", SOURCE, "--detail", "full"])["document"]
    content, counts = parse(document)
    nodes, assets = asset_inventory(content)
    previous_path = ROOT / MANIFEST
    previous = json.loads(previous_path.read_text()) if previous_path.is_file() else {}
    with TemporaryDirectory(prefix=".feishu-sync-", dir=ROOT) as tmp:
        stage = Path(tmp)
        pages = export_pages(content, nodes, stage)
        downloaded = {}
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            jobs = {pool.submit(download, key, asset, stage, previous.get("assets", {})): key for key, asset in assets.items()}
            for count, future in enumerate(as_completed(jobs), 1):
                downloaded[jobs[future]] = future.result()
                if count % 50 == 0 or count == len(assets):
                    print(f"Assets: {count}/{len(assets)}", flush=True)
        page_hashes = {page: checksum(stage / page) for page in pages}
        manifest = {"source": SOURCE, "revision": document["revision_id"], "counts": counts,
                    "pages": page_hashes, "assets": dict(sorted(downloaded.items()))}
        (stage / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        for filename in pages + [a["path"] for a in downloaded.values()] + [MANIFEST.as_posix()]:
            dest = ROOT / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            (stage / filename).replace(dest)
        active = set(pages) | {a["path"] for a in downloaded.values()}
        old_media = {asset["path"]: asset["sha256"] for asset in previous.get("assets", {}).values()}
        old_pages = previous.get("pages", {})
        old_files = {**old_media, **(old_pages if isinstance(old_pages, dict) else {})}
        for filename, digest in old_files.items():
            path = ROOT / filename
            if filename not in active and path.is_file() and checksum(path) == digest:
                path.unlink()
    verify()


if __name__ == "__main__":
    main()
