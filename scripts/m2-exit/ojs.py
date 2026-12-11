"""
M2 exit run, the OJS part: the 50-article OJS 3.3 fixture (and the 2.4 one)
imported into a fresh journal over HTTP with the live worker, then the
field-by-field check. Each export gets a journal of its own.

    MODE=on|off python ojs.py
"""

import os
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(HERE.parents[1] / "apps" / "api"))
from tests.fixtures.ojs.build import write  # noqa: E402

from run import client  # noqa: E402

API = "http://localhost:8102"
WEB = "http://localhost:3102"
MODE = os.environ.get("MODE", "on")
TAG = str(int(time.time()))[-6:]


def ok(r, status=None):
    if (r.status_code != status) if status else not 200 <= r.status_code < 300:
        sys.exit(
            f"FAIL {r.request.method} {r.request.url} → {r.status_code}\n{r.text[:1500]}"
        )
    return r.json() if r.content else None


def wait(c, url, statuses, what, tries=600):
    for _ in range(tries):
        run = ok(c.get(url))
        if run["status"] in statuses:
            return run
        time.sleep(1)
    sys.exit(f"FAIL waiting for {what}: {run['status']}")


def main():
    admin = client()  # run.py's: carries the Secure auth cookies by hand
    ok(
        admin.post(
            "/auth/login",
            json={"email": "admin@example.org", "password": "M2-exit-admin!"},
        )
    )
    for version in os.environ.get("VERSIONS", "3.3 2.4").split():
        print(f"\n## OJS {version} export, 50 articles")
        short = f"ojs{version.replace('.', '')}{TAG}"
        jid = ok(
            admin.post("/journals", json={"name": f"Imported Journal {version}"}), 201
        )["id"]
        ok(
            admin.patch(
                f"/journals/{jid}/settings",
                json={
                    "short_name": short,
                    "primary_language": "en",
                    "publisher": "Soil Society",
                },
            )
        )
        ok(
            admin.put(
                f"/journals/{jid}/indexing-settings",
                json={"doi_prefix": "10.5555", "crossref_auto_deposit": True},
            )
        )
        export = write(OUT / f"export-{version}.xml", version)
        print(f"   export {export.stat().st_size} bytes")
        imports = f"/journals/{jid}/imports"
        r = ok(
            admin.post(
                imports,
                params={"ojs_base_url": "https://old.example.org/index.php/eco"},
                content=export.read_bytes(),
                headers={"Content-Type": "application/xml"},
            ),
            201,
        )
        url = f"{imports}/{r['id']}"
        dry = wait(admin, url, ("READY", "FAILED"), "the dry run")
        rep = dry["report"]
        print(
            f"   dry run: {dry['status']} ojs_version={dry.get('ojs_version')} summary={rep['summary']} can_confirm={rep['can_confirm']}"
        )
        unlicensed = [
            a["ojs_id"]
            for i in rep["issues"]
            for a in i["articles"]
            if "no_license" in [w["kind"] for w in a["warnings"]]
        ]
        if unlicensed:
            # OJS 2.4's articles 1–20 carry no license: a journal default fills them (OI12)
            print(
                f"   {len(unlicensed)} articles without a license: filling a default for 2021"
            )
            ok(
                admin.put(
                    f"{url}/fills",
                    json={
                        "license_defaults": [
                            {
                                "from_year": 2021,
                                "to_year": 2021,
                                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                            }
                        ]
                    },
                )
            )
            time.sleep(2)
            dry = wait(admin, url, ("READY", "FAILED"), "the dry run after fills")
            rep = dry["report"]
            left = [
                a["ojs_id"]
                for i in rep["issues"]
                for a in i["articles"]
                if "no_license" in [w["kind"] for w in a["warnings"]]
            ]
            print(
                f"   after fills: can_confirm={rep['can_confirm']}, still without a license: {len(left)}"
            )
        if not rep["can_confirm"]:
            sys.exit(f"FAIL can't confirm: {rep.get('blockers')}")
        ok(admin.post(f"{url}/confirm"))
        done = wait(admin, url, ("DONE", "FAILED"), "the import")
        rep = done["report"]
        print(
            f"   import: {done['status']} result={rep.get('result', {}).get('articles')}"
        )
        print(
            f"   field-by-field check: checked={rep['check']['checked']} with_differences={rep['check']['with_differences']}"
        )
        print(f"   DOIs kept: {len(rep.get('dois', {}).get('articles', []))}")
        issues = ok(httpx.get(f"{API}/public/journals/{short}/issues"))
        items = (
            issues
            if isinstance(issues, list)
            else issues.get("items", issues.get("issues", []))
        )
        print(f"   public issues: {len(items)}")
        first = ok(httpx.get(f"{API}/public/journals/{short}/issues/{items[0]['id']}"))
        arts = first.get("articles", [])
        a = arts[0]
        page = httpx.get(f"{WEB}/j/{short}/articles/{a['id']}", timeout=60)
        print(
            f"   an imported article page: {page.status_code}, citation tags {page.text.count('name=\"citation_')}"
        )
        pdf = httpx.get(
            f"{API}/public/journals/{short}/articles/{a['id']}/pdf",
            follow_redirects=True,
        )
        print(f"   its PDF: {pdf.status_code} {pdf.headers.get('content-type')}")


if __name__ == "__main__":
    main()
