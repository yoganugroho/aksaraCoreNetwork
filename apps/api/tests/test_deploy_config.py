"""
Deployment config guards — parse the docker-compose files, no Docker needed.

Compose concatenates `ports` across -f files, so an override cannot
unpublish a port the base file publishes. These tests pin down that
production (base + prod files) publishes no infrastructure ports, that
prod Redis requires a password, that the manuscripts bucket is never
made public, that Postgres keeps its data in the volume, and that every
image is pinned to a version.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
INFRA_SERVICES = ("postgres", "redis", "seaweedfs")


def _load(name: str) -> dict:
    return yaml.safe_load((REPO_ROOT / name).read_text())["services"]


@pytest.fixture(scope="module")
def base():
    return _load("docker-compose.yml")


@pytest.fixture(scope="module")
def prod():
    return _load("docker-compose.prod.yml")


@pytest.fixture(scope="module")
def dev_override():
    return _load("docker-compose.override.yml")


def test_prod_file_stands_alone(base, prod):
    """Dokploy runs one compose file (Compose Path = ./docker-compose.prod.yml),
    so every base service must come into the prod file through `extends`."""
    for name in base:
        assert prod[name].get("extends") == {
            "file": "docker-compose.yml",
            "service": name,
        }, name
    top = yaml.safe_load((REPO_ROOT / "docker-compose.prod.yml").read_text())
    assert set(top["volumes"]) == set(
        yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())["volumes"]
    )


def test_prod_postgres_credentials_come_from_the_env(prod):
    """docker-compose.yml hard-codes the dev password. A deploy that loaded only
    that file created its volume with it, and Postgres keeps a volume's first
    password forever, so a later prod deploy failed with InvalidPasswordError."""
    env = prod["postgres"]["environment"]
    for key in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"):
        assert env[key] == "${%s}" % key, key


@pytest.mark.parametrize("service", INFRA_SERVICES)
def test_production_publishes_no_infra_ports(base, prod, service):
    published = base.get(service, {}).get("ports", []) + prod.get(service, {}).get(
        "ports", []
    )
    assert (
        published == []
    ), f"{service} would be reachable from the internet: {published}"


@pytest.mark.parametrize("service", INFRA_SERVICES)
def test_dev_ports_bind_to_localhost_only(dev_override, service):
    for port in dev_override[service]["ports"]:
        assert str(port).startswith("127.0.0.1:"), port


def test_prod_redis_requires_password(prod):
    redis = prod["redis"]
    assert "--requirepass" in " ".join(redis["command"])
    assert ":?" in redis["environment"]["REDIS_PASSWORD"]  # fail fast if unset


def test_infra_has_no_fixed_container_names(base):
    """Dev and Dokploy run on the same Docker host. A fixed `container_name`
    is global to the host, so the second stack to start fails with "container
    name already in use". Without it Compose prefixes the project name."""
    fixed = {n: s["container_name"] for n, s in base.items() if "container_name" in s}
    assert fixed == {}, fixed


def test_images_are_pinned_to_a_version(base):
    """MinIO's `:latest` images vanished from the registries and broke a
    deploy. A pinned tag can't change or disappear without a visible diff."""
    for name, svc in base.items():
        image = svc.get("image")
        if image:
            assert ":" in image.rsplit("/", 1)[-1], f"{name}: {image} has no tag"
            assert not image.endswith(":latest"), f"{name}: {image}"


def test_storage_enforces_credentials(base, prod):
    """SeaweedFS serves its S3 API to everyone when no identity is configured,
    so the gateway must always start with credentials, and production must
    refuse to start without them."""
    env = base["seaweedfs"]["environment"]
    assert env["AWS_ACCESS_KEY_ID"] and env["AWS_SECRET_ACCESS_KEY"]
    prod_env = prod["seaweedfs"]["environment"]
    assert ":?" in prod_env["AWS_ACCESS_KEY_ID"]
    assert ":?" in prod_env["AWS_SECRET_ACCESS_KEY"]


