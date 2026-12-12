"""Tests for zero-config LocalVisionProvider, pain-v3 manifest contract,
unified 48-landmark preview, real vision quality gate, and local E2E flow.
"""

from __future__ import annotations

import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import socket
import zipfile

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image, ImageDraw
import pytest

from image_data import TEST_JPEG
from petmind.ai.local_vision import (
    DEFAULT_LANDMARK_WEIGHTS,
    DEFAULT_PAIN_V3_MANIFEST,
    DEFAULT_SSD_WEIGHTS,
    LocalVisionProvider,
    _PainEnsemble,
    compute_crop_geom_14,
    local_vision_capability,
    reset_local_vision_provider,
)
from petmind.config import Settings, resolve_analysis_provider
from petmind.database import Base, engine
from petmind.main import app
from petmind.quality_gate import inspect_image
from petmind.worker import process_next_job


REAL_COCO_ZIP = Path(r"E:\xwechat_files\wxid_iavrsd4s3gry22_a1de\msg\file\2026-12\cat pain.v1i.coco.zip")


def setup_function():
    reset_local_vision_provider()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def _load_real_cat_bytes() -> bytes:
    if not REAL_COCO_ZIP.is_file():
        pytest.skip(f"Real cat dataset zip not present on this machine: {REAL_COCO_ZIP}")
    with zipfile.ZipFile(REAL_COCO_ZIP) as zf:
        for name in zf.namelist():
            if name.lower().endswith((".jpg", ".jpeg", ".png")) and "/valid/" in f"/{name.lower()}":
                return zf.read(name)
        for name in zf.namelist():
            if name.lower().endswith((".jpg", ".jpeg", ".png")):
                return zf.read(name)
    pytest.skip("No images found inside real cat dataset zip")


