# PetMind PRD V1 API contract

Base URL: `http://127.0.0.1:8000`. Public endpoints are under `/api/v1`; provider and pilot operations are under `/internal/v1`. JSON uses UTF-8, timestamps are ISO-8601 UTC, IDs are UUID strings, and decimal values are JSON strings so clients do not lose precision.

## Authentication, errors, and compatibility

Public protected endpoints require `Authorization: Bearer <access_token>`. Uploading to a local reservation uses the one-time `upload_token` embedded in `media.upload.url`; it does not use the bearer token. Internal administration requires `X-Internal-Token`; a production provider callback uses the signed `X-Provider-*` headers described below.

Every error is `{ "detail": "machine_readable_or_human_message" }` (validation errors can be FastAPI's array form). Common HTTP codes are `400` confirmation/cursor errors, `401` absent/invalid credentials, `403` wrong provider, `404` inaccessible resource, `409` state/ownership/consent conflict, `410` expired media, `413` oversized bytes, `415` wrong upload media type, `422` invalid body, `429` rate limit, and `503` unavailable/browse-only service. A `204` has no body.

Backward-compatible input aliases are accepted for provider quality fields: `face_angle_ok`, `blur_ok`, `brightness_ok`, and `occlusion_ok`. New responses always use the canonical PRD names without `_ok`. Legacy feedback values `uncertain` and `undisclosed` are accepted and normalized to `unsure` and `skip`.

## Shared JSON schemas

### `Cat`

```json
{
  "id": "uuid", "name": "团子", "sex": "male|female|unknown",
  "birth_date": "YYYY-MM-DD|null", "age_months": 0,
  "breed": "string|null", "coat_color": "string|null",
  "coat_length": "short|long|unknown|null", "neutered": true,
  "weight_kg": "4.25|null", "chronic_conditions": "string|null",
  "recent_surgery": "string|boolean|null", "created_at": "date-time", "updated_at": "date-time"
}
```

`name`, `sex`, and at least one of `birth_date` / `age_months` are required on create. `age_months` is `0..360`; `weight_kg` is `>0..30`. The remaining seven PRD profile fields are optional. `recent_surgery` accepts descriptive text or a boolean (stored as a Chinese yes/no text value). PATCH is partial, but may not clear both date and age.

### `QualityGate`

```json
{
  "quality_score": 0,
  "tier": "pass|caution|reject",
  "quality_checks": {
    "face_present": true, "face_angle": true, "blur": true,
    "brightness": true, "occlusion": true, "eyes_visible": true,
    "ears_visible": true, "muzzle_visible": true
  },
  "guidance": ["中文重新拍摄建议"],
  "diagnostics": {"width": 640, "height": 480, "brightness_mean": 121.4}
}
```

`quality_score` is `0..100`: `pass >=80`, `caution 60..79`, `reject <60`. The local gate is deterministic Pillow/NumPy image-quality analysis. A reject (or a failed required dimension during submission) creates an `unable` analysis and never fabricates FGS, pain, or confidence.

### `FGS` and `Analysis`

```json
{
  "id": "uuid", "cat_id": "uuid", "media_id": "uuid", "status": "queued|dispatching|awaiting_provider|processing|succeeded|unable|failed|cancelled",
  "simulated": false, "quality_score": 93, "risk_level": "low|medium|high|unable",
  "pain_score": "0.12|null", "confidence": "0.88|null", "quality_checks": {"...eight dimensions...": true},
  "fgs": {
    "ear_score": 0, "orbital_score": 1, "muzzle_score": 0, "whisker_score": 0, "head_score": 0,
    "units": {
      "ear": {"score": 0, "label": "耳朵姿态", "status": "未发现明显异常|轻度异常|明显异常|无法判断", "evidence": "string|null", "missing_reason": "string|null"}
    }
  },
  "explanation": "中文健康观察解释", "model_version": "string|null", "dataset_version": "string|null",
  "failure_code": "string|null", "feedback": {"agreement": "agree|disagree|unsure", "vet_visit": "no|yes|skip", "note": "string|null"},
  "medical_disclaimer": "固定 PRD §40 医疗免责声明", "created_at": "date-time", "completed_at": "date-time|null"
}
```

`fgs.units` always has `ear`, `orbital`, `muzzle`, `whisker`, and `head` for a successful result. Scores are `0|1|2`; an unavailable unit is represented by an `unable` analysis (`fgs: null`, no score), never guessed. `pain_score`, `confidence`, and FGS are null for `unable`/`failed`; `risk_level` is `unable`. `simulated` is true only for the contract-demo worker and its values are not image-derived clinical observations. The server constructs a non-diagnostic Chinese explanation rather than echoing provider diagnosis text.

### Other reusable schemas

- `SessionTokens`: `access_token`, `refresh_token`, `token_type:"bearer"`, `access_expires_at`, `refresh_expires_at`, `user_id`, `user_kind:"guest|registered"`, `email`.
- `Media`: `id`, `cat_id`, `object_key`, `content_type:"image/jpeg|image/png|image/webp"`, `byte_size`, `sha256`, `usage_scope:"analysis_only|training_opt_in"`, `status:"reserved|uploaded|deleted"`, `upload?`, `created_at`, `expires_at?`.
- `Feedback`: `analysis_id`, `agreement:"agree|disagree|unsure"`, `vet_visit:"no|yes|skip"`, `note?`, `understands_result?`, `created_at`, `updated_at`.
- `TrendPoint`: `analysis_id`, `observed_at`, `pain_score`, `risk_level:"low|medium|high"`, `confidence`.
- `Baseline`: `ready`, `required_count:10`, `valid_low_risk_count`, `mean_pain_score`, `latest_pain_score?`, `deviation_delta?`, `status:"collecting|normal|elevated"`, `message`.

## Public endpoints

| Method and path | Request | Success response | Errors / notes |
|---|---|---|---|
| `GET /health`, `/health/live` | none | `{"status":"ok","service":"petmind-api"}` | `200` |
| `GET /health/ready` | none | `{"status":"ready","dependencies":{...}}` | `503 not_ready` |
| `GET /capabilities` | none | `api_version`, `browse_only`, `environment`, `provider`, `face_analysis`, `medical_boundary` | `200`; inspect before enabling unsupported UI |
| `POST /sessions/guest` | none | `201 SessionTokens` | `429` |
| `POST /auth/register` | `{email,password,invite_code?}` | `201 SessionTokens` | `409 email is already registered`; pilot can return `403 pilot_invitation_required` |
| `POST /auth/login` | `{email,password,invite_code?}` | `SessionTokens` | `401 invalid email or password` |
| `POST /auth/upgrade` | same register body + bearer guest | `201 SessionTokens` | `409 account/email conflict` |
| `POST /sessions/refresh` | `{refresh_token}` | rotated `SessionTokens` | `401` |
| `GET /sessions` | bearer | `Session[]` (`id`, expiries, user agent, use/create times) | `401` |
| `DELETE /sessions/current` | bearer | `204` | `401` |
| `DELETE /sessions/{session_id}` | bearer | `204` | `404 session not found` |
| `GET /me/consents` | bearer | `{training_consent:boolean,training_consent_at:date-time|null}` | `401` |
| `PATCH /me/consents` | `{training_consent:boolean}` | consent schema | Withdrawing removes training eligibility/copies; analysis consent is separate |
| `DELETE /me` | bearer + `X-Confirm-Delete: DELETE` | `204` | `400` if missing confirmation; queues media deletion and deletes all owned personal rows |
| `POST /events` | `{event_name,cat_id?,analysis_id?,metadata?}` | `201 {id,event_name,cat_id,analysis_id,metadata,created_at}` | `404` foreign record; `409` mismatched cat/analysis |
| `GET /events/summary` | bearer | `{counts:{16 names:number},weekly_valid_health_observations:number}` | NSM counts real, successful, non-simulated quality `>=60` records in 7 days |
| `POST /cats` | `Cat` without server fields | `201 Cat` | `422` required/invalid profile fields |
| `GET /cats` | bearer | `Cat[]` | `401` |
| `GET /cats/{cat_id}` | bearer | `Cat` | `404` |
| `PATCH /cats/{cat_id}` | partial Cat fields | `Cat` | `422` both age/date cleared; `404` |
| `DELETE /cats/{cat_id}` | bearer | `204` | `404`; cascades its records and queues storage deletion |
| `POST /media/reservations` | `{cat_id,content_type,byte_size,sha256,consent_granted:true,policy_version:"P0-2026-09|vision-external-v1",consent_source:"web|native|api",usage_scope?:"analysis_only|training_opt_in",training_policy_version?:"pilot-training-v1"}` | `201 Media` including upload descriptor | `409` no training opt-in / invalid consent |
| `GET /media/{media_id}` | bearer | `Media` | `404` |
| `POST /media/quality-check` | raw image bytes with `Content-Type:image/*`, **or** `{media_id}`, **or** `{image_base64}` | `QualityGate` | `409` unavailable media; `413` >8 MiB; `422` missing/malformed body |
| `GET /media/{media_id}/image` | bearer | raw image bytes | `409` not uploaded/invalid; `410 image_expired` |
| `PUT /media/{media_id}/content?upload_token=...` | raw reservation bytes; matching content type | `Media` | `404` token; `410` expired; `413` too large; `415` type; `422` hash/image mismatch |
| `POST /media/{media_id}/complete` | bearer | `Media` | for presigned object storage; `409` object verification failed |
| `POST /media/{media_id}/landmarks` | `{box:[x0,y0,x1,y1]}` | `{status:"landmarks_ready",image_width,image_height,box,points[48],coordinate_space:"face_box_normalized",capability_note}` | `409` no upload/consent; `410` expired |
| `DELETE /media/{media_id}` | bearer | `204` | `409` linked analysis must be deleted first |
| `POST /analyses` | `{cat_id,media_id,client_request_id,force_reanalysis?:false,demo_scenario?:"low|medium|high|unable"}` | `202 Analysis` | `409` consent/media/idempotency conflict; `503 local_browse_only`; quality reject returns terminal `status:"unable"` in the `202` body |
| `GET /analyses?cat_id?&status?&cursor?&limit=1..100` | bearer | `{items:Analysis[],next_cursor:string|null}` | `400 invalid cursor`; `404` bad cat |
| `GET /analyses/{analysis_id}` | bearer | `Analysis` | `404` |
| `GET /analyses/{analysis_id}/export` | bearer | observation export with source/validation metadata and `analysis` | `409` simulated/noncompleted/no observation |
| `DELETE /analyses/{analysis_id}` | bearer | `204` | `404`; queues linked media deletion |
| `PUT /analyses/{analysis_id}/feedback` | `{agreement:"agree|disagree|unsure",vet_visit:"no|yes|skip",note?,understands_result?}` | `Feedback` | `409` observation not completed |
| `GET /cats/{cat_id}/trends?days=7|30|90` | bearer | `{cat_id,days,points:TrendPoint[],baseline:Baseline}` | simulated and `unable` records are excluded from points/baseline |
| `GET /cats/{cat_id}/trend?days=...` | legacy alias | same as `/trends` | maintained for existing clients |
| `GET /home-summary` | bearer | `{cats:[{cat:Cat,cat_id,observed_today,today_risk_level,latest_observation_at,recent_7d_points,latest_analysis,total_observations,observed_days_last_7}]}` | one summary per active (owned) cat |
| `GET /cats/{cat_id}/home-summary` | bearer | one element of the previous `cats` array | `404` |
| `POST /pilot/claim` | `{code}` + bearer | `{claimed:true}` | `401/409` access rules |
| `GET /pilot` | bearer | `{enabled,...}`; when enabled includes `open`, `invited`, `remaining`, `ends_at`, `paused`, `reason` | pilot-only status |

The only legal telemetry `event_name` values are: `app_open`, `create_cat`, `start_scan`, `take_photo`, `quality_fail`, `quality_pass`, `analysis_start`, `analysis_success`, `analysis_uncertain`, `risk_low`, `risk_medium`, `risk_high`, `result_feedback_agree`, `result_feedback_disagree`, `open_history`, `open_trend`.

## Internal/provider endpoints

| Method and path | Authentication and request | Success response | Errors / notes |
|---|---|---|---|
| `GET /internal/v1/workers` | `X-Internal-Token` | `[{worker_id,role,started_at,last_seen_at,details}]` | `401 invalid internal token` |
| `GET /internal/v1/metrics` | internal token | Prometheus text | `401` |
| `GET /internal/v1/analyses/{analysis_id}/input` | internal token | `{contract_version:"provider-input-v1",analysis_id,provider,media:{id,content_type,byte_size,sha256,download},result_contract,callback_url}` | `404`; `409` unavailable media |
| `GET /internal/v1/media/{media_id}/content?expires&download_token` | signed local download query | raw image | `401` bad/expired token; `404`; `410 image_expired` |
| `POST /internal/v1/analyses/{analysis_id}/result` | production: signed `X-Provider-Id`, `X-Provider-Key-Id`, `X-Provider-Timestamp`, `X-Provider-Delivery`, `X-Provider-Signature`; test-only legacy internal token accepted | `Analysis` | `401` unsigned, `403` wrong provider, `409` duplicate/conflicting delivery or terminal result, `422` invalid `ProviderResult` |
| `POST /internal/v1/pilot/setup` | internal token; `{starts_at,owner_name}` | `{configured:true,paused:true,ends_at}` | `409 pilot_already_configured` |
| `POST /internal/v1/pilot/invites` | internal token; `{email}` | `{invite_code,email}` | validation/duplicate errors |
| `POST /internal/v1/pilot/pause` | internal token; `{paused:boolean,reason}` | `{paused:boolean}` | `409 pilot_window_closed|pilot_pricing_not_verified|pilot_budget_insufficient` |
| `POST /internal/v1/pilot/reconcile` | internal token; `{analysis_id,actual_cny,evidence}` | `{reconciled:true}` | reconciliation validation/conflict |
| `POST /internal/v1/pilot/retention-run` | internal token | retention counters object | `401` |
| `GET /internal/v1/pilot/report` | internal token | pilot metrics report object | `401` |

`ProviderResult` is `{contract_version:"provider-result-v1",status:"succeeded|unable|failed",quality_score?,pain_score?,risk_level?,confidence?,explanation?,failure_code?,model_version,dataset_version,quality_checks?,provider_trace_id,inference_ms,fgs?}`. A success requires score `>=60`, all eight quality checks, pain/risk/confidence, and all five FGS scores. An `unable`/`failed` result requires `failure_code`, has no pain/FGS/confidence, and returns `risk_level:"unable"`.

## Privacy and client integration rules

`consent_granted:true` on a media reservation authorizes that one analysis flow only. It never enables AI training. Training requires a separate prior `PATCH /me/consents {"training_consent":true}` and an explicit reservation `usage_scope:"training_opt_in"`; registration, guest upgrade, and pilot invitation do not opt a user in. Clients should delete one observation with `DELETE /analyses/{id}`, one cat with `DELETE /cats/{id}`, one unlinked photo with `DELETE /media/{id}`, or all personal data with the confirmed `DELETE /me`.