def test_manuscripts_bucket_is_never_public(base):
    init = base["seaweedfs_init"]
    text = (
        " ".join(init["entrypoint"])
        if isinstance(init["entrypoint"], list)
        else init["entrypoint"]
    )
    assert "s3.bucket.create -name manuscripts" in text
    for public in ("anonymous", "public", "-acl"):
        assert public not in text, public


def test_storage_init_needs_no_credentials(base, prod):
    """The bucket is made through the master's shell, not the S3 API, so the
    init job holds no secret."""
    assert "environment" not in base["seaweedfs_init"]
    assert "environment" not in prod.get("seaweedfs_init", {})


def test_storage_credentials_match_the_api(prod):
    """One pair of variables feeds both the storage server and the API."""
    seaweed = prod["seaweedfs"]["environment"]
    api = prod["api"]["environment"]
    assert "STORAGE_ACCESS_KEY" in seaweed["AWS_ACCESS_KEY_ID"]
    assert "STORAGE_SECRET_KEY" in seaweed["AWS_SECRET_ACCESS_KEY"]
    assert api["STORAGE_ACCESS_KEY"] == "${STORAGE_ACCESS_KEY}"
    assert api["STORAGE_SECRET_KEY"] == "${STORAGE_SECRET_KEY}"


def test_tunnel_reaches_web_and_api_by_container_name(prod):
    """cloudflared sits on dokploy-network and dials http://aksara_web:3000
    and http://aksara_api:8000. Those names live in Cloudflare's dashboard,
    so renaming a container breaks the tunnel without any error here."""
    assert prod["web"]["container_name"] == "${STACK_NAME:-aksara}_web"
    assert prod["api"]["container_name"] == "${STACK_NAME:-aksara}_api"
    for svc in ("web", "api"):
        assert "dokploy-network" in prod[svc]["networks"], svc


def test_stack_name_separates_two_deploys_on_one_host(prod):
    """A second stack needs its own container names and its own internal
    network: on a shared one, "postgres" could be the other site's database."""
    top = yaml.safe_load((REPO_ROOT / "docker-compose.prod.yml").read_text())
    assert top["networks"]["default"]["name"] == "${STACK_NAME:-aksara}_default"
    url = prod["web"]["environment"]["API_INTERNAL_URL"]
    assert url == "http://${STACK_NAME:-aksara}_api:8000"


def test_no_traefik_labels_behind_the_tunnel(prod):
    """Cloudflare ends TLS, and a router with a certresolver only matches
    HTTPS, so Traefik labels would never see the tunnel's plain-HTTP traffic."""
    for svc in ("web", "api"):
        labels = prod[svc].get("labels") or []
        assert [l for l in labels if "traefik" in l] == [], svc


def test_web_calls_the_api_on_its_own_hostname(prod):
    """api.<DOMAIN> would be two levels below the zone, which Cloudflare's
    free certificate doesn't cover, so the API gets a separate hostname."""
    arg = prod["web"]["build"]["args"]["NEXT_PUBLIC_API_URL"]
    assert arg.startswith("https://${API_DOMAIN:?")


def test_api_allows_the_web_origin(prod):
    """CORS defaults to http://localhost:3000, which blocks the real site."""
    raw = prod["api"]["environment"]["CORS_ORIGINS"]
    assert "${DOMAIN:?" in raw
    resolved = raw.replace("${DOMAIN:?DOMAIN must be set}", "example.org")
    assert json.loads(resolved) == ["https://example.org"]


def test_web_api_url_is_a_build_arg(prod):
    """NEXT_PUBLIC_* is inlined by `next build`; a runtime env var is ignored."""
    web = prod["web"]
    assert web["build"]["args"]["NEXT_PUBLIC_API_URL"].startswith("https://")
    assert "NEXT_PUBLIC_API_URL" not in (web.get("environment") or {})


def test_web_dockerfile_bakes_api_url_before_build():
    lines = [
        line.strip()
        for line in (REPO_ROOT / "apps/web/Dockerfile").read_text().splitlines()
    ]
    build = lines.index("RUN pnpm run build")
    arg = lines.index("ARG NEXT_PUBLIC_API_URL")
    env = lines.index("ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL")
    assert arg < env < build


