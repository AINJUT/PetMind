# PetMind P0 Blockers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Complete the non-model P0 engineering blockers so PetMind can safely dispatch analyses to an external model provider, migrate existing data, audit consent, delete stored media, enforce shared limits, and expose operational readiness.

**Architecture:** FastAPI writes analyses and cleanup work to PostgreSQL; workers claim leased jobs and perform external side effects. Provider contracts are versioned and callbacks are HMAC authenticated and replay safe. Alembic owns schema changes, Redis owns shared rate limits, and object deletion is eventually consistent.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, Redis 7, MinIO/S3, pytest, Docker Compose, native browser JavaScript.

**Spec:** docs/superpowers/specs/2026-09-25-p0-blockers-design.md

## Global Constraints

- Do not implement face detection, quality detection, Landmark, FGS, pain prediction, medical thresholds, calibration, or clinical validation.
- Development simulation must not inspect image content and must persist simulated=true.
- Production configuration must reject the demo provider and all default secrets.
- Public user API paths remain compatible.
- PostgreSQL is the deployment database; SQLite remains available for unit tests.
- Provider and storage secrets must never appear in API responses, logs, or browser code.
- Every behavior change follows red-green-refactor.

## Review Focus

- A validly signed callback with a reused delivery ID and changed body must return 409, covered by Task 3.
- A Worker crash after Provider acceptance but before local commit must recover without duplicate terminal results, covered by Task 4.
- Deleting an account while object storage is unavailable must preserve cleanup jobs after business rows disappear, covered by Task 6.
- Redis loss must reject mutations while leaving authenticated reads available, covered by Task 7.
- Upgrading a database created by commit c53efdf must preserve users, cats, media and analyses, covered by Task 1.

---

### Task 1: Replace create_all with Alembic migrations

**Files:**
- Create: alembic.ini
- Create: backend/migrations/env.py
- Create: backend/migrations/script.py.mako
- Create: backend/migrations/versions/0001_baseline.py
- Create: backend/migrations/versions/0002_p0_blockers.py
- Create: backend/tests/test_migrations.py
- Modify: backend/requirements.txt
- Modify: backend/petmind/main.py
- Modify: backend/petmind/worker.py
- Modify: backend/Dockerfile
- Modify: docker-compose.yml

**Interfaces:**
- Consumes: SQLAlchemy Base metadata from backend/petmind/database.py.
- Produces: alembic upgrade head as the only schema creation and upgrade command.

- [ ] **Step 1: Write migration tests**

Create tests that run Alembic against a temporary SQLite URL and assert:

    def test_empty_database_upgrades_to_head(tmp_path):
        upgrade_database(tmp_path / "empty.db", "head")
        assert required_tables() <= inspected_tables()

    def test_baseline_database_preserves_rows_when_upgraded(tmp_path):
        upgrade_database(path, "0001")
        seed_baseline_user_cat_media_analysis(path)
        upgrade_database(path, "head")
        assert seeded_ids(path) == expected_ids

    def test_downgrade_and_reupgrade(tmp_path):
        upgrade_database(path, "head")
        downgrade_database(path, "0001")
        upgrade_database(path, "head")
        assert current_revision(path) == head_revision()

- [ ] **Step 2: Run the migration tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_migrations.py -q

Expected: failure because Alembic configuration and revisions do not exist.

- [ ] **Step 3: Add Alembic and explicit revisions**

Add alembic==1.14.1. Configure env.py to read PETMIND_DATABASE_URL and import Base.metadata. Revision 0001 must reproduce the schema at commit c53efdf. Revision 0002 must add Provider metadata, consent, leased jobs, delivery records, cleanup jobs and worker heartbeat tables using explicit operations.

- [ ] **Step 4: Remove runtime schema creation**

Remove Base.metadata.create_all from API and Worker startup. Add a migration service to Docker Compose:

    migrate:
      build: ./backend
      command: ["alembic", "-c", "/app/alembic.ini", "upgrade", "head"]

Make API and workers depend on successful migration completion.

- [ ] **Step 5: Verify migrations and existing API tests**