def _non_cat_textured_jpeg() -> bytes:
    """High-detail geometric checkerboard/building pattern (passes pixel blur/brightness,
    but contains NO cat face so real SSD cat detector must reject it).
    """
    img = Image.new("RGB", (320, 320), (140, 160, 180))
    draw = ImageDraw.Draw(img)
    for y in range(0, 320, 24):
        for x in range(0, 320, 24):
            color = (45, 70, 95) if ((x // 24 + y // 24) % 2 == 0) else (205, 210, 215)
            draw.rectangle((x, y, x + 22, y + 22), fill=color)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _guest_and_cat(client: TestClient):
    tokens = client.post("/api/v1/sessions/guest").json()
    headers = {"Authorization": "Bearer " + tokens["access_token"]}
    cat = client.post(
        "/api/v1/cats",
        headers=headers,
        json={"name": "橘子", "sex": "male", "birth_date": "2023-03-15"},
    ).json()
    return headers, cat


def _upload_media(client: TestClient, headers: dict, cat_id: str, raw: bytes):
    res = client.post(
        "/api/v1/media/reservations",
        headers=headers,
        json={
            "cat_id": cat_id,
            "content_type": "image/jpeg",
            "byte_size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "consent_granted": True,
            "policy_version": "P0-2026-09",
            "consent_source": "web",
        },
    )
    assert res.status_code == 201, res.text
    media = res.json()
    put = client.put(media["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=raw)
    assert put.status_code == 200, put.text
    return media


def test_auto_provider_resolution_order(monkeypatch):
    # 1. Multimodal wins when configured
    s_multi = Settings(_env_file=None, analysis_provider="auto", multimodal_api_key="k", multimodal_model="m")
    assert resolve_analysis_provider(s_multi) == "multimodal"

    # 2. Local wins when multimodal not configured and local vision is available
    monkeypatch.setattr("petmind.ai.local_vision.local_vision_capability", lambda **kw: {"available": True})
    s_local = Settings(_env_file=None, analysis_provider="auto")
    assert resolve_analysis_provider(s_local) == "local"

    # 3. Demo fallback when local vision unavailable
    monkeypatch.setattr("petmind.ai.local_vision.local_vision_capability", lambda **kw: {"available": False})
    assert resolve_analysis_provider(s_local) == "demo"


def test_capabilities_exposes_rich_local_vision_fields(monkeypatch):
    fake_cap = {
        "available": True,
        "device": "cuda",
        "detector_available": True,
        "landmark_available": True,
        "pain_model_available": True,
        "detector_loaded": True,
        "landmark_loaded": True,
        "pain_model_loaded": True,
        "pain_model_tier": "v3",
        "model_version": "petmind-pain-v3-convnext",
        "dataset_version": "cat-pain-coco-catflw-v3",
        "summary": "本地实时视觉模型就绪（v3 · CUDA）",
    }
    monkeypatch.setattr("petmind.api.local_vision_capability", lambda **kw: fake_cap)
    monkeypatch.setattr("petmind.ai.local_vision.local_vision_capability", lambda **kw: fake_cap)
    monkeypatch.setattr(
        "petmind.api.get_settings",
        lambda: Settings(_env_file=None, analysis_provider="auto", rate_limit_backend="memory"),
    )
    with TestClient(app) as client:
        res = client.get("/api/v1/capabilities")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["provider"] == "local-vision"
        assert data["simulated"] is False
        assert data["model_version"] == "petmind-pain-v3-convnext"
        assert data["dataset_version"] == "cat-pain-coco-catflw-v3"
        assert data["device"] == "cuda"
        assert data["detector_loaded"] is True
        assert data["landmark_loaded"] is True
        assert data["pain_model_loaded"] is True
        assert data["pain_model_tier"] == "v3"
        assert data["summary"]
        assert data["face_analysis"]["status"] == "local_ready"
        assert data["face_analysis"]["observation"]["external_processing"] is False


def test_committed_pain_v3_autodiscovery_capabilities_and_offline_cpu_cuda(monkeypatch):
    """The committed v3 manifest must be selected without a network dependency.

    This covers the production discovery path, the public capabilities endpoint,
    and an actual CPU/CUDA inference through LocalVisionProvider's ensemble.
    """
    torch = pytest.importorskip("torch")
    assert DEFAULT_PAIN_V3_MANIFEST.is_file()
    manifest = json.loads(DEFAULT_PAIN_V3_MANIFEST.read_text(encoding="utf-8"))

    def offline_only(*_args, **_kwargs):
        raise AssertionError("Local pain-v3 inference must not open a network connection")

    monkeypatch.setattr(socket, "create_connection", offline_only)

    cap = local_vision_capability()
    assert cap["available"] is True
    assert cap["pain_model_tier"] == "v3"
    assert cap["model_version"] == manifest["model_version"]

    local_settings = Settings(_env_file=None, analysis_provider="local", rate_limit_backend="memory")
    monkeypatch.setattr("petmind.api.get_settings", lambda: local_settings)
    with TestClient(app) as client:
        response = client.get("/api/v1/capabilities")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["provider"] == "local-vision"
        assert body["pain_model_tier"] == "v3"
        assert body["model_version"] == manifest["model_version"]

    image = Image.new("RGB", (160, 160), (127, 118, 109))
    bbox = (20, 20, 140, 140)
    landmarks = np.array(
        [[30.0 + (i % 8) * 13.0, 30.0 + (i // 8) * 16.0] for i in range(48)], dtype=np.float32
    )

    cpu_provider = LocalVisionProvider(device="cpu")
    cpu_ensemble = cpu_provider._ensure_pain()
    assert cpu_ensemble.tier == "v3"
    assert all(member._runtime_device == "cpu" for member in cpu_ensemble.members)
    assert all(member.padding == 0.0 for member in cpu_ensemble.members)
    assert cpu_ensemble.abstain_enabled is True
    assert cpu_ensemble.min_margin == manifest["abstain_band"]["min_margin"]
    assert cpu_ensemble.max_model_disagreement == manifest["abstain_band"]["max_model_disagreement"]
    assert manifest["abstain_band"]["min_margin"] == pytest.approx(0.03)
    assert manifest["abstain_band"]["max_model_disagreement"] == pytest.approx(0.38)
    cpu_result = cpu_ensemble.predict(image, bbox, landmarks)
    assert math.isfinite(cpu_result["pain_probability"])

    if torch.cuda.is_available():
        cuda_provider = LocalVisionProvider(device="cuda")
        cuda_ensemble = cuda_provider._ensure_pain()
        assert cuda_ensemble.tier == "v3"
        assert all(member._runtime_device == "cuda" for member in cuda_ensemble.members)
        cuda_result = cuda_ensemble.predict(image, bbox, landmarks)
        assert cuda_result["pain_probability"] == pytest.approx(cpu_result["pain_probability"], abs=1e-2)


def test_local_vision_uses_display_oriented_coordinates_for_exif_portrait(monkeypatch):
    """EXIF-rotated images return overlay coordinates in the browser display space."""
    import petmind.ai.local_vision as local_vision

    provider = LocalVisionProvider(device="cpu")
    box = (8, 12, 72, 108)
    landmarks = [[15.0 + (index % 8) * 6.0, 25.0 + (index // 8) * 12.0] for index in range(48)]
    points = [[round((x - box[0]) / (box[2] - box[0]), 5), round((y - box[1]) / (box[3] - box[1]), 5)] for x, y in landmarks]

    class Detector:
        def detect(self, image):
            assert image.size == (80, 120)
            return [local_vision.DetectedFace(box, 0.91, 0.87)]

    class LandmarkModel:
        def predict(self, image, detected_box):
            assert image.size == (80, 120)
            assert detected_box == box
            return landmarks, points

    class PainModel:
        tier = "v3"
        model_version = "pain-v3-exif-test"
        dataset_version = "cat-pain-exif-test"

        def predict(self, image, detected_box, predicted_landmarks):
            assert image.size == (80, 120)
            assert detected_box == box
            assert predicted_landmarks.shape == (48, 2)
            return {
                "abstained": False,
                "pain_probability": 0.18,
                "risk_level": "low",
                "confidence": 0.88,
                "member_probabilities": [0.18],
                "disagreement": 0.0,
            }

    provider._detector = Detector()
    provider._landmarks = LandmarkModel()
    provider._pain_ensemble = PainModel()
    monkeypatch.setattr(local_vision, "_crop_quality_issue", lambda _: None)
    monkeypatch.setattr(local_vision, "_is_clearly_turned", lambda _: False)

    raw = BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (120, 80), (130, 120, 110)).save(raw, format="JPEG", exif=exif)
    result = provider.analyze(raw.getvalue())

    assert result["status"] == "succeeded"
    localization = result["automatic_localization"]
    assert (localization["image_width"], localization["image_height"]) == (80, 120)
    assert localization["bbox"] == list(box)
    assert localization["landmarks"] == landmarks
    assert localization["points"] == points


def test_clear_boundary_photo_preserves_completed_observation(monkeypatch):
    """A clear image in the manifest boundary band stays a completed result.

    The provider contract calls a completed analysis ``succeeded``; only image
    or visibility failures use ``unable``.
    """
    import petmind.ai.local_vision as local_vision

    provider = LocalVisionProvider(device="cpu")
    box = (8, 12, 72, 108)
    landmarks = [[15.0 + (index % 8) * 6.0, 25.0 + (index // 8) * 12.0] for index in range(48)]
    points = [
        [round((x - box[0]) / (box[2] - box[0]), 5), round((y - box[1]) / (box[3] - box[1]), 5)]
        for x, y in landmarks
    ]

    class Detector:
        def detect(self, image):
            return [local_vision.DetectedFace(box, 0.99, 0.95)]

    class LandmarkModel:
        def predict(self, image, detected_box):
            assert detected_box == box
            return landmarks, points

    class PainModel:
        tier = "v3"
        model_version = "pain-v3-boundary-test"
        dataset_version = "cat-pain-boundary-test"
        decision_threshold = 0.20
        min_margin = 0.03
        max_model_disagreement = 0.38

        def predict(self, image, detected_box, predicted_landmarks):
            assert predicted_landmarks.shape == (48, 2)
            return {
                "abstained": True,
                "abstain_band_triggered": True,
                "abstain_reasons": ["min_margin"],
                "pain_probability": 0.20,
                "risk_level": "medium",
                "confidence": 0.86,
                "member_probabilities": [0.20, 0.20],
                "disagreement": 0.0,
            }

    provider._detector = Detector()
    provider._landmarks = LandmarkModel()
    provider._pain_ensemble = PainModel()
    monkeypatch.setattr(local_vision, "_crop_quality_issue", lambda _: None)
    monkeypatch.setattr(local_vision, "_is_clearly_turned", lambda _: False)

    raw = BytesIO()
    Image.new("RGB", (80, 120), (130, 120, 110)).save(raw, format="JPEG")
    result = provider.analyze(raw.getvalue())

    assert result["status"] == "succeeded"
    assert result["failure_code"] is None
    assert result["pain_score"] is not None
    assert result["risk_level"] in ("low", "medium", "high")
    assert 0.48 <= float(result["confidence"]) <= 0.65
    assert len(result["automatic_localization"]["landmarks"]) == 48
    assert set(result["fgs"]) == {"ear_score", "orbital_score", "muzzle_score", "whisker_score", "head_score"}
    assert set(result["observation"]["units"]) == {"ears", "eyes", "muzzle", "whiskers", "head"}
    assert result["diagnostics"]["boundary_uncertain"] is True
    assert result["diagnostics"]["abstain_band_triggered"] is True
    assert "边界" in result["explanation"]
    assert "食欲和精神状态" in result["explanation"]
    assert "拒判" not in result["explanation"]


def test_corrupt_image_remains_unable_without_loading_models():
    result = LocalVisionProvider(device="cpu").analyze(b"not an image")

    assert result["status"] == "unable"
    assert result["failure_code"] == "invalid_image"
    assert result["pain_score"] is None
    assert result["fgs"] is None
    assert result["automatic_localization"]["landmarks"] == []


def test_local_vision_retries_once_on_cuda_oom_with_a_clean_cpu_pipeline(monkeypatch):
    provider = LocalVisionProvider(device="cpu")
    provider.device = "cuda"
    provider._detector = object()
    provider._landmarks = object()
    provider._pain_ensemble = object()
    attempts = []

    def analyze_once(image):
        attempts.append(provider.device)
        if len(attempts) == 1:
            raise RuntimeError("CUDA out of memory. Tried to allocate 1.00 MiB")
        assert image.mode == "RGB"
        return {"status": "succeeded", "simulated": False}

    monkeypatch.setattr(provider, "analyze_image", analyze_once)
    raw = BytesIO()
    Image.new("RGB", (64, 64), "white").save(raw, format="JPEG")

    assert provider.analyze(raw.getvalue())["status"] == "succeeded"
    assert attempts == ["cuda", "cpu"]
    assert provider.device == "cpu"
    assert provider._detector is None
    assert provider._landmarks is None
    assert provider._pain_ensemble is None


def test_local_vision_e2e_api_flow_with_stub_provider_updates_trends_and_home_summary(monkeypatch):
    """Deterministic fast E2E test verifying worker + API + automatic_localization + visual_cues + trends + home-summary."""
    local_settings = Settings(
        _env_file=None,
        analysis_provider="local",
        quality_use_vision="false",
        environment="test",
        rate_limit_backend="memory",
        internal_api_token="test-internal-token",
    )
    for mod in ("petmind.config", "petmind.api", "petmind.services", "petmind.worker"):
        monkeypatch.setattr(mod + ".get_settings", lambda: local_settings)

    pts_norm = [[round(0.2 + 0.6 * ((i % 8) / 7.0), 4), round(0.2 + 0.6 * ((i // 8) / 5.0), 4)] for i in range(48)]

    class StubLocalVision:
        def analyze(self, raw: bytes, content_type: str = "image/jpeg"):
            return {
                "contract_version": "provider-result-v1",
                "status": "succeeded",
                "quality_score": 92,
                "pain_score": "0.18000",
                "risk_level": "low",
                "confidence": "0.87000",
                "quality_checks": {
                    "face_present": True, "face_angle": True, "blur": True, "brightness": True,
                    "occlusion": True, "eyes_visible": True, "ears_visible": True, "muzzle_visible": True,
                },
                "explanation": "本地视觉模型分析完成（低疼痛风险参考）。本结果仅为健康观察辅助信息，不能替代兽医诊断。",
                "failure_code": None,
                "model_version": "petmind-resnet18-ensemble-v1",
                "dataset_version": "cat-pain-coco-catflw-v1",
                "provider_trace_id": "local-test-trace-001",
                "inference_ms": 42,
                "fgs": {"ear_score": 0, "orbital_score": 0, "muzzle_score": 0, "whisker_score": 0, "head_score": 0},
                "observation": {
                    "face_detection": {"boxes": [[100.0, 100.0, 900.0, 900.0]]},
                    "awake_state": "awake",
                    "head_context_visible": True,
                    "image_usable": True,
                    "summary": "本地视觉模型分析完成（低疼痛风险参考）。",
                    "units": {
                        k: {"score": 0, "evidence": f"{k} 正常观察线索（非临床诊断）", "unscorable_reason": None}
                        for k in ("ears", "eyes", "muzzle", "whiskers", "head")
                    },
                    "next_steps": ["继续定期观察。"],
                    "limitations": ["本结果不能替代兽医诊断。"],
                    "localization": {
                        "status": "landmarks_ready",
                        "image_width": 64,
                        "image_height": 64,
                        "boxes": [[6.0, 6.0, 58.0, 58.0]],
                        "box": [6.0, 6.0, 58.0, 58.0],
                        "points": pts_norm,
                        "coordinate_space": "face_box_normalized",
                        "detection_source": "local_ssd_catface",
                        "landmark_source": "local_multiscale_48",
                        "detector_score": 0.94,
                        "verifier_score": 0.88,
                        "note": "已由本地 SSD 检测猫脸并完成 48 点定位。",
                    },
                },
                "simulated": False,
            }

    monkeypatch.setattr("petmind.worker.get_local_vision_provider", lambda **kw: StubLocalVision())

    with TestClient(app) as client:
        headers, cat = _guest_and_cat(client)
        media = _upload_media(client, headers, cat["id"], TEST_JPEG)
        created = client.post(
            "/api/v1/analyses",
            headers=headers,
            json={"cat_id": cat["id"], "media_id": media["id"], "client_request_id": "local-e2e-stub-001"},
        )
        assert created.status_code == 202, created.text
        analysis_id = created.json()["id"]
        assert created.json()["provider"] == "local-vision"

        assert process_next_job(analysis_id=analysis_id) is True

        detail = client.get(f"/api/v1/analyses/{analysis_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["status"] == "succeeded"
        assert body["simulated"] is False
        assert body["provider"] == "local-vision"
        assert body["risk_level"] == "low"
        assert float(body["pain_score"]) == pytest.approx(0.18, abs=1e-4)
        assert body["fgs"]["ear_score"] == 0
        assert set(body["visual_cues"]) == {"ear", "orbital", "muzzle", "whisker", "head"}
        assert body["automatic_localization"] is not None
        assert body["automatic_localization"]["bbox"] == [6.0, 6.0, 58.0, 58.0]
        assert len(body["automatic_localization"]["landmarks"]) == 48
        assert body["automatic_localization"]["detector_score"] == pytest.approx(0.94)
        assert body["observation"]["localization"]["status"] == "landmarks_ready"
        assert len(body["observation"]["localization"]["points"]) == 48

        trends = client.get(f"/api/v1/cats/{cat['id']}/trends?days=7", headers=headers).json()
        assert len(trends["points"]) == 1
        assert trends["baseline"]["valid_low_risk_count"] == 1

        summary = client.get(f"/api/v1/cats/{cat['id']}/home-summary", headers=headers).json()
        assert summary["observed_today"] is True
        assert summary["today_risk_level"] == "low"
        assert len(summary["recent_7d_points"]) == 1

        exported = client.get(f"/api/v1/analyses/{analysis_id}/export", headers=headers)
        assert exported.status_code == 200


def test_pain_v3_manifest_contract_uses_geom_tta_platt_and_abstention(tmp_path):
    """Verify frozen pain-v3/manifest.json contract: uses_geom=(img, geom),
    tta_flip logit averaging, weighted raw logit Platt calibration, and abstention.
    """
    torch = pytest.importorskip("torch")
    from torch import nn

    class ImageOnlyLogit(nn.Module):
        def __init__(self, bias_val: float):
            super().__init__()
            self.bias_val = bias_val

        def forward(self, x):
            return (x.mean(dim=(1, 2, 3), keepdim=False) * 0.0 + self.bias_val).unsqueeze(1)

    class ImageAndGeomLogit(nn.Module):
        def forward(self, x, geom):
            # Depend explicitly on geom (B, 14) so passing wrong shape fails immediately.
            return (x.mean(dim=(1, 2, 3)) * 0.0 + geom.sum(dim=1) * 0.1 + 1.0).unsqueeze(1)

    m1_path = tmp_path / "m_img.pt"
    m2_path = tmp_path / "m_geom.pt"
    torch.jit.trace(ImageOnlyLogit(0.8).eval(), torch.zeros(1, 3, 64, 64)).save(str(m1_path))
    torch.jit.trace(ImageAndGeomLogit().eval(), (torch.zeros(1, 3, 64, 64), torch.zeros(1, 14))).save(str(m2_path))

    manifest_file = tmp_path / "manifest.json"
    manifest = {
        "schema_version": "petmind.pain_model.v3",
        "model_version": "pain-v3-unit-test",
        "dataset_version": "cat-pain-v3-test",
        "input_size": 64,
        "padding": 0.15,
        "mean": [0.485, 0.456, 0.406],
        "std": [0.229, 0.224, 0.225],
        "tta_flip": True,
        "platt_a": 1.2,
        "platt_b": -0.1,
        "decision_threshold": 0.5,
        "min_margin": 0.05,
        "max_model_disagreement": 0.45,
        "risk_thresholds": {"low_max": 0.35, "medium_max": 0.65},
        "models": [
            {"path": "m_img.pt", "format": "torchscript", "weight": 0.4, "uses_geom": False},
            {"path": "m_geom.pt", "format": "torchscript", "weight": 0.6, "uses_geom": True},
        ],
        "metrics": {"val_roc_auc": 0.925},
    }
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

    cap = local_vision_capability(manifest_path=manifest_file)
    assert cap["pain_model_tier"] == "v3"
    assert cap["model_version"] == "pain-v3-unit-test"

    ens = _PainEnsemble(device="cpu", manifest_path=manifest_file)
    assert ens.tier == "v3"

    img = Image.new("RGB", (120, 120), (120, 110, 100))
    bbox = (20, 20, 100, 100)
    # Build synthetic 48 landmarks inside bbox
    pts = np.array([[25.0 + (i % 8) * 9.0, 25.0 + (i // 8) * 11.0] for i in range(48)], dtype=np.float32)

    out = ens.predict(img, bbox, pts)
    assert out["abstained"] is False
    assert out["risk_level"] == "high"
    # Verify exact Platt calibration formula against manual computation
    cbox = (8, 8, 112, 112)
    g0 = compute_crop_geom_14(pts, cbox, flipped=False)
    g1 = compute_crop_geom_14(pts, cbox, flipped=True)
    expected_m2 = 0.5 * (float(g0.sum()) * 0.1 + 1.0 + float(g1.sum()) * 0.1 + 1.0)
    expected_w_logit = 0.4 * 0.8 + 0.6 * expected_m2
    expected_prob = 1.0 / (1.0 + math.exp(-(1.2 * expected_w_logit - 0.1)))
    assert out["pain_probability"] == pytest.approx(expected_prob, abs=1e-4)

    # Test abstention on high model disagreement: make m1 strongly negative, m2 strongly positive
    m_neg_path = tmp_path / "m_neg.pt"
    torch.jit.trace(ImageOnlyLogit(-3.0).eval(), torch.zeros(1, 3, 64, 64)).save(str(m_neg_path))
    manifest["models"][0]["path"] = "m_neg.pt"
    manifest["max_model_disagreement"] = 0.30
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
    ens_disagree = _PainEnsemble(device="cpu", manifest_path=manifest_file)
    out_disagree = ens_disagree.predict(img, bbox, pts)
    assert out_disagree["abstained"] is True
    assert out_disagree["risk_level"] in ("low", "medium", "high")
    assert out_disagree["abstain_reasons"] == ["model_disagreement"]

    # Test abstention on min_margin near decision_threshold
    m_zero = tmp_path / "m_zero.pt"
    torch.jit.trace(ImageOnlyLogit(0.0).eval(), torch.zeros(1, 3, 64, 64)).save(str(m_zero))
    manifest["models"] = [{"path": "m_zero.pt", "format": "torchscript", "weight": 1.0, "uses_geom": False}]
    manifest["platt_a"] = 1.0
    manifest["platt_b"] = 0.0
    manifest["min_margin"] = 0.08
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
    ens_margin = _PainEnsemble(device="cpu", manifest_path=manifest_file)
    out_margin = ens_margin.predict(img, bbox, pts)
    assert out_margin["abstained"] is True
    assert out_margin["risk_level"] == "medium"
    assert out_margin["abstain_reasons"] == ["min_margin"]


def test_real_weights_landmark_preview_and_non_cat_rejection():
    """Run real committed SSD + multiscale 48-landmark models (skipped only if torch missing)."""
    pytest.importorskip("torch")
    assert DEFAULT_SSD_WEIGHTS.is_file()
    assert DEFAULT_LANDMARK_WEIGHTS.is_file()

    # 1. Unified CatFLWLandmarks loads committed multiscale/best.pt cleanly
    from petmind.ai.catflw_inference import CatFLWLandmarks
    lm = CatFLWLandmarks(DEFAULT_LANDMARK_WEIGHTS)
    pts = lm.predict_points(Image.new("RGB", (200, 200), (128, 128, 128)), (20, 20, 180, 180))
    assert len(pts) == 48
    assert all(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 for x, y in pts)

    # 2. Real vision quality gate rejects high-texture non-cat image
    non_cat = _non_cat_textured_jpeg()
    gate = inspect_image(non_cat, use_vision=True)
    assert gate.cat_present is False
    assert gate.tier == "reject"
    assert gate.quality_checks["face_present"] is False
    assert any("未检测到清晰猫脸" in tip for tip in gate.guidance)

    result = LocalVisionProvider().analyze(non_cat, "image/jpeg")
    assert result["status"] == "unable"
    assert result["failure_code"] == "face_not_present"
    assert result["pain_score"] is None
    assert result["fgs"] is None


def test_real_cat_photo_live_local_vision_and_e2e(monkeypatch):
    """Live verification on a genuine cat photo from the local COCO dataset zip."""
    pytest.importorskip("torch")
    cat_bytes = _load_real_cat_bytes()

    # 1. Quality gate accepts real cat photo with real SSD + 48 landmarks
    gate = inspect_image(cat_bytes, use_vision=True)
    assert gate.diagnostics.get("vision_gate") == 1
    assert gate.cat_present is True
    assert gate.quality_checks["face_present"] is True

    # 2. Direct LocalVisionProvider real inference
    provider = LocalVisionProvider()
    res = provider.analyze(cat_bytes, "image/jpeg")
    assert res["simulated"] is False
    assert res["status"] in ("succeeded", "unable")
    assert res["automatic_localization"]["bbox"] is not None
    assert len(res["automatic_localization"]["landmarks"]) == 48
    assert res["automatic_localization"]["detector_score"] > 0.4

    # 3. Full FastAPI + Worker E2E with real local vision provider
    local_settings = Settings(
        _env_file=None,
        analysis_provider="local",
        quality_use_vision="true",
        environment="test",
        rate_limit_backend="memory",
        internal_api_token="test-internal-token",
    )
    for mod in ("petmind.config", "petmind.api", "petmind.services", "petmind.worker"):
        monkeypatch.setattr(mod + ".get_settings", lambda: local_settings)

    with TestClient(app) as client:
        headers, cat = _guest_and_cat(client)
        media = _upload_media(client, headers, cat["id"], cat_bytes)
        created = client.post(
            "/api/v1/analyses",
            headers=headers,
            json={"cat_id": cat["id"], "media_id": media["id"], "client_request_id": "real-cat-live-001"},
        )
        assert created.status_code == 202, created.text
        created_body = created.json()
        if created_body["status"] == "queued":
            assert process_next_job(analysis_id=created_body["id"]) is True
        final = client.get(f"/api/v1/analyses/{created_body['id']}", headers=headers).json()
        assert final["simulated"] is False
        assert final["status"] in ("succeeded", "unable")
        if final["status"] == "succeeded":
            assert final["automatic_localization"]["bbox"] is not None
            assert len(final["automatic_localization"]["landmarks"]) == 48
            assert set(final["visual_cues"]) == {"ear", "orbital", "muzzle", "whisker", "head"}
            trends = client.get(f"/api/v1/cats/{cat['id']}/trends?days=7", headers=headers).json()
            assert len(trends["points"]) == 1
            home = client.get(f"/api/v1/cats/{cat['id']}/home-summary", headers=headers).json()
            assert home["observed_today"] is True
