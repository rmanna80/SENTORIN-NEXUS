"""Multi-case synthetic investigation corpus (ported from Panopticon's generator, M1.8).

Written for a different project, not with NEXUS's detectors in view, so it is a second source of evaluation material
(see evaluations/run_corpus.py). The same tool wrote both projects, so it is not "independently authored" in the strict
sense that DEVELOPMENT_STATUS.md asks for; a case written by a person who has not seen the detectors still is.

Everything here is fictional: an invented jurisdiction, invented streets and businesses, names that are random
combinations of common names, telephone numbers only from the 555-0100..0199 block reserved for fiction, and e-mail
addresses only on example.com, example.org, or .test domains. A seed fully determines the output, so file hashes are
reproducible. Each case gets an incident report, witness statements, supplemental reports, e-mail, CSV records and a
scanned page; the ground truth lists every person, vehicle, case, planted inconsistency and cross-case link.

    python -m datasets.synthetic.corpus --seed 7 --cases 25 --out /tmp/corpus
"""

LABEL = "SYNTHETIC — FICTIONAL DATA — NOT A REAL CASE"
GENERATOR_VERSION = "1.0"
