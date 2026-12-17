"""Read the transaction list of a Swingbench config XML (the file given to charbench -c).

Used by the workload plan to check -di names against the chosen config and to tell an Order Entry
config from a Stress Test one (or any other workload of workloads.CATALOG, by the class packages of its
transactions). Only the local file is read; nothing is fetched.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from . import workloads

STRESS_PACKAGE = ".benchmarks.stresstest."
BENCHMARK_LABELS = workloads.LABELS
MAX_BYTES = 2 * 1024 * 1024


class ConfigError(Exception):
    pass


@dataclass
class Txn:
    short_name: str
    class_name: str
    enabled: bool


@dataclass
class SwingConfig:
    name: str
    txns: list[Txn]
    user_name: str = ""        # Connection/UserName: the schema user the XML was written for

    @property
    def packages(self) -> set[str]:
        return {workloads.package_of(t.class_name) for t in self.txns if t.class_name}

    def matches(self, benchmark: str) -> bool:
        """True when every transaction class comes from a package of that workload (no class names: unknown,
        so not held against it)."""
        pk = self.packages
        return not pk or pk <= set(workloads.spec(benchmark).packages)

    def detected(self) -> list[str]:
        """Ids of the catalog workloads this XML can be."""
        return [w.id for w in workloads.match_packages(self.packages)]

    @property
    def short_names(self) -> list[str]:
        return [t.short_name for t in self.txns]

    @property
    def benchmark(self) -> str:
        """First catalog workload this XML matches ('stresstest' for a Stress Test XML), else 'soe'."""
        found = self.detected()
        return found[0] if found else "soe"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(el: ET.Element, name: str) -> str:
    for c in el:
        if _local(c.tag) == name:
            return (c.text or "").strip()
    return ""


def read_config(path: str | Path) -> SwingConfig:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            raise ConfigError(f"{p} is larger than {MAX_BYTES // 1024 // 1024} MiB")
        root = ET.fromstring(p.read_bytes())
    except OSError as exc:
        raise ConfigError(f"cannot read {p}: {exc.strerror or exc}") from exc
    except ET.ParseError as exc:
        raise ConfigError(f"{p} is not valid XML: {exc}") from exc
    txns = []
    for el in root.iter():
        if _local(el.tag) == "Transaction":
            short = _child_text(el, "ShortName")
            if short:
                txns.append(Txn(short, _child_text(el, "ClassName"),
                                _child_text(el, "Enabled").lower() != "false"))
    if not txns:
        raise ConfigError(f"{p} has no TransactionList/Transaction entries")
    user = ""
    for el in root.iter():
        if _local(el.tag) in ("Connection", "ConnectionDetails"):
            user = _child_text(el, "UserName")
            break
    return SwingConfig(_child_text(root, "Name"), txns, user)


def unknown_disabled(cfg: SwingConfig, disable_txns: str) -> list[str]:
    """-di names that are not ShortNames of the config (compared without case, to never block a valid name)."""
    names = {n.upper() for n in cfg.short_names}
    return [n for n in (x.strip() for x in disable_txns.split(",")) if n and n.upper() not in names]
