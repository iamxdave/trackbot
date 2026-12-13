"""Wspólna mechanika genomu (parametrów strategii), które ewoluują: losowanie, mutacja, krzyżowanie."""
from __future__ import annotations

import random
from dataclasses import asdict, fields
from typing import ClassVar


class Genome:
    SPACE: ClassVar[dict[str, tuple[float, float]]] = {}   # nazwa -> (min, max)
    INTS: ClassVar[frozenset[str]] = frozenset()

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict):
        names = {f.name for f in fields(cls)}
        p = cls(**{k: v for k, v in d.items() if k in names})
        p._clip()
        return p

    @classmethod
    def random(cls, rng: random.Random):
        p = cls()
        for name, (lo, hi) in cls.SPACE.items():
            setattr(p, name, rng.uniform(lo, hi))
        p._clip()
        return p

    def mutate(self, rng: random.Random, rate: float = 0.25, sigma: float = 0.15):
        d = self.to_dict()
        for name, (lo, hi) in self.SPACE.items():
            if rng.random() < rate:
                d[name] = d[name] + rng.gauss(0.0, sigma * (hi - lo))
        return type(self).from_dict(d)

    def crossover(self, other, rng: random.Random):
        a, b = self.to_dict(), other.to_dict()
        return type(self).from_dict({k: a[k] if rng.random() < 0.5 else b[k] for k in a})

    def _clip(self) -> None:
        for name, (lo, hi) in self.SPACE.items():
            v = min(max(float(getattr(self, name)), lo), hi)
            setattr(self, name, int(round(v)) if name in self.INTS else v)

    def key(self) -> tuple:
        return tuple(round(v, 6) if isinstance(v, float) else v for v in self.to_dict().values())
