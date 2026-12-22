"""Safely expose a small, explicit subset of this Obsidian vault to MkDocs."""

from __future__ import annotations

import logging
import posixpath
import re
import subprocess

import yaml
from collections import defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import PluginError
from mkdocs.structure.files import File, Files


REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
PRIVATE_DIRECTORIES = {"工作", "留学"}


def _check_publishable_path(repo_path: str) -> None:
    resolved = (REPOSITORY_ROOT / repo_path).resolve()
    try:
        relative = resolved.relative_to(REPOSITORY_ROOT)
    except ValueError as exc:
        raise PluginError(f"站点文件越过仓库边界：{repo_path}") from exc
    if PRIVATE_DIRECTORIES.intersection(relative.parts):
        raise PluginError(f"禁止将工作或留学资料发布到网站：{repo_path}")

SECTIONS = {
    "生成式软件工程": ("生成式软件工程/",),
    "AI Agent": ("AI/AI Agent学习/",),
    "大语言模型": ("AI/LLM大模型学习/",),
    "Python": ("AI/Python查缺补漏/",),
    "AI 工具": ("AI/AI 工具学习/",),
}


def collect_notes(tracked):
    sections = {}
    for title, roots in SECTIONS.items():
        notes = []
        for path in sorted(tracked):
            if not path.startswith(roots) or not path.endswith(".md"):
                continue
            parts = PurePosixPath(path).parts
            if any(part.startswith((".", "_")) or part in PRIVATE_DIRECTORIES |
                   {"附件", "草稿", "私密", "源码", "MokioAgent-theory"} for part in parts):
                continue
            if any(word in path for word in ("面试", "未命名", "README", "草稿", "私密")):
                continue
            _check_publishable_path(path)
            source = (REPOSITORY_ROOT / path).read_text(encoding="utf-8-sig").strip()
            if not source:
                continue
            if source.startswith("---\n") and "\n---" in source:
                metadata = yaml.safe_load(source[4:].split("\n---", 1)[0])
                if isinstance(metadata, dict) and str(metadata.get("publish")).lower() == "false":
                    continue
            notes.append(path)
        if notes:
            sections[title] = sorted(notes, key=lambda path: re.sub(
                r"\d+", lambda match: match.group().zfill(8), PurePosixPath(path).stem))
    return sections

WIKI_EMBED_RE = re.compile(r"!\[\[([^\]]+)\]\]")
MARKDOWN_IMAGE_RE = re.compile(
    r"!\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s\)]+))(?:\s+['\"][^'\"]*['\"])?\s*\)"
)
HTML_IMAGE_RE = re.compile(r"<img\b[^>]*?\bsrc=['\"]([^'\"]+)['\"]", re.IGNORECASE)
EXTERNAL_TARGET_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", re.IGNORECASE)

log = logging.getLogger("mkdocs.study_notes")
_wiki_assets: dict[tuple[str, str], str] = {}


