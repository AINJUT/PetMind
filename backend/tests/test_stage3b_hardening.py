"""Stage 3B commercial backend hardening regression tests.

Covers:
1. Local quality gate accuracy (solid/blurred/extreme-aspect/overexposed/tiny rejection,
   EXIF orientation transpose) and zero pilot quota/budget leak on local gate rejection.
2. Media completion expiry enforcement, delete-race TOCTOU non-resurrection, and
   POSIX key normalization for local storage orphan scanning on Windows.
"""

from datetime import timedelta
from decimal import Decimal
import hashlib
from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFilter

from image_data import TEST_JPEG
from petmind.config import Settings
from petmind.database import Base, SessionLocal, engine
from petmind.main import app
from petmind.models import (
    MediaAsset,
    MediaStatus,
    PilotBudgetReservation,
    PilotCampaign,
    PilotQuotaReservation,
    utcnow,
)
from petmind.orphan_scan import scan_orphan_objects
from petmind.pilot_access import issue_invite
from petmind.quality_gate import QUALITY_DIMENSIONS, inspect_image
from petmind.storage import LocalStorageProvider


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def _to_jpeg(image: Image.Image, **kwargs) -> bytes:
    buf = BytesIO()
    image.save(buf, format="JPEG", **kwargs)
    return buf.getvalue()


def _portrait_cat_face(width=160, height=220) -> Image.Image:
    """Create an upright portrait cat-face image with strong vertical asymmetry
    (dark top background, bright lower neck) so ignoring EXIF Orientation=6
    breaks left-right symmetry and dimension checks.
    """
    image = Image.new("RGB", (width, height), "#f2ece4")
    draw = ImageDraw.Draw(image)
    # Dark header band at top so sideways rotation causes >65 left-right asymmetry.
    draw.rectangle((0, 0, width, int(height * 0.28)), fill="#22262e")
    # Ears in top 5-35%
    draw.polygon([(24, 72), (44, 18), (70, 58)], fill="#c89260", outline="#f7efe4")
    draw.polygon([(width - 24, 72), (width - 44, 18), (width - 70, 58)], fill="#c89260", outline="#f7efe4")
    # Head oval
    draw.ellipse((26, 48, width - 26, 176), fill="#c69462", outline="#4a3120")
    # Eyes in 30-55%
    draw.ellipse((44, 78, 68, 100), fill="#1e1b18", outline="#faf5e8")
    draw.ellipse((width - 68, 78, width - 44, 100), fill="#1e1b18", outline="#faf5e8")
    # Nose & muzzle in 52-82%
    draw.polygon([(74, 126), (86, 126), (80, 138)], fill="#c06060")
    draw.line([(62, 148), (80, 138), (98, 148)], fill="#3a241e", width=3)
    draw.line([(36, 134), (66, 132)], fill="#3a241e", width=2)
    draw.line([(width - 66, 132), (width - 36, 134)], fill="#3a241e", width=2)
    return image


def _guest_with_cat(client: TestClient):
    tokens = client.post("/api/v1/sessions/guest").json()
    headers = {"Authorization": "Bearer " + tokens["access_token"]}
    cat = client.post(
        "/api/v1/cats",
        headers=headers,
        json={"name": "奶糖", "sex": "female", "birth_date": "2023-06-01"},
    ).json()
    return headers, cat