Run: cd backend && .venv/bin/pytest tests/test_migrations.py tests/test_api.py -q

Expected: all tests pass.

- [ ] **Step 6: Commit**

    git add alembic.ini backend/migrations backend/tests/test_migrations.py backend/requirements.txt backend/petmind/main.py backend/petmind/worker.py backend/Dockerfile docker-compose.yml
    git commit -m "feat: add versioned database migrations"

### Task 2: Finalize strict Provider contracts

**Files:**
- Modify: backend/petmind/schemas.py
- Modify: backend/petmind/models.py
- Modify: backend/petmind/storage.py
- Create: backend/petmind/provider_contracts.py
- Create: backend/tests/test_provider_contracts.py
- Modify: backend/tests/test_api.py

**Interfaces:**
- Produces: ProviderInputV1, ProviderResultV1, QualityChecksV1, FailureCode and create_media_download.
- Consumes: uploaded MediaAsset and Settings.

- [ ] **Step 1: Write strict contract tests**

Test exact quality fields, allowed failure codes, success requirements, low-quality rejection, unable result exclusion, failed result without quality score, and that local download descriptors contain a short-lived media token instead of X-Internal-Token.

    def test_success_requires_all_quality_checks_and_fgs():
        with pytest.raises(ValidationError):
            ProviderResultV1.model_validate(incomplete_success)

    def test_local_download_never_exposes_internal_token():
        descriptor = create_media_download(media)
        assert "X-Internal-Token" not in descriptor.headers
        assert descriptor.expires_at > utcnow()

- [ ] **Step 2: Run contract tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_provider_contracts.py -q

Expected: failures for missing strict models and global-token leakage.

- [ ] **Step 3: Implement contract module and signed download tokens**

Move Provider schemas to provider_contracts.py. Define QualityChecksV1 with all nine boolean fields and FailureCode as a string enum. Use HMAC media tokens containing media ID and expiry; validate them in the local media download endpoint.

- [ ] **Step 4: Return serializable validation errors**

Convert Pydantic errors with include_context=False:

    detail = exc.errors(include_context=False)
    raise HTTPException(status_code=422, detail=detail)

- [ ] **Step 5: Verify contract and API tests**

Run: cd backend && .venv/bin/pytest tests/test_provider_contracts.py tests/test_api.py -q

Expected: all tests pass, including the previous low-quality 422 test.

- [ ] **Step 6: Commit**

    git add backend/petmind/provider_contracts.py backend/petmind/schemas.py backend/petmind/models.py backend/petmind/storage.py backend/tests/test_provider_contracts.py backend/tests/test_api.py
    git commit -m "feat: freeze provider input and result contracts"

### Task 3: Secure and deduplicate Provider callbacks

**Files:**
- Create: backend/petmind/provider_auth.py
- Modify: backend/petmind/api.py
- Modify: backend/petmind/config.py
- Modify: backend/.env.example
- Modify: backend/tests/test_api.py
- Create: backend/tests/test_provider_auth.py

**Interfaces:**
- Produces: verify_provider_callback(provider_id, key_id, timestamp, delivery_id, raw_body, signature).
- Consumes: ProviderResultV1 and ProviderDelivery.

- [ ] **Step 1: Write callback security tests**

Cover valid signature, wrong signature, expired timestamp, unknown Key ID, wrong Provider, exact replay returning 200, modified replay returning 409, and a second delivery against a terminal analysis returning 409.

    def signed_headers(body, delivery="delivery-1", key_id="current"):
        signed = timestamp + "." + delivery + "." + body
        return {"X-Provider-Key-Id": key_id, "X-Provider-Signature": sign(signed)}

- [ ] **Step 2: Run security tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_provider_auth.py -q

Expected: failures because Key ID rotation and terminal-delivery rules are absent.

- [ ] **Step 3: Implement callback verifier**

Parse a JSON environment map of Provider ID to current and previous key records. Require all five headers. Remove X-Internal-Token callback support. Hash raw bodies and persist ProviderDelivery in the same transaction as the terminal result.

- [ ] **Step 4: Enforce idempotency order**