def _git_tracked_paths() -> set[str]:
    """Return Git-tracked repository paths, decoded deterministically as UTF-8."""
    try:
        result = subprocess.run(
            ["git", "-c", "core.quotePath=false", "ls-files", "-z"],
            cwd=REPOSITORY_ROOT,
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PluginError("无法读取 Git 跟踪清单；为避免泄露本地文件，已停止构建。") from exc

    tracked = {
        item.decode("utf-8").replace("\\", "/")
        for item in result.stdout.split(b"\0")
        if item
    }
    return {path for path in tracked if (REPOSITORY_ROOT / path).is_file()}


def _normalize_repo_path(path: PurePosixPath) -> str:
    normalized = posixpath.normpath(path.as_posix())
    if normalized == ".." or normalized.startswith("../"):
        raise PluginError(f"站点资源越过了仓库边界：{path}")
    return normalized


def _local_target(target: str) -> str | None:
    target = target.strip().strip("<>")
    if not target or EXTERNAL_TARGET_RE.match(target):
        return None
    return unquote(target.split("#", 1)[0].split("?", 1)[0])


def _resolve_relative_asset(page_path: str, target: str, tracked: set[str]) -> str | None:
    local = _local_target(target)
    if local is None:
        return None
    candidate = _normalize_repo_path(PurePosixPath(page_path).parent / local)
    if candidate in tracked and (REPOSITORY_ROOT / candidate).is_file():
        return candidate
    parts = PurePosixPath(local).parts
    if parts and ".." not in parts and not PRIVATE_DIRECTORIES.intersection(parts):
        nearby = [(PurePosixPath(page_path).parent / folder / parts[-1]).as_posix()
                  for folder in ("图片和附件", "附件", "attachments")]
        matches = set(nearby).intersection(tracked)
        if len(matches) == 1:
            return matches.pop()
    return None


def _resolve_wiki_asset(
    page_path: str,
    embed: str,
    tracked: set[str],
    tracked_by_name: dict[str, list[str]],
) -> str:
    target = embed.split("|", 1)[0].split("#", 1)[0].strip()
    if not target:
        raise PluginError(f"空的 Obsidian 嵌入：{page_path}")

    relative = _resolve_relative_asset(page_path, target, tracked)
    if relative:
        return relative

    root_relative = _normalize_repo_path(PurePosixPath(target))
    if root_relative in tracked and (REPOSITORY_ROOT / root_relative).is_file():
        return root_relative

    matches = tracked_by_name.get(PurePosixPath(target).name, [])
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise PluginError(f"找不到已跟踪的 Obsidian 附件：{target}（页面：{page_path}）")
    raise PluginError(f"Obsidian 附件名称不唯一：{target}（页面：{page_path}）")


def _append_generated_file(files: Files, config: MkDocsConfig, repo_path: str) -> None:
    _check_publishable_path(repo_path)
    if files.get_file_from_path(repo_path) is not None:
        return
    source = REPOSITORY_ROOT / repo_path
    files.append(File.generated(config, repo_path, abs_src_path=str(source)))


def on_files(files: Files, config: MkDocsConfig, **kwargs: object) -> Files:
    """Add only allowlisted notes and their tracked local images to MkDocs."""
    del kwargs
    for file in files:
        if file.abs_src_path and Path(file.abs_src_path).is_relative_to(REPOSITORY_ROOT):
            _check_publishable_path(str(Path(file.abs_src_path).relative_to(REPOSITORY_ROOT)))
    tracked = _git_tracked_paths()
    tracked_by_name: dict[str, list[str]] = defaultdict(list)
    for path in tracked:
        tracked_by_name[PurePosixPath(path).name].append(path)

    assets: set[str] = set()
    _wiki_assets.clear()

    sections = collect_notes(tracked)
    config.nav = [{"首页": "index.md"}]
    pages = []
    for title, notes in sections.items():
        config.nav.append({title: [{PurePosixPath(path).stem: path} for path in notes]})
        pages.extend(notes)
    if not pages:
        raise PluginError("没有找到可发布的学习笔记")
    for page_path in pages:
        markdown = (REPOSITORY_ROOT / page_path).read_text(encoding="utf-8")
        _append_generated_file(files, config, page_path)

        for match in WIKI_EMBED_RE.finditer(markdown):
            embed = match.group(1)
            asset = _resolve_wiki_asset(page_path, embed, tracked, tracked_by_name)
            if asset.lower().endswith(".pdf"):
                _check_publishable_path(asset)
                continue
            _wiki_assets[(page_path, embed)] = asset
            assets.add(asset)

        image_targets = [
            match.group(1) or match.group(2)
            for match in MARKDOWN_IMAGE_RE.finditer(markdown)
        ]
        image_targets.extend(match.group(1) for match in HTML_IMAGE_RE.finditer(markdown))
        for target in image_targets:
            if _local_target(target) is None:
                continue
            asset = _resolve_relative_asset(page_path, target, tracked)
            if asset is None:
                log.info("缺图 %s %s", page_path, target)
                continue
            _wiki_assets[(page_path, target)] = asset
            assets.add(asset)

    for asset in sorted(assets):
        if PurePosixPath(asset).suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg"}:
            raise PluginError(f"附件不是允许的图片：{asset}")
        _append_generated_file(files, config, asset)

    log.info("Published: %d pages and %d tracked assets", len(pages), len(assets))
    return files


def on_page_markdown(markdown: str, page: object, **kwargs: object) -> str:
    """Translate Obsidian image embeds without changing the source notes."""
    page_path = page.file.src_uri
    if page_path == "index.md":
        for section in kwargs["config"].nav[1:]:
            for title, links in section.items():
                markdown += f"\n\n## {title}\n\n"
                for link in links:
                    for label, path in link.items():
                        markdown += f"- [{label}](<{path}>)\n"
        return markdown

    def replace_embed(match: re.Match[str]) -> str:
        embed = match.group(1)
        asset = _wiki_assets.get((page_path, embed))
        if asset is None:
            return f"（未嵌入附件：{embed.split('|')[0]}）"
        relative = posixpath.relpath(asset, PurePosixPath(page_path).parent.as_posix())
        encoded = quote(relative, safe="/@:+")
        alt = PurePosixPath(asset).name
        return f"![{alt}]({encoded})"

    def fix_image(match):
        target = match.group(1) or match.group(2)
        if _local_target(target) is None:
            return match.group()
        asset = _wiki_assets.get((page_path, target))
        if not asset:
            return "（图片暂缺）"
        relative = posixpath.relpath(asset, PurePosixPath(page_path).parent.as_posix())
        return match.group().replace(target, quote(relative, safe="/@:+"))

    markdown = MARKDOWN_IMAGE_RE.sub(fix_image, markdown)
    return WIKI_EMBED_RE.sub(replace_embed, markdown)