def test_postgres_data_lives_in_the_volume(base):
    """Postgres 18+ images keep PGDATA under /var/lib/postgresql/<major>/,
    so the volume must mount the parent. Mounting the old .../data path
    would leave the real data in the container and lose it on recreate."""
    image = base["postgres"]["image"]
    assert image.startswith("pgvector/pgvector:") and "pg18" in image, image
    assert "postgres_data:/var/lib/postgresql" in base["postgres"]["volumes"]


# ── Email and the worker (SPEC-notifications R4, task B7) ────────────────


def test_mailpit_is_dev_only(base, prod, dev_override):
    """Mailpit catches every email, so it must never run in production, which
    loads the base and prod files but not the override."""
    assert "mailpit" not in base and "mailpit" not in prod
    mailpit = dev_override["mailpit"]
    image = mailpit["image"]
    assert image.startswith("axllent/mailpit:v") and not image.endswith(":latest")
    assert sorted(mailpit["ports"]) == ["127.0.0.1:1025:1025", "127.0.0.1:8025:8025"]


def _routed_queues() -> set[str]:
    """Every queue a task is routed to; a worker that skips one never runs
    those tasks."""
    from app.workers.celery_app import celery_app

    return {r["queue"] for r in celery_app.conf.task_routes.values()}


def test_prod_has_a_worker_on_all_queues(prod):
    worker = prod["worker"]
    assert worker["build"] == prod["api"]["build"]
    command = worker["command"]
    assert command[:4] == ["celery", "-A", "app.workers.celery_app", "worker"]
    queues = command[command.index("-Q") + 1].split(",")
    assert set(queues) == _routed_queues()
    assert {"migrate", "redis"} <= set(
        worker["depends_on"]
    )  # migrate waits for postgres
    assert "container_name" not in worker


def test_a_deploy_lets_the_worker_finish_its_job(prod):
    """Docker kills a container 10 seconds after asking it to stop. A killed
    worker's jobs, retries it holds included, start again hours later."""
    assert prod["worker"]["stop_grace_period"] == "10m"


def test_every_task_goes_to_a_queue_the_worker_reads():
    """A task module without a route falls to Celery's default queue, which
    no worker listens on, so its tasks would wait forever."""
    from app.workers.celery_app import celery_app

    celery_app.loader.import_default_modules()
    route = celery_app.amqp.router.route
    unread = {
        name
        for name in celery_app.tasks
        if name.startswith("app.") and route({}, name)["queue"].name not in _routed_queues()
    }
    assert unread == set()


def test_worker_and_api_share_one_environment(prod):
    """The worker reads the same settings: DB, storage, AI keys and SMTP."""
    assert prod["worker"]["environment"] == prod["api"]["environment"]


def test_prod_env_has_sync_db_url_and_smtp(prod):
    env = prod["api"]["environment"]
    # Celery tasks use the sync driver; without it the worker can't reach the DB.
    assert env["DATABASE_URL_SYNC"].startswith("${DATABASE_URL_SYNC:?")
    for key in (
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_SECURITY",
        "MAIL_FROM",
        "MAIL_FROM_NAME",
    ):
        assert key in env, key
    assert env["PUBLIC_WEB_URL"] == "https://${DOMAIN:?DOMAIN must be set}"


def test_prod_env_has_orcid_settings(prod):
    """ORCID sign-in (identity I5): off unless enabled; production ORCID by
    default; the callback is on the API's own hostname."""
    env = prod["api"]["environment"]
    assert env["FEATURE_ORCID_AUTH"] == "${FEATURE_ORCID_AUTH:-false}"
    assert env["ORCID_CLIENT_ID"] == "${ORCID_CLIENT_ID:-}"
    assert env["ORCID_CLIENT_SECRET"] == "${ORCID_CLIENT_SECRET:-}"
    assert env["ORCID_BASE_URL"] == "${ORCID_BASE_URL:-https://orcid.org}"
    assert env["ORCID_REDIRECT_URI"] == (
        "https://${API_DOMAIN:?API_DOMAIN must be set}/auth/orcid/callback"
    )