Check an existing delivery before terminal-state rejection. Return the existing analysis only when analysis ID and body digest match; otherwise return 409.

- [ ] **Step 5: Verify callback suite**

Run: cd backend && .venv/bin/pytest tests/test_provider_auth.py tests/test_api.py -q

Expected: all tests pass.

- [ ] **Step 6: Commit**

    git add backend/petmind/provider_auth.py backend/petmind/api.py backend/petmind/config.py backend/.env.example backend/tests/test_provider_auth.py backend/tests/test_api.py
    git commit -m "feat: authenticate and deduplicate provider callbacks"

### Task 4: Move Provider dispatch into a leased Worker

**Files:**
- Modify: backend/petmind/models.py
- Modify: backend/petmind/services.py
- Rewrite: backend/petmind/worker.py
- Modify: backend/petmind/ai/provider.py
- Create: backend/tests/test_worker.py
- Modify: backend/tests/test_api.py

**Interfaces:**
- Produces: claim_analysis_job, dispatch_claimed_job, recover_expired_leases and ProviderDispatchError(retryable, code).
- Consumes: get_analysis_provider and Provider input URL.

- [ ] **Step 1: Write state-machine tests**

Assert API creation performs no Provider call, only one of two sessions claims a task, accepted dispatch enters awaiting_provider, timeout and 5xx retry, 401 fails permanently, expired lease recovers, and retry exhaustion ends with retry_exhausted.

- [ ] **Step 2: Run Worker tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_worker.py -q

Expected: failure because dispatch still occurs in create_analysis and leases do not exist.

- [ ] **Step 3: Make API enqueue only**

create_analysis must persist queued state and selected Provider name without network access. demo_scenario remains development-only metadata and simulated=true is written only when the demo result is applied.

- [ ] **Step 4: Implement lease and dispatch**

Use PostgreSQL SELECT FOR UPDATE SKIP LOCKED. Set lease_owner to a Worker UUID and lease_expires_at before committing. Classify urllib HTTP errors: timeout, 429 and 5xx retry; 401, 403 and contract-invalid 4xx fail permanently.

- [ ] **Step 5: Add Worker heartbeat**

Upsert worker_heartbeats with worker_id, role, started_at, last_seen_at and metadata at least every ten seconds.

- [ ] **Step 6: Verify Worker and API suites**

Run: cd backend && .venv/bin/pytest tests/test_worker.py tests/test_api.py -q

Expected: all tests pass.

- [ ] **Step 7: Commit**

    git add backend/petmind/models.py backend/petmind/services.py backend/petmind/worker.py backend/petmind/ai/provider.py backend/tests/test_worker.py backend/tests/test_api.py
    git commit -m "feat: dispatch provider jobs through leased worker"

### Task 5: Persist single-analysis consent

**Files:**
- Modify: backend/petmind/models.py
- Modify: backend/petmind/schemas.py
- Modify: backend/petmind/services.py
- Modify: backend/petmind/api.py
- Modify: api-client.js
- Modify: app.js
- Create: backend/tests/test_analysis_consent.py

**Interfaces:**
- Produces: AnalysisConsent and require_active_analysis_consent.
- Consumes: MediaReserveIn fields consent_granted, policy_version and consent_source.

- [ ] **Step 1: Write consent tests**

Assert reservation without explicit consent returns 422, accepted consent is persisted with policy version, another user cannot reuse it, revoked consent blocks analysis, and training consent remains independent.

- [ ] **Step 2: Run consent tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_analysis_consent.py -q

Expected: failures because media reservations do not persist consent.

- [ ] **Step 3: Implement consent persistence and validation**

Create AnalysisConsent with purpose analysis, policy version P0-2026-09, source web, granted_at and nullable analysis_id. Attach the analysis ID only after ownership and active-consent checks pass.

- [ ] **Step 4: Update browser request**

Send consent_granted=true, policy_version=P0-2026-09 and consent_source=web in the media reservation request. Keep training consent separate.

- [ ] **Step 5: Verify backend and JavaScript**

