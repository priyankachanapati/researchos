"""Curated KB source registry (sources.toml) and repository fetching."""

import fnmatch
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

SOURCES_FILE = Path(__file__).with_name("sources.toml")


@dataclass(frozen=True)
class SourceConfig:
    slug: str
    name: str
    framework: str
    repo: str
    ref: str
    version_label: str
    license: str
    homepage: str
    root: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    url_base: str
    url_ext: str
    extra_paths: tuple[str, ...] = field(default_factory=tuple)

    def page_url(self, rel_path: str) -> str:
        """Public documentation URL for a file path relative to `root`."""
        p = PurePosixPath(rel_path)
        if self.url_ext == "keep":
            return self.url_base + rel_path
        stem = str(p.with_suffix(""))
        if self.url_ext == "/":
            stem = stem.removesuffix("/index").removesuffix("index")
            return self.url_base + (stem + "/" if stem else "")
        return self.url_base + stem + self.url_ext

    def matches(self, rel_path: str) -> bool:
        def hit(patterns: tuple[str, ...]) -> bool:
            return any(_glob_match(rel_path, pat) for pat in patterns)

        return hit(self.include) and not hit(self.exclude)


def _glob_match(path: str, pattern: str) -> bool:
    """fnmatch where '*' stays within one path segment and '**/' spans directories."""
    if "**" in pattern:
        # '**/x' also matches 'x' at the top level
        return fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, pattern.replace("**/", ""))
    if path.count("/") != pattern.count("/"):
        return False
    return fnmatch.fnmatch(path, pattern)


def load_sources(path: Path = SOURCES_FILE) -> list[SourceConfig]:
    data = tomllib.loads(path.read_text())
    sources = []
    for raw in data["source"]:
        sources.append(
            SourceConfig(
                slug=raw["slug"],
                name=raw["name"],
                framework=raw["framework"],
                repo=raw["repo"],
                ref=raw["ref"],
                version_label=raw["version_label"],
                license=raw["license"],
                homepage=raw["homepage"],
                root=raw["root"],
                include=tuple(raw["include"]),
                exclude=tuple(raw.get("exclude", [])),
                url_base=raw["url_base"],
                url_ext=raw["url_ext"],
                extra_paths=tuple(raw.get("extra_paths", [])),
            )
        )
    slugs = [s.slug for s in sources]
    if len(slugs) != len(set(slugs)):
        raise ValueError("duplicate source slug in sources.toml")
    return sources


@dataclass(frozen=True)
class FetchedSource:
    config: SourceConfig
    checkout: Path  # repository working tree
    commit_sha: str

    @property
    def root_dir(self) -> Path:
        return self.checkout / self.config.root if self.config.root else self.checkout

    def files(self) -> list[tuple[str, Path]]:
        """(path relative to root, absolute path) for every included file, sorted."""
        out = []
        base = self.root_dir
        for f in sorted(base.rglob("*")):
            if f.is_file() and ".git" not in f.parts:
                rel = f.relative_to(base).as_posix()
                if self.config.matches(rel):
                    out.append((rel, f))
        return out


def _git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(  # noqa: S603 - fixed binary, arguments from our own config file
        ["git", *args],  # noqa: S607
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )
    return result.stdout.strip()


def fetch_source(config: SourceConfig, cache_dir: Path) -> FetchedSource:
    """Shallow, sparse, blob-filtered clone of only the paths we ingest.

    The checkout is reused when the pinned ref is unchanged, so re-ingestion is cheap.
    """
    checkout = cache_dir / config.slug
    patterns = [f"/{config.root}/{p}" if config.root else f"/{p}" for p in config.include]
    patterns += [f"/{p}" for p in config.extra_paths]
    if not (checkout / ".git").exists():
        checkout.parent.mkdir(parents=True, exist_ok=True)
        _git(
            "clone",
            "--quiet",
            "--depth",
            "1",
            "--filter=blob:none",
            "--sparse",
            "--branch",
            config.ref,
            config.repo,
            str(checkout),
        )
    else:
        _git("fetch", "--quiet", "--depth", "1", "origin", config.ref, cwd=checkout)
        _git("checkout", "--quiet", "FETCH_HEAD", cwd=checkout)
    _git("sparse-checkout", "set", "--no-cone", *patterns, cwd=checkout)
    sha = _git("rev-parse", "HEAD", cwd=checkout)
    return FetchedSource(config=config, checkout=checkout, commit_sha=sha)
