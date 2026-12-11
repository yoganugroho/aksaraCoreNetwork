"""The saved OAI-PMH responses against OAI-PMH 2.0 (+ oai_dc, oai-identifier),
and the JATS file and the jats records against JATS Publishing 1.4."""

import glob
import os
import sys

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
API_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "apps", "api"
)
sys.path.insert(0, API_DIR)
os.chdir(API_DIR)  # the settings read apps/api's .env
from lxml import etree  # noqa: E402
from tests.test_oai_protocol import SCHEMA  # noqa: E402
from tests.test_jats import JATS_SCHEMA  # noqa: E402

mode = sys.argv[1]
for f in sorted(glob.glob(f"{HERE}/oai-{mode}-*.xml")):
    doc = etree.parse(f)
    print(
        f"{'valid  ' if SCHEMA.validate(doc) else 'INVALID'} OAI-PMH  {f}",
        *[e.message for e in SCHEMA.error_log][:3],
    )
    for art in doc.iter("{*}article"):
        ok = JATS_SCHEMA.validate(etree.ElementTree(art))
        print(
            f"{'valid  ' if ok else 'INVALID'} JATS 1.4 record in {f}",
            *[e.message for e in JATS_SCHEMA.error_log][:3],
        )
doc = etree.parse(f"{HERE}/jats-{mode}.xml")
print(
    f"{'valid  ' if JATS_SCHEMA.validate(doc) else 'INVALID'} JATS 1.4 jats-{mode}.xml",
    *[e.message for e in JATS_SCHEMA.error_log][:3],
)
