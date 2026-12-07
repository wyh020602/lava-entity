"""TOML configuration (stdlib ``tomllib``, ``tomli`` on Python 3.10).

Defaults mirror the parameters reported in the paper, so a bare ``Config()`` is
a working configuration and every knob below is documented in ``configs/*.toml``.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from pathlib import Path

try:  # Python >= 3.11
    import tomllib
except ImportError:  # pragma: no cover - Python 3.10 only
    import tomli as tomllib

from .detect import Rules


@dataclass
class SiteConfig:
    name: str = "site01"
    title: str = "Lava plateau semantic entity extraction"


@dataclass
class InputConfig:
    path: str = ""
    kind: str = "auto"          # auto | gaussian | points
    min_opacity: float = 0.55


@dataclass
class FeatureConfig:
    radius: float = 0.22
    min_neighbours: int = 5
    shell_half_width: float = 0.50
    shell_passes: int = 2


@dataclass
class SurfaceConfig:
    cell_size: float = 0.10
    grow_cells: int = 2


@dataclass
class OutputConfig:
    dir: str = "results"
    formats: list[str] = field(default_factory=lambda: [
        "geojson", "sqlite", "csv", "xlsx", "asc", "hillshade", "scene"])
    write_cloud: bool = True
    max_view_points: int = 0


@dataclass
class Config:
    site: SiteConfig = field(default_factory=SiteConfig)
    input: InputConfig = field(default_factory=InputConfig)
    features: FeatureConfig = field(default_factory=FeatureConfig)
    surface: SurfaceConfig = field(default_factory=SurfaceConfig)
    detect: Rules = field(default_factory=Rules)
    output: OutputConfig = field(default_factory=OutputConfig)
    root: str = "."

    @classmethod
    def load(cls, path: str, overrides: dict | None = None) -> Config:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
        overrides = overrides or {}
        root = str(Path(path).resolve().parent.parent)
        cfg = cls(root=root)
        for f in fields(cls):
            if f.name in {"root", "detect"}:
                continue
            sub = getattr(cfg, f.name)
            for line in raw.get(f.name, {}):
                if not hasattr(sub, line):
                    raise ValueError(f"unknown key [{f.name}] {line}")
                setattr(sub, line, raw[f.name][line])
        cfg.detect = Rules.from_dict(raw.get("detect"))
        for key, value in overrides.items():
            group, _, name = key.partition(".")
            if not name:
                raise ValueError(f"override needs group.key, got {key!r}")
            setattr(getattr(cfg, group), name, value)
        return cfg

    # ------------------------------------------------------------------ paths
    def resolve(self, p: str) -> str:
        p = os.path.expandvars(os.path.expanduser(str(p)))
        return p if os.path.isabs(p) else os.path.join(self.root, p)

    @property
    def input_path(self) -> str:
        if not self.input.path:
            raise ValueError("config: [input] path is empty")
        return self.resolve(self.input.path)

    @property
    def out_dir(self) -> str:
        return self.resolve(os.path.join(self.output.dir, self.site.name))

    def dump(self) -> dict:
        from dataclasses import asdict

        d = {f.name: asdict(getattr(self, f.name)) for f in fields(self)
             if f.name not in {"root", "detect"}}
        d["detect"] = self.detect.to_dict()
        return d
