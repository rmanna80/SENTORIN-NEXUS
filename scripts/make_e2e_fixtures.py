#!/usr/bin/env python3
"""Write a few small fictional evidence files for the browser end-to-end test."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import helpers as H  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/nexus-e2e/fixtures")  # noqa: S108  # nosec B108
out.mkdir(parents=True, exist_ok=True)
base = H.scene(21, texts=[((90, 80), "WAREHOUSE 14 DOCK B", 54), ((900, 760), "SN KX-4471-B", 18)])
(out / "dock_overview.jpg").write_bytes(H.jpeg(base, exif_dt="2026:03:14 21:47:10", gps=(35.2271, -80.8431)))
(out / "dock_overview_later.jpg").write_bytes(H.jpeg(H.scene(21, texts=[((90, 80), "WAREHOUSE 14 DOCK B", 54), ((900, 760), "SN KX-4471-B", 18)],
                                                             extra_box=(520, 420, 700, 560)), quality=88, exif_dt="2026:03:14 22:31:02"))
(out / "incident_report.txt").write_bytes(
    b"INCIDENT REPORT (FICTIONAL)\n\nReport No. IR-2231\n\nOn 2026-03-14 at 21:40 the reporting officer arrived at 1200 Harbor Road. "
    b"The alarm panel showed the rear door opened at 21:12.\n\nSee Attachment B and photo IMG_0042.jpg for details.\n")
(out / "witness_statement.txt").write_bytes(
    b"WITNESS STATEMENT (FICTIONAL)\n\nI saw the rear door opened at 21:55 on March 14, 2026. A blue van was parked beside the loading dock gate.\n")
(out / "guard_log.pdf").write_bytes(H.pdf(["GUARD LOG (FICTIONAL)\n\nOn 2026-03-14 a white van was parked beside the loading dock gate.\n\nPosition logged as 35.227300, -80.843500."]))
print(out)

# a small records set for the records / identifier-index browser test
from datasets.synthetic import small_records  # noqa: E402

rec = out / "records"
rec.mkdir(exist_ok=True)
for name, data in {**small_records.files(), **small_records.message_files()}.items():
    (rec / name).write_bytes(data)