def test_dev_worker_listens_on_all_queues():
    makefile = (REPO_ROOT / "Makefile").read_text()
    (line,) = [l for l in makefile.splitlines() if "celery" in l and " worker " in l]
    queues = line.split(" -Q ", 1)[1].split()[0].split(",")
    assert set(queues) == _routed_queues()


# ── Celery beat (SPEC-events R5, task E4) ─────────────────────────────────


def test_prod_has_a_beat_service(prod):
    beat = prod["beat"]
    assert beat["build"] == prod["api"]["build"]
    assert beat["command"][:4] == ["celery", "-A", "app.workers.beat", "beat"]
    # The image runs as a non-root user that can't write to /app.
    assert any(arg.startswith("--schedule=/tmp/") for arg in beat["command"])
    assert beat["environment"] == prod["api"]["environment"]
    assert "ports" not in beat and "container_name" not in beat
    assert {"migrate", "redis"} <= set(beat["depends_on"])  # migrate waits for postgres


def test_dev_beat_target():
    makefile = (REPO_ROOT / "Makefile").read_text()
    assert "dev-beat:" in makefile
    (line,) = [l for l in makefile.splitlines() if "celery" in l and " beat" in l]
    assert "-A app.workers.beat beat" in line


def test_beat_keeps_every_schedule_without_loading_the_tasks():
    """app.workers.beat changes the shared app, so it runs in its own process."""
    code = """
import json
from celery.beat import Scheduler
from app.workers.beat import celery_app as app
app.loader.init_worker()
app.finalize()
schedule = Scheduler(app=app).schedule
queue = lambda task: app.amqp.router.route({}, task)["queue"].name
print(json.dumps({
    "schedule": {name: queue(e.task) for name, e in schedule.items()},
    "tasks": [t for t in app.tasks if t.startswith("app.")],
}))
"""
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT / "apps" / "api",
        capture_output=True,
        text=True,
        check=True,
    )
    found = json.loads(run.stdout.splitlines()[-1])
    assert found["tasks"] == []

    from app.workers.celery_app import celery_app

    route = celery_app.amqp.router.route
    assert found["schedule"].items() >= {
        (name, route({}, entry["task"])["queue"].name)
        for name, entry in celery_app.conf.beat_schedule.items()
    }


def test_selfhost_guide_mentions_beat():
    guide = (REPO_ROOT / "docs" / "self-hosting.md").read_text()
    assert "beat" in guide


# ── Self-hosting without Dokploy (roadmap v2 task M0-6) ──────────────────


@pytest.fixture(scope="module")
def selfhost():
    return yaml.safe_load((REPO_ROOT / "docker-compose.selfhost.yml").read_text())


def test_selfhost_caddy_is_the_only_published_service(selfhost):
    published = {
        n: s["ports"] for n, s in selfhost["services"].items() if s.get("ports")
    }
    assert list(published) == ["caddy"], published
    assert {"80:80", "443:443"} <= set(published["caddy"])


def test_selfhost_caddy_image_is_pinned(selfhost):
    image = selfhost["services"]["caddy"]["image"]
    assert image.startswith("caddy:") and not image.endswith(":latest"), image


def test_selfhost_needs_no_dokploy_network(selfhost):
    """docker-compose.prod.yml attaches the app to an external
    dokploy-network, which doesn't exist on a plain VM."""
    assert selfhost["networks"]["dokploy-network"]["external"] is False


def test_selfhost_caddy_routes_the_three_hostnames(selfhost):
    env = selfhost["services"]["caddy"]["environment"]
    for name in ("DOMAIN", "API_DOMAIN", "STORAGE_DOMAIN"):
        assert ":?" in env[name], name  # fail fast if unset
    caddyfile = (REPO_ROOT / "docker/Caddyfile").read_text()
    blocks = dict(
        zip(
            ("{$DOMAIN}", "{$API_DOMAIN}", "{$STORAGE_DOMAIN}"),
            ("web:3000", "api:8000", "seaweedfs:8333"),
            strict=True,
        )
    )
    for site, upstream in blocks.items():
        body = caddyfile.split(site + " {", 1)[1].split("}", 1)[0]
        assert f"reverse_proxy {upstream}" in body, site


