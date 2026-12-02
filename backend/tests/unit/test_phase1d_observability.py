"""Phase 1-D（P1-19）HTTP RED 指标与 Prometheus 多进程聚合单元测试。"""
from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from app.core import metrics
from app.main import app


def test_http_red_metrics_recorded_and_exposed_on_metrics_endpoint():
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200

    scrape = client.get("/metrics")
    assert scrape.status_code == 200
    body = scrape.text
    assert "http_requests_total{" in body
    assert 'path="/health"' in body
    assert 'status_class="2xx"' in body
    assert "http_request_duration_seconds_bucket{" in body


def test_render_prometheus_metrics_multiprocess_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    payload, content_type = metrics.render_prometheus_metrics()
    assert isinstance(payload, bytes)
    assert "text/plain" in content_type


@pytest.mark.parametrize(
    ("code", "expected_class"),
    [(200, "2xx"), (404, "4xx"), (429, "4xx"), (500, "5xx")],
)
def test_record_http_request_status_class_buckets(code: int, expected_class: str):
    before = metrics.HTTP_REQUESTS_TOTAL.labels(
        method="GET", path="/test-red-route", status_class=expected_class
    )._value.get()
    metrics.record_http_request(
        method="GET", path="/test-red-route", status_code=code, duration_seconds=0.05
    )
    after = metrics.HTTP_REQUESTS_TOTAL.labels(
        method="GET", path="/test-red-route", status_class=expected_class
    )._value.get()
    assert after == before + 1
