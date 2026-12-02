"""API contract smoke tests using the existing trusted local checkpoint.

These tests exercise inference and request validation, not model accuracy.
"""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import app, CLASSES, MAX_UPLOAD_BYTES


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def image_bytes(size=(32, 32)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color=(100, 120, 140)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_health(client):
    assert client.get("/").status_code == 200


@pytest.mark.parametrize("data", [b"", b"not an image"])
def test_invalid_image(client, data):
    response = client.post("/predict", files={"file": ("bad.png", data, "image/png")})
    assert response.status_code == 422


def test_large_upload(client):
    response = client.post(
        "/predict",
        files={"file": ("large.png", b"x" * (MAX_UPLOAD_BYTES + 1), "image/png")},
    )
    assert response.status_code == 413


def test_large_dimensions(client, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "MAX_IMAGE_PIXELS", 100)
    response = client.post("/predict", files={"file": ("large.png", image_bytes(), "image/png")})
    assert response.status_code == 413


def test_prediction_contract(client):
    response = client.post("/predict", files={"file": ("sample.png", image_bytes(), "image/png")})
    assert response.status_code == 200
    result = response.json()
    assert result["filename"] == "sample.png"
    predictions = result["top_predictions"]
    assert len(predictions) == 3
    assert result["prediction"] == predictions[0]
    assert len({item["class"] for item in predictions}) == 3
    assert all(item["class"] in CLASSES and 0 <= item["confidence"] <= 100 for item in predictions)
    assert [item["confidence"] for item in predictions] == sorted(
        [item["confidence"] for item in predictions], reverse=True
    )