def test_selfhost_containers_reach_storage_by_its_public_name(selfhost):
    """STORAGE_ENDPOINT is the public https URL, because presigned links are
    opened by the browser. The API and worker use the same URL, so the name
    must resolve to Caddy inside the Docker network too."""
    aliases = selfhost["services"]["caddy"]["networks"]["default"]["aliases"]
    assert any("STORAGE_DOMAIN" in a for a in aliases), aliases


def test_containers_can_reach_each_other_without_the_public_address(prod):
    """Server-side pages and file reads stay inside the Docker network."""
    api, storage = prod["api"], prod["seaweedfs"]
    host = prod["web"]["environment"]["API_INTERNAL_URL"]
    assert host == f"http://{api['container_name']}:8000"
    # Optional: with external S3 storage it stays empty
    assert api["environment"]["STORAGE_INTERNAL_ENDPOINT"] == (
        "${STORAGE_INTERNAL_ENDPOINT:-}"
    )
    assert "aksara-storage" in storage["networks"]["default"]["aliases"]


def test_feature_and_indexing_settings_reach_the_containers(prod):
    """A deployer turns these on in the Environment tab or .env; the
    containers only see them if the compose file passes them, with the same
    defaults as app/core/config.py (Crossref stays on its test system)."""
    env = prod["api"]["environment"]
    expected = {
        "FEATURE_AI_REVIEWER": "${FEATURE_AI_REVIEWER:-true}",
        "FEATURE_JATS_EXPORT": "${FEATURE_JATS_EXPORT:-false}",
        "FEATURE_DOI_REGISTRATION": "${FEATURE_DOI_REGISTRATION:-false}",
        "FEATURE_OAI_PMH": "${FEATURE_OAI_PMH:-true}",
        "FEATURE_OJS_IMPORTER": "${FEATURE_OJS_IMPORTER:-false}",
        "OAI_REPOSITORY_NAME": "${OAI_REPOSITORY_NAME:-Aksara Core Network}",
        "OAI_ADMIN_EMAIL": "${OAI_ADMIN_EMAIL:-}",
        "CROSSREF_BASE_URL": "${CROSSREF_BASE_URL:-https://test.crossref.org}",
        "DOAJ_BASE_URL": "${DOAJ_BASE_URL:-https://doaj.org}",
    }
    for key, value in expected.items():
        assert env.get(key) == value, key
    assert prod["worker"]["environment"] == env


def test_local_llm_settings_reach_the_containers(prod):
    """The containers only see what the compose file passes; .env alone
    doesn't turn on a local model."""
    env = prod["api"]["environment"]
    assert env["FEATURE_LOCAL_LLM"] == "${FEATURE_LOCAL_LLM:-false}"
    assert env["AI_BASE_URL_ALLOWLIST"] == "${AI_BASE_URL_ALLOWLIST:-[]}"
    assert prod["worker"]["environment"] == env


def test_demo_mode_reaches_the_containers_off_by_default(prod):
    """Demo mode (docs/design/demo-mode.md §7.1) is off unless the deployer
    turns it on, and the worker and beat (the nightly reset) see the same."""
    env = prod["api"]["environment"]
    assert env["FEATURE_DEMO_MODE"] == "${FEATURE_DEMO_MODE:-false}"
    assert env["DEMO_AUTO_RESET"] == "${DEMO_AUTO_RESET:-false}"
    for name in ("DEMO_ARN_BASE_URL", "DEMO_ARN_KEY", "DEMO_ARN_WEBHOOK_SECRET"):
        assert env[name] == f"${{{name}:-}}"
    assert prod["worker"]["environment"] == env
    assert prod["beat"]["environment"] == env


def test_migrate_adds_languages_and_seeds_the_demo_after_migrating(prod):
    """Both follow the migrations, in the same one-shot container, so the API
    starts on a ready database. The languages come first: only a database without
    users gets them. seed_demo is a no-op with the flag off."""
    assert prod["migrate"]["command"] == [
        "sh",
        "-c",
        "python -m alembic upgrade head"
        " && python -m app.cli.language_pack install-bundled"
        " && python -m app.cli.seed_demo",
    ]
    assert prod["migrate"]["environment"] == prod["api"]["environment"]