Run: cd backend && .venv/bin/pytest tests/test_analysis_consent.py tests/test_api.py -q

Run: node --check app.js && node --check api-client.js

Expected: all commands pass.

- [ ] **Step 6: Commit**

    git add backend/petmind/models.py backend/petmind/schemas.py backend/petmind/services.py backend/petmind/api.py backend/tests/test_analysis_consent.py backend/tests/test_api.py api-client.js app.js
    git commit -m "feat: audit per-analysis media consent"

### Task 6: Make object deletion eventually consistent

**Files:**
- Create: backend/petmind/cleanup.py
- Create: backend/petmind/orphan_scan.py
- Modify: backend/petmind/models.py
- Modify: backend/petmind/api.py
- Modify: backend/petmind/storage.py
- Modify: docker-compose.yml
- Create: backend/tests/test_cleanup.py

**Interfaces:**
- Produces: enqueue_storage_deletions, process_next_deletion and scan_orphan_objects.
- Consumes: StorageProvider.delete and StorageProvider.list_keys.

- [ ] **Step 1: Write cleanup tests**

Cover account deletion, cat deletion, direct media deletion, storage outage retry, missing object success, dead-letter after maximum attempts, and orphan scan report-only behavior.

- [ ] **Step 2: Run cleanup tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_cleanup.py -q

Expected: failures because cascade deletion loses object keys.

- [ ] **Step 3: Enqueue before deleting rows**

Collect object keys and insert StorageDeletionJob rows in the same transaction as business deletion. The cleanup table must not have a foreign key to media rows.

- [ ] **Step 4: Implement Cleanup Worker and scanner**

Retry storage failures with exponential backoff. Treat not-found as success. Add a report-only command:

    python -m petmind.orphan_scan

- [ ] **Step 5: Verify cleanup tests**

Run: cd backend && .venv/bin/pytest tests/test_cleanup.py tests/test_api.py -q

Expected: all tests pass.

- [ ] **Step 6: Commit**

    git add backend/petmind/cleanup.py backend/petmind/orphan_scan.py backend/petmind/models.py backend/petmind/api.py backend/petmind/storage.py backend/tests/test_cleanup.py docker-compose.yml
    git commit -m "feat: guarantee eventual object deletion"

### Task 7: Replace in-memory rate limits with Redis

**Files:**
- Rewrite: backend/petmind/rate_limit.py
- Modify: backend/petmind/config.py
- Modify: backend/petmind/api.py
- Modify: backend/requirements.txt
- Modify: backend/.env.example
- Modify: docker-compose.yml
- Create: backend/tests/test_rate_limit.py

**Interfaces:**
- Produces: RedisRateLimiter.check(scope, identity, limit, window_seconds).
- Consumes: Redis URL and authenticated user or normalized login identity.

- [ ] **Step 1: Write distributed-limit tests**

Use fakeredis to assert two limiter instances share counts, Retry-After is present, login keys include normalized email, analysis keys use user ID, and Redis failure returns 503 for mutations.

- [ ] **Step 2: Run rate-limit tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_rate_limit.py -q

Expected: failure because current process memory is not shared.

- [ ] **Step 3: Implement atomic Redis limiter**

Use Redis INCR plus EXPIRE in one transaction or Lua script. Avoid storing raw email by hashing normalized identity. Add redis and fakeredis pinned dependencies.

- [ ] **Step 4: Wire route-specific identities**

Guest uses IP; register and login use IP plus email hash; analysis uses authenticated user ID; Provider callback uses Provider ID.

- [ ] **Step 5: Verify rate limits and API suite**

Run: cd backend && .venv/bin/pytest tests/test_rate_limit.py tests/test_api.py -q

Expected: all tests pass.

- [ ] **Step 6: Commit**

    git add backend/petmind/rate_limit.py backend/petmind/config.py backend/petmind/api.py backend/requirements.txt backend/.env.example backend/tests/test_rate_limit.py docker-compose.yml
    git commit -m "feat: enforce shared Redis rate limits"

### Task 8: Add readiness, worker status, structured logging and metrics

