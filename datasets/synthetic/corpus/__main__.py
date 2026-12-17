"""python -m datasets.synthetic.corpus --seed 7 --cases 25 --out DIR"""
import argparse
from pathlib import Path

from datasets.synthetic.corpus.render import generate


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--cases", type=int, default=10)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    manifest = generate(a.seed, a.cases, a.out)
    print(f"{len(manifest['cases'])} cases, {len(manifest['files'])} files written to {a.out}")


if __name__ == "__main__":
    main()
