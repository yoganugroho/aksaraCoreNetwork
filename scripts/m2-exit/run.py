"""
M2 exit run (product.md milestone M2; roadmap Checkpoint M2) against a live
install: the API on 8102, its Celery worker, Mailpit for email, the web app
on 3102. Only HTTP: no database writes, no test fixtures.

Fresh install, serve it, run (from the repo root; needs make infra's
Postgres, Redis, SeaweedFS and Mailpit):

    MODE=on scripts/m2-exit/reset.sh
    MODE=on scripts/m2-exit/serve.sh        # and the web app, see serve.sh
    MODE=on apps/api/.venv/bin/python scripts/m2-exit/run.py
    MODE=on apps/api/.venv/bin/python scripts/m2-exit/ojs.py    # VERSIONS="3.3" or "2.4"
    apps/api/.venv/bin/python scripts/m2-exit/validate.py on

The OJS 3.3 and 2.4 fixtures share their DOIs, so import each on its own
fresh install (reset between). Output goes to scripts/m2-exit/out/.

accepted paper → copyedit → galley → published in an issue → landing page
tags → OAI-PMH → DOI deposit attempt → 50-article OJS import, field by field.
"""

import json
import os
import re
import sys
import time

from pathlib import Path

import fitz
import httpx

API = "http://localhost:8102"
WEB = "http://localhost:3102"
MAIL = "http://localhost:8025"
MODE = os.environ.get("MODE", "on")
AI = MODE == "on"
PW = "M2-exit-pass!"
TAG = str(int(time.time()))[-6:]  # keeps this run's emails apart in Mailpit
LOG: list[str] = []
OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)


def step(msg):
    LOG.append(msg)
    print(f"\n## {msg}", flush=True)


def ok(r, status=None):
    """status=None: any 2xx."""
    if (r.status_code != status) if status else not 200 <= r.status_code < 300:
        sys.exit(
            f"FAIL {r.request.method} {r.request.url} → {r.status_code} (wanted {status})\n{r.text[:1500]}"
        )
    return r.json() if r.content and "json" in r.headers.get("content-type", "") else r


def pdf(text, title=None):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    if title:
        doc.set_metadata({"title": title})
    return doc.tobytes()


_LAST: dict[str, list[float]] = {}


def _pace(request):
    """The auth routes allow 5 calls a minute per IP: wait for a free slot."""
    path = request.url.path
    if not path.startswith(("/auth/", "/review-invitations/")):
        return
    calls = [t for t in _LAST.get(path, []) if time.time() - t < 61]
    if len(calls) >= 5:
        time.sleep(61 - (time.time() - calls[0]))
        calls = calls[1:]
    _LAST[path] = calls + [time.time()]


class Session:
    """The API's auth cookies are Secure, which httpx won't send over plain
    http (a browser treats localhost as secure): carry them by hand, and
    refresh the 15-minute access token before it runs out."""

    def __init__(self, c):
        self.c, self.tokens, self.at = c, {}, 0.0

    def request(self, request):
        _pace(request)
        if (
            self.tokens.get("refresh_token")
            and time.time() - self.at > 600
            and request.url.path != "/auth/refresh"
        ):
            r = httpx.post(
                f"{API}/auth/refresh",
                headers={"Cookie": f"refresh_token={self.tokens['refresh_token']}"},
            )
            self.take(r)
        if self.tokens:
            request.headers["Cookie"] = "; ".join(
                f"{k}={v}" for k, v in self.tokens.items()
            )

    def take(self, response):
        for h in response.headers.get_list("set-cookie"):
            name, _, rest = h.partition("=")
            if name in ("access_token", "refresh_token"):
                self.tokens[name] = rest.split(";")[0]
                self.at = time.time()


def client():
    c = httpx.Client(base_url=API, timeout=60)
    s = Session(c)
    c.event_hooks = {"request": [s.request], "response": [s.take]}
    return c


def mail_token(email, path):
    """The token from the newest email to `email` whose link goes to `path`."""
    for _ in range(60):
        found = httpx.get(
            f"{MAIL}/api/v1/search", params={"query": f"to:{email}"}
        ).json()
        for m in found.get("messages", []):
            body = httpx.get(f"{MAIL}/api/v1/message/{m['ID']}").json()
            hit = re.search(
                re.escape(path) + r"[^\s\"'<>]*[?&]token=([^\s\"'<>&]+)",
                body.get("Text", "") + body.get("HTML", ""),
            )
            if hit:
                return hit.group(1)
        time.sleep(1)
    sys.exit(f"FAIL no email to {email} linking {path}")