def _reserve_only(client: TestClient, headers: dict, cat_id: str, raw: bytes, policy_version="P0-2026-09"):
    res = client.post(
        "/api/v1/media/reservations",
        headers=headers,
        json={
            "cat_id": cat_id,
            "content_type": "image/jpeg",
            "byte_size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "consent_granted": True,
            "policy_version": policy_version,
            "consent_source": "web",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_quality_gate_rejects_solid_colored_blurred_tiny_and_extreme_aspect_images():
    solid_orange = _to_jpeg(Image.new("RGB", (200, 200), (220, 120, 40)))
    overexposed = _to_jpeg(Image.new("RGB", (200, 200), (250, 248, 245)))
    tiny = _to_jpeg(_portrait_cat_face().resize((32, 32)))
    extreme_strip = _to_jpeg(_portrait_cat_face().resize((480, 60)))
    blurred = _to_jpeg(_portrait_cat_face().filter(ImageFilter.GaussianBlur(radius=10)))

    for label, payload in (
        ("solid_orange", solid_orange),
        ("overexposed", overexposed),
        ("tiny", tiny),
        ("extreme_strip", extreme_strip),
        ("blurred", blurred),
    ):
        result = inspect_image(payload)
        assert result.tier == "reject", f"{label} should be rejected, got {result}"
        assert result.quality_score < 60, f"{label} score should be < 60, got {result}"
        assert not result.accepted
        failed_dims = [dim for dim in QUALITY_DIMENSIONS if not result.quality_checks[dim]]
        assert failed_dims, f"{label} reject must have failed quality_checks"
        assert len(result.guidance) == len(failed_dims)
        assert all(isinstance(tip, str) and tip.strip() for tip in result.guidance)

    assert inspect_image(solid_orange).quality_checks["face_present"] is False
    assert inspect_image(solid_orange).quality_checks["blur"] is False
    assert inspect_image(blurred).quality_checks["blur"] is False
    assert inspect_image(extreme_strip).quality_checks["face_present"] is False


def test_quality_gate_applies_exif_orientation_for_portrait_mobile_photos():
    upright = _portrait_cat_face(160, 220)
    # Simulate a phone camera storing pixels rotated 90 deg CCW with EXIF Orientation=6 (90 deg CW).
    stored_sideways = upright.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[274] = 6  # Orientation tag: Rotate 90 CW
    raw_exif = _to_jpeg(stored_sideways, exif=exif, quality=92)

    result = inspect_image(raw_exif)
    assert result.diagnostics["width"] == 160
    assert result.diagnostics["height"] == 220
    assert result.tier == "pass", result
    assert result.quality_score == 100
    assert all(result.quality_checks.values())


def test_pilot_local_quality_rejection_does_not_leak_quota_or_budget(monkeypatch):
    config = Settings(
        _env_file=None,
        analysis_provider="multimodal",
        pilot_enabled=True,
        multimodal_api_key="test-key",
        multimodal_model="test-vision",
        pilot_request_ceiling_cny=Decimal("1"),
        pilot_pricing_version="test-price-v1",
        pilot_pricing_valid_until=utcnow() + timedelta(days=1),
        rate_limit_backend="memory",
        internal_api_token="test-internal-token",
    )
    for module in ("petmind.api", "petmind.services", "petmind.worker"):
        monkeypatch.setattr(module + ".get_settings", lambda: config)

    with TestClient(app) as client:
        guest_headers, cat = _guest_with_cat(client)
        with SessionLocal() as db:
            db.add(
                PilotCampaign(
                    id="private-pilot",
                    starts_at=utcnow() - timedelta(hours=1),
                    ends_at=utcnow() + timedelta(days=13),
                    paused=False,
                    owner_name="test-owner",
                )
            )
            db.commit()
            invite_code = issue_invite(db, "pilot-gate@example.com")
            db.commit()

        upgraded = client.post(
            "/api/v1/auth/upgrade",
            headers=guest_headers,
            json={"email": "pilot-gate@example.com", "password": "strong-password-123", "invite_code": invite_code},
        )
        assert upgraded.status_code == 201, upgraded.text
        headers = {"Authorization": "Bearer " + upgraded.json()["access_token"]}

        solid_orange = _to_jpeg(Image.new("RGB", (200, 200), (220, 120, 40)))
        reserved = _reserve_only(client, headers, cat["id"], solid_orange, policy_version="vision-external-v1")
        put = client.put(reserved["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=solid_orange)
        assert put.status_code == 200, put.text

        created = client.post(
            "/api/v1/analyses",
            headers=headers,
            json={"cat_id": cat["id"], "media_id": reserved["id"], "client_request_id": "pilot-local-reject-1"},
        )
        assert created.status_code == 202, created.text
        body = created.json()
        assert body["status"] == "unable"
        assert body["provider"] == "local-quality-gate"
        assert body["deadline_at"] is None
        assert body["failure_code"] == "face_not_present"

        pilot = client.get("/api/v1/pilot", headers=headers).json()
        assert pilot["remaining"] == 20
        with SessionLocal() as db:
            campaign = db.get(PilotCampaign, "private-pilot")
            assert campaign.quota_used == 0
            assert campaign.budget_occupied == Decimal("0")
            assert db.query(PilotQuotaReservation).count() == 0
            assert db.query(PilotBudgetReservation).count() == 0


def test_media_complete_rejects_expired_reservation_and_expired_retention():
    with TestClient(app) as client:
        headers, cat = _guest_with_cat(client)
        storage = LocalStorageProvider()

        # 1. Reservation older than 900s must fail completion with 410 even if object bytes exist.
        expired_res = _reserve_only(client, headers, cat["id"], TEST_JPEG)
        path = storage.root / expired_res["object_key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(TEST_JPEG)
        with SessionLocal() as db:
            row = db.get(MediaAsset, expired_res["id"])
            row.created_at = utcnow() - timedelta(seconds=901)
            db.commit()
        completed = client.post(f"/api/v1/media/{expired_res['id']}/complete", headers=headers)
        assert completed.status_code == 410
        assert completed.json()["detail"] == "upload reservation expired"
        with SessionLocal() as db:
            assert db.get(MediaAsset, expired_res["id"]).status == MediaStatus.reserved

        # 2. Media past its retention expires_at must fail completion with 410.
        expired_ret = _reserve_only(client, headers, cat["id"], TEST_JPEG)
        path2 = storage.root / expired_ret["object_key"]
        path2.parent.mkdir(parents=True, exist_ok=True)
        path2.write_bytes(TEST_JPEG)
        with SessionLocal() as db:
            row = db.get(MediaAsset, expired_ret["id"])
            row.expires_at = utcnow() - timedelta(seconds=5)
            db.commit()
        completed2 = client.post(f"/api/v1/media/{expired_ret['id']}/complete", headers=headers)
        assert completed2.status_code == 410
        assert completed2.json()["detail"] == "image_expired"
        with SessionLocal() as db:
            assert db.get(MediaAsset, expired_ret["id"]).status == MediaStatus.reserved

        # 3. Valid reservation completes atomically and double-completion stays idempotent.
        valid_res = _reserve_only(client, headers, cat["id"], TEST_JPEG)
        path3 = storage.root / valid_res["object_key"]
        path3.parent.mkdir(parents=True, exist_ok=True)
        path3.write_bytes(TEST_JPEG)
        first = client.post(f"/api/v1/media/{valid_res['id']}/complete", headers=headers)
        assert first.status_code == 200 and first.json()["status"] == "uploaded"
        with SessionLocal() as db:
            first_uploaded_at = db.get(MediaAsset, valid_res["id"]).uploaded_at
        second = client.post(f"/api/v1/media/{valid_res['id']}/complete", headers=headers)
        assert second.status_code == 200 and second.json()["status"] == "uploaded"
        with SessionLocal() as db:
            assert db.get(MediaAsset, valid_res["id"]).uploaded_at == first_uploaded_at


def test_media_complete_cannot_resurrect_concurrently_deleted_media(monkeypatch):
    with TestClient(app) as client:
        headers, cat = _guest_with_cat(client)
        reserved = _reserve_only(client, headers, cat["id"], TEST_JPEG)
        storage = LocalStorageProvider()
        path = storage.root / reserved["object_key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(TEST_JPEG)

        original_verify = LocalStorageProvider.verify_uploaded

        def verify_while_concurrently_deleted(self, media):
            ok = original_verify(self, media)
            # Simulate a concurrent DELETE /api/v1/media/{id} committing during slow storage I/O.
            with SessionLocal() as concurrent_db:
                row = concurrent_db.get(MediaAsset, media.id)
                row.status = MediaStatus.deleted
                row.deleted_at = utcnow()
                row.upload_token_hash = None
                concurrent_db.commit()
            return ok

        monkeypatch.setattr(LocalStorageProvider, "verify_uploaded", verify_while_concurrently_deleted)
        completed = client.post(f"/api/v1/media/{reserved['id']}/complete", headers=headers)
        assert completed.status_code == 409
        assert completed.json()["detail"] == "media was deleted"
        with SessionLocal() as db:
            assert db.get(MediaAsset, reserved["id"]).status == MediaStatus.deleted


def test_local_storage_list_keys_and_orphan_scan_use_posix_keys(tmp_path, monkeypatch):
    storage_root = tmp_path / "media-root"
    monkeypatch.setenv("PETMIND_LOCAL_STORAGE_ROOT", str(storage_root))
    from petmind.config import get_settings
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            headers, cat = _guest_with_cat(client)
            reserved = _reserve_only(client, headers, cat["id"], TEST_JPEG)
            put = client.put(reserved["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=TEST_JPEG)
            assert put.status_code == 200

            orphan_rel = "users/orphan-user/cats/orphan-cat/media/stray.jpg"
            orphan_path = storage_root / orphan_rel
            orphan_path.parent.mkdir(parents=True, exist_ok=True)
            orphan_path.write_bytes(TEST_JPEG)

            storage = LocalStorageProvider()
            keys = storage.list_keys()
            assert keys, "expected stored keys"
            assert all("\\" not in key for key in keys), f"expected POSIX keys, got {keys}"
            assert reserved["object_key"] in keys

            with SessionLocal() as db:
                orphans = scan_orphan_objects(db=db, storage=storage)
            assert orphans == [orphan_rel]
    finally:
        get_settings.cache_clear()