**Files:**
- Create: backend/petmind/observability.py
- Modify: backend/petmind/main.py
- Modify: backend/petmind/api.py
- Modify: backend/petmind/storage.py
- Modify: backend/requirements.txt
- Create: backend/tests/test_health.py

**Interfaces:**
- Produces: request_id_middleware, live response, ready response, worker status and Prometheus metrics.
- Consumes: database ping, Redis ping, storage health and WorkerHeartbeat.

- [ ] **Step 1: Write health and redaction tests**

Assert live succeeds without dependencies, ready fails with named dependency status, ready succeeds when all dependencies answer, worker endpoint requires internal authentication, and logs omit Authorization, signatures and presigned query strings.

- [ ] **Step 2: Run health tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_health.py -q

Expected: failures because only a fixed health response exists.

- [ ] **Step 3: Implement probes and request IDs**

Add live and ready routes, Worker status, X-Request-Id response header, JSON log formatter and redaction. Add prometheus-client and expose internal metrics using internal authentication.

- [ ] **Step 4: Verify health suite**

Run: cd backend && .venv/bin/pytest tests/test_health.py tests/test_api.py -q

Expected: all tests pass.

- [ ] **Step 5: Commit**

    git add backend/petmind/observability.py backend/petmind/main.py backend/petmind/api.py backend/petmind/storage.py backend/requirements.txt backend/tests/test_health.py
    git commit -m "feat: add readiness and operational telemetry"

### Task 9: Complete frontend states, integration tests and documentation

**Files:**
- Modify: app.js
- Modify: api-client.js
- Modify: README.md
- Modify: backend/README.md
- Modify: docker-compose.yml
- Create: backend/tests/test_http_provider.py
- Create: backend/tests/test_postgres_integration.py
- Create: tests/browser-flow.spec.js
- Create: package.json

**Interfaces:**
- Consumes: capabilities, consent reservation, analysis statuses and stable failure codes.
- Produces: production-safe browser flow and full-stack acceptance commands.

- [ ] **Step 1: Write integration and browser tests**

HTTP Provider test must run a local stub and verify dispatch, signed callback and replay. PostgreSQL test must verify two concurrent claims. Browser test must cover guest, cat, consent, upload, queue, result, feedback, history and account deletion.

- [ ] **Step 2: Run tests and verify red**

Run: cd backend && .venv/bin/pytest tests/test_http_provider.py tests/test_postgres_integration.py -q

Run: npm test

Expected: failures because full-stack fixtures and frontend status handling are incomplete.

- [ ] **Step 3: Implement frontend capability and status behavior**

Fetch capabilities during bootstrap. Show simulation controls only when environment=development and provider=contract-demo. Map queued, dispatching, awaiting_provider, failed and cancelled to clear UI states. Map stable unable codes to specific retake instructions.

- [ ] **Step 4: Add Compose integration profile**

Add Redis, migration, provider stub, cleanup Worker and health conditions. Move development secrets to an env file template and keep production validation strict.

- [ ] **Step 5: Run complete verification**

Run: cd backend && .venv/bin/pytest -q

Run: node --check app.js && node --check api-client.js

Run: docker compose config -q

Run: npm test

Run: git diff --check

Expected: every command passes.

- [ ] **Step 6: Update documentation**

Document migration, API and both workers, Redis, Provider signing, secret rotation, orphan scan, health checks, simulation boundary and exact verification commands.

- [ ] **Step 7: Commit**

    git add app.js api-client.js README.md backend/README.md docker-compose.yml backend/tests/test_http_provider.py backend/tests/test_postgres_integration.py tests/browser-flow.spec.js package.json
    git commit -m "feat: complete P0 production acceptance flow"

## Final verification and review

- [ ] Run the entire backend suite and retain output.
- [ ] Run JavaScript syntax checks and browser tests.
- [ ] Run Alembic empty, baseline and downgrade-upgrade checks.
- [ ] Run Docker Compose configuration validation.
- [ ] Run git diff --check and confirm a clean working tree.
- [ ] Review the complete change against all fourteen acceptance criteria in the specification.
- [ ] Push only after the local and remote commit identities can be verified.