def user(name):
    """A registered, verified, signed-in user."""
    email = f"{name}.{TAG}@example.org"
    c = client()
    ok(
        c.post(
            "/auth/register",
            json={
                "email": email,
                "password": PW,
                "full_name": name.title() + " Person",
            },
        ),
        201,
    )
    token = mail_token(email, "/verify-email")
    ok(c.post("/auth/verify-email", json={"token": token}))
    ok(c.post("/auth/login", json={"email": email, "password": PW}))
    c.email = email
    return c


def wait(c, url, done, what, tries=90):
    for _ in range(tries):
        body = ok(c.get(url))
        if done(body):
            return body
        time.sleep(1)
    sys.exit(f"FAIL waiting for {what}: {json.dumps(body)[:800]}")


def refused(r, reason=None):
    if r.status_code != 403:
        sys.exit(
            f"FAIL expected a 403 refusal from {r.request.url}, got {r.status_code}: {r.text[:500]}"
        )
    got = r.json()["detail"].get("reason")
    print(f"   refused: {got}")
    if reason:
        assert got == reason, (got, reason)
    return got


def main():
    print(f"M2 exit run, AI {MODE}, tag {TAG}")
    time.sleep(61)  # an earlier attempt's auth calls still count against the limit
    admin = client()
    ok(
        admin.post(
            "/auth/login",
            json={"email": "admin@example.org", "password": "M2-exit-admin!"},
        )
    )

    step("1. A journal, its manager and staff")
    manager, eic, editor, author = (
        user(n) for n in ("manager", "eic", "editor", "author")
    )
    j = ok(
        admin.post(
            "/journals",
            json={"name": "Journal of Soil Studies", "manager_email": manager.email},
        ),
        201,
    )
    jid = j["id"]
    ok(
        manager.patch(
            f"/journals/{jid}/settings",
            json={
                "short_name": f"soil{TAG}",
                "publisher": "Soil Society",
                "contact_email": "office@example.org",
                "issn_online": "2049-3630",
                "primary_language": "en",
                "other_languages": ["id"],
                "default_license": "CC-BY-4.0",
                "blind_mode": "DOUBLE_BLIND",
                "review_days": 21,
                "open_for_submissions": True,
                "ai_enabled": AI,
                **(
                    {
                        "allowed_assistants": [
                            "SUBMISSION_CHECK",
                            "REVIEW_ASSISTANT",
                            "ABSTRACT_TRANSLATION",
                        ],
                        "allowed_providers": ["openai"],
                    }
                    if AI
                    else {}
                ),
            },
        )
    )
    short = f"soil{TAG}"
    for c, role in ((eic, "EDITOR_IN_CHIEF"), (editor, "ASSOCIATE_EDITOR")):
        ok(
            manager.post(
                f"/journals/{jid}/members", json={"email": c.email, "role": role}
            ),
            201,
        )
    print(f"   journal {short} ({jid})")

    step("2. The author submits")
    mid = ok(author.post(f"/journals/{jid}/manuscripts"), 201)["id"]
    for comp, data, name in (
        (
            "MANUSCRIPT",
            pdf("By Author Person. Soil carbon methods and results."),
            "paper.pdf",
        ),
        ("BLINDED_MANUSCRIPT", pdf("Soil carbon methods and results."), "blinded.pdf"),
        ("TITLE_PAGE", pdf("Author Person"), "title.pdf"),
    ):
        ok(
            author.post(
                f"/manuscripts/{mid}/files",
                data={"stage": "SUBMISSION", "component": comp},
                files={"file": (name, data, "application/pdf")},
            ),
            201,
        )
    r = author.post(f"/manuscripts/{mid}/extract")
    print(
        f"   metadata extraction: {r.status_code} {r.json().get('detail', {}).get('reason', '') if r.status_code == 403 else ''}"
    )
    ok(
        author.put(
            f"/manuscripts/{mid}/texts/en",
            json={
                "title": "Soil carbon under winter cover crops",
                "abstract": "We measured soil carbon over three winters.",
                "keywords": ["soil", "carbon"],
            },
        )
    )
    ok(
        author.put(
            f"/manuscripts/{mid}/references",
            json={
                "references": [
                    "Smith, J. (2020). Cover crops and soil. Soil Journal, 4(2), 1-10."
                ]
            },
        )
    )
    ok(
        author.put(
            f"/manuscripts/{mid}/declarations",
            json={
                "declarations": {"ai_use": {"used": False}, "conflicts": {"none": True}}
            },
        )
    )
    sub = ok(author.post(f"/manuscripts/{mid}/submit", json={"license_agreed": True}))
    print(f"   submitted version {sub['version_number']}")

    step("3. Desk review and a round")
    ok(
        eic.post(
            f"/manuscripts/{mid}/editors",
            json={"user_id": ok(editor.get("/auth/me"))["id"]},
        ),
        201,
    )
    r = editor.post(f"/manuscripts/{mid}/submission-check")
    print(
        f"   submission check: {r.status_code} {refused(r) if r.status_code == 403 else ''}"
    )
    rnd = ok(editor.post(f"/manuscripts/{mid}/rounds"), 201)
    copy_id = rnd["review_copy_file_id"]
    files = wait(
        editor,
        f"/manuscripts/{mid}/files",
        lambda fs: any(
            f["id"] == copy_id and f.get("anon_status") not in (None, "PENDING")
            for f in (fs if isinstance(fs, list) else fs.get("items", []))
        ),
        "the review copy scan",
    )
    copy = next(
        f
        for f in (files if isinstance(files, list) else files["items"])
        if f["id"] == copy_id
    )
    print(f"   review copy: {copy.get('anon_status')}")
    ok(editor.post(f"/files/{copy_id}/confirm-review-copy", json={}))
    rev_email = f"reviewer.{TAG}@example.org"
    ok(
        editor.post(
            f"/manuscripts/{mid}/rounds/1/invitations",
            json={
                "email": rev_email,
                "name": "Rita Reviewer",
                "message": "Please review.",
            },
        ),
        201,
    )

    step("4. The reviewer, from the emailed invitation")
    token = mail_token(rev_email, "/review-invitation")
    reviewer = client()
    peek = ok(reviewer.post("/review-invitations/peek", json={"token": token}))
    assert "Author Person" not in json.dumps(peek), "author identity in the invitation"
    ok(
        reviewer.post(
            "/review-invitations/register",
            json={"token": token, "full_name": "Rita Reviewer", "password": PW},
        ),
        201,
    )
    ok(reviewer.post("/auth/login", json={"email": rev_email, "password": PW}))
    [row] = ok(reviewer.get("/reviews/assignments"))
    aid = row["id"]
    portal = ok(reviewer.get(f"/reviews/assignments/{aid}"))
    assert "Author Person" not in json.dumps(portal), "author identity in the portal"
    r = reviewer.post(f"/reviews/assignments/{aid}/assistant")
    print(
        f"   review assistant: {r.status_code} {refused(r) if r.status_code == 403 else ''}"
    )
    ok(
        reviewer.put(
            f"/reviews/assignments/{aid}/review",
            json={
                "recommendation": "ACCEPT",
                "comments_to_author": "Clear and sound.",
                "confidential_comments": "None.",
                "answers": {},
            },
        )
    )
    ok(reviewer.post(f"/reviews/assignments/{aid}/submit"))

    step("5. Accepted")
    ok(editor.post(f"/manuscripts/{mid}/rounds/1/close", json={}))
    draft = ok(eic.post(f"/manuscripts/{mid}/decisions", json={"type": "ACCEPT"}), 201)
    url = f"/manuscripts/{mid}/decisions/{draft['id']}"
    r = eic.post(f"{url}/ai-draft")
    print(
        f"   decision-letter draft: {r.status_code} {refused(r) if r.status_code == 403 else ''}"
    )
    sent = ok(eic.post(f"{url}/send"))
    print(f"   decision {sent['status']}")

    step("6. Copyedit, galley, proof, sign-off")
    p = f"/manuscripts/{mid}/production"
    ok(
        editor.post(
            f"{p}/copyedit-rounds",
            data={"note": "Edits to the methods"},
            files={
                "file": ("copyedit.pdf", pdf("Copyedited text."), "application/pdf")
            },
        ),
        201,
    )
    ok(author.post(f"{p}/copyedit-rounds/1/approve"))
    ok(
        editor.post(
            f"{p}/galleys",
            files={
                "file": (
                    "galley.pdf",
                    pdf(
                        "Soil carbon under winter cover crops. Full text.",
                        "Soil carbon",
                    ),
                    "application/pdf",
                )
            },
        ),
        201,
    )
    proof = ok(editor.post(f"{p}/proofs"), 201)
    ok(author.post(f"{p}/proofs/{proof['id']}/approve"))
    ok(editor.post(f"{p}/proofs/{proof['id']}/sign-off"))
    print(f"   production: {ok(editor.get(p)).get('state') or 'signed off'}")

    step("7. Indexing settings, an issue, published")
    ok(
        manager.put(
            f"/journals/{jid}/indexing-settings",
            json={
                "doi_prefix": "10.5555",
                "crossref_depositor_name": "Soil Society",
                "crossref_depositor_email": "office@example.org",
                "crossref_auto_deposit": True,
            },
        )
    )
    issue = ok(
        manager.post(
            f"/journals/{jid}/issues", json={"volume": 1, "number": "1", "year": 2026}
        ),
        201,
    )["id"]
    art = ok(
        manager.post(f"/issues/{issue}/articles", json={"manuscript_id": mid}), 201
    )["id"]
    r = manager.post(f"/articles/{art}/translations", json={"language": "id"})
    print(
        f"   abstract translation: {r.status_code} {refused(r) if r.status_code == 403 else ''}"
    )
    check = ok(manager.get(f"/issues/{issue}/publish-check"))
    if not check["ready"]:
        sys.exit(f"FAIL publish check: {json.dumps(check)}")
    ok(manager.post(f"/issues/{issue}/publish"))
    article = ok(manager.get(f"/articles/{art}"))
    print(f"   published: {article.get('status')} doi={article.get('doi')}")
    json.dump(
        {
            "jid": jid,
            "short": short,
            "art": art,
            "issue": issue,
            "mid": mid,
            "tag": TAG,
        },
        open(OUT / f"state-{MODE}.json", "w"),
    )

    step("8. Public: API, article page tags, PDF, JATS")
    ok(httpx.get(f"{API}/public/journals/{short}/articles/{art}"))  # signed out
    page = httpx.get(f"{WEB}/j/{short}/articles/{art}", timeout=60)
    assert page.status_code == 200, page.status_code
    tags = re.findall(
        r'<meta name="(citation_[a-z_]+|DC\.[A-Za-z.]+)" content="([^"]*)"', page.text
    )
    for k, v in tags:
        print(f"   {k} = {v}")
    names = {k for k, _ in tags}
    for need in (
        "citation_title",
        "citation_author",
        "citation_publication_date",
        "citation_journal_title",
        "citation_pdf_url",
        "citation_volume",
        "citation_issue",
        "citation_doi",
    ):
        print(f"   {'✓' if need in names else '✗ MISSING'} {need}")
    pdf_url = dict(tags).get("citation_pdf_url")
    if pdf_url:
        got = httpx.get(pdf_url, follow_redirects=True, timeout=60)
        print(
            f"   citation_pdf_url → {got.status_code} {got.headers.get('content-type')} {len(got.content)} bytes"
        )
    jats = httpx.get(f"{API}/public/journals/{short}/articles/{art}/jats.xml")
    print(f"   JATS: {jats.status_code} {len(jats.content)} bytes")
    open(OUT / f"jats-{MODE}.xml", "wb").write(jats.content)

    step("9. OAI-PMH")
    for verb in (
        "Identify",
        "ListMetadataFormats",
        "ListSets",
        "ListRecords&metadataPrefix=oai_dc",
        "ListRecords&metadataPrefix=jats",
        "ListIdentifiers&metadataPrefix=oai_dc",
    ):
        r = httpx.get(f"{API}/oai?verb={verb}")
        err = re.search(r"<error code=\"([^\"]+)\"", r.text)
        print(
            f"   {verb}: {r.status_code} {len(r.content)} bytes {'error ' + err.group(1) if err else ''}"
        )
        open(
            OUT
            / f"oai-{MODE}-{verb.split('&')[0]}{'-' + verb.split('=')[-1] if '=' in verb else ''}.xml",
            "w",
        ).write(r.text)
    ident = re.search(
        r"<identifier>([^<]+)</identifier>",
        httpx.get(f"{API}/oai?verb=ListIdentifiers&metadataPrefix=oai_dc").text,
    )
    if ident:
        r = httpx.get(
            f"{API}/oai",
            params={
                "verb": "GetRecord",
                "metadataPrefix": "oai_dc",
                "identifier": ident.group(1),
            },
        )
        print(f"   GetRecord {ident.group(1)}: {r.status_code}")
        open(OUT / f"oai-{MODE}-GetRecord.xml", "w").write(r.text)

    step("10. DOI deposit to Crossref's test system")
    deps = wait(
        manager,
        f"/articles/{art}/deposits",
        lambda d: bool(
            d if isinstance(d, list) else d.get("items") or d.get("deposits")
        ),
        "a deposit attempt",
        tries=30,
    )
    print("   " + json.dumps(deps)[:900])

    step("done (OJS import is ojs.py)")
    print("\n".join(LOG))


if __name__ == "__main__":
    main()
