"""CI/CD 轻量 CLI（scripts/aiih_eval.py）与示例模板端到端测试（Phase 6 PR-5）。"""
from __future__ import annotations

import importlib.util
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from app.schemas.rag_evaluation import RagGateCreateRequest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]
CLI_PATH = REPO_ROOT / "scripts" / "aiih_eval.py"
EXAMPLE_CONFIG_PATH = REPO_ROOT / "docs" / "examples" / ".aiih-gate.example.yaml"
EXAMPLE_WORKFLOW_PATH = REPO_ROOT / "docs" / "examples" / "rag-gate-workflow.yml"


def _load_cli_module():
    spec = importlib.util.spec_from_file_location("aiih_eval_cli", CLI_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


aiih_eval = _load_cli_module()


class _FakeGateServer:
    """进程内轻量 HTTP 服务，模拟 /gate、/{run_id}、/{run_id}/gate-report 完整契约。"""

    def __init__(
        self,
        *,
        verdict: str = "pass",
        gate_status: int = 202,
        transient_poll_codes: list[int] | None = None,
        never_complete: bool = False,
    ) -> None:
        self.verdict = verdict
        self.gate_status = gate_status
        self.transient_poll_codes = list(transient_poll_codes or [])
        self.never_complete = never_complete
        self.received_api_keys: list[str | None] = []
        self.received_payload: dict[str, Any] | None = None
        self.poll_count = 0
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    def __enter__(self) -> _FakeGateServer:
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def _send_json(
                self,
                status: int,
                body: dict[str, Any],
                extra_headers: dict[str, str] | None = None,
            ) -> None:
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (extra_headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:  # noqa: N802
                parent.received_api_keys.append(self.headers.get("X-API-Key"))
                length = int(self.headers.get("Content-Length") or 0)
                raw_body = self.rfile.read(length).decode("utf-8") if length else "{}"
                parent.received_payload = json.loads(raw_body)
                if parent.gate_status != 202:
                    self._send_json(
                        parent.gate_status,
                        {
                            "error": {
                                "code": "API_KEY_INVALID",
                                "message": "Invalid key",
                            }
                        },
                    )
                    return
                self._send_json(
                    202,
                    {
                        "run_id": "run-123",
                        "task_id": "task-456",
                        "status": "pending",
                        "baseline_run_id": "run-base-001",
                    },
                )

            def do_GET(self) -> None:  # noqa: N802
                parent.received_api_keys.append(self.headers.get("X-API-Key"))
                if self.path.startswith("/api/v1/rag/evaluations/run-123/gate-report"):
                    exit_code = 0 if parent.verdict == "pass" else 1
                    icon = "✅" if parent.verdict == "pass" else "❌"
                    self._send_json(
                        200,
                        {
                            "run_id": "run-123",
                            "baseline_run_id": "run-base-001",
                            "dataset_name": "cs-v1",
                            "status": "completed",
                            "verdict": parent.verdict,
                            "exit_code": exit_code,
                            "reasons": []
                            if exit_code == 0
                            else ["assertion_pass 低于绝对底线"],
                            "metrics": [],
                            "regressed_cases": [],
                            "cache_stats": {"enabled": True, "hits": 9, "misses": 1},
                            "markdown_summary": f"### {icon} Gate {parent.verdict}\n",
                        },
                    )
                    return

                if self.path == "/api/v1/rag/evaluations/run-123":
                    if parent.transient_poll_codes:
                        code = parent.transient_poll_codes.pop(0)
                        headers = {"Retry-After": "0"} if code == 429 else {}
                        self._send_json(
                            code,
                            {
                                "error": {
                                    "code": "RATE_LIMIT_EXCEEDED",
                                    "message": "slow down",
                                }
                            },
                            extra_headers=headers,
                        )
                        return
                    parent.poll_count += 1
                    if parent.never_complete or parent.poll_count == 1:
                        self._send_json(
                            200,
                            {
                                "id": "run-123",
                                "status": "running",
                                "completed_items": 10,
                                "total_items": 20,
                                "aggregate": {"judge_cache": {"hits": 9, "misses": 1}},
                            },
                        )
                        return
                    self._send_json(
                        200,
                        {
                            "id": "run-123",
                            "status": "completed",
                            "completed_items": 20,
                            "total_items": 20,
                            "aggregate": {"judge_cache": {"hits": 9, "misses": 1}},
                        },
                    )
                    return

                self._send_json(
                    404, {"error": {"code": "NOT_FOUND", "message": "not found"}}
                )

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    @property
    def base_url(self) -> str:
        assert self.server is not None
        host, port = self.server.server_address
        return f"http://{host}:{port}"

    def __exit__(self, *_args: Any) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()


def test_stdlib_yaml_parser_and_example_config_schema_contract() -> None:
    """验证零依赖 YAML 解析器与示例模板 100% 契合后端 RagGateCreateRequest 契约。"""
    raw_yaml = EXAMPLE_CONFIG_PATH.read_text(encoding="utf-8")
    parsed_stdlib = aiih_eval.parse_simple_yaml(raw_yaml)
    interpolated = aiih_eval.interpolate_env(parsed_stdlib, env={})
    validated = RagGateCreateRequest.model_validate(interpolated)

    assert validated.execution_mode == "query"
    assert validated.adapter == "http_target"
    assert validated.judge_metrics == []
    assert validated.use_judge_cache is True
    assert validated.run_assertions is not None
    assert validated.run_assertions.max_latency_ms == 4000
    assert validated.gate_policy.absolute_floors["assertion_pass"] == 1.0
    assert validated.gate_policy.max_regressed_cases == 0

    # 验证 GitHub Actions 模板为合法 YAML
    import yaml  # type: ignore[import-untyped]

    wf = yaml.safe_load(EXAMPLE_WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert wf["name"] == "RAG Regression Gate"
    assert "rag-gate" in wf["jobs"]


def test_load_config_json_and_missing_env_error(tmp_path: Path) -> None:
    cfg_file = tmp_path / "gate.json"
    cfg_file.write_text(
        json.dumps(
            {
                "dataset_version_id": "${DS_VER}",
                "execution_mode": "query",
                "limit": 10,
            }
        ),
        encoding="utf-8",
    )
    loaded = aiih_eval.load_config(cfg_file, env={"DS_VER": "ver-001"})
    assert loaded["dataset_version_id"] == "ver-001"

    with pytest.raises(aiih_eval.CliError, match="DS_VER"):
        aiih_eval.load_config(cfg_file, env={})


def test_cli_gate_pass_fail_retry_auth_and_timeout(tmp_path: Path) -> None:
    cfg_file = tmp_path / ".aiih-gate.yaml"
    cfg_file.write_text(
        EXAMPLE_CONFIG_PATH.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    md_out = tmp_path / "out" / "gate-summary.md"
    json_out = tmp_path / "out" / "gate-report.json"

    # 1. PASS + 瞬态 429/503 自动退避恢复 + 输出 Markdown/JSON 文件
    with _FakeGateServer(verdict="pass", transient_poll_codes=[429, 503]) as srv:
        buf = io.StringIO()
        code = aiih_eval.run_gate(
            base_url=srv.base_url,
            api_key="aiih_live_test_key",
            config=aiih_eval.load_config(cfg_file, env={}),
            poll_interval=0.01,
            timeout=10.0,
            markdown_out=str(md_out),
            json_out=str(json_out),
            stream=buf,
        )
        assert code == 0
        assert all(k == "aiih_live_test_key" for k in srv.received_api_keys)
        assert md_out.is_file()
        assert "✅" in md_out.read_text(encoding="utf-8")
        report_json = json.loads(json_out.read_text(encoding="utf-8"))
        assert report_json["verdict"] == "pass"
        assert "cache hits=9" in buf.getvalue()

    # 2. FAIL 返回退出码 1（通过 main() 入口验证命令行参数）
    with _FakeGateServer(verdict="fail") as srv:
        fail_md = tmp_path / "fail.md"
        code = aiih_eval.main(
            [
                "gate",
                "--base-url",
                srv.base_url,
                "--api-key",
                "aiih_live_test_key",
                "--config",
                str(cfg_file),
                "--poll-interval",
                "0.01",
                "--timeout",
                "10",
                "--markdown-out",
                str(fail_md),
            ]
        )
        assert code == 1
        assert "❌" in fail_md.read_text(encoding="utf-8")

    # 3. 鉴权失败（401）快速失败返回退出码 2
    with _FakeGateServer(gate_status=401) as srv:
        code = aiih_eval.main(
            [
                "gate",
                "--base-url",
                srv.base_url,
                "--api-key",
                "aiih_live_bad",
                "--config",
                str(cfg_file),
                "--poll-interval",
                "0.01",
            ]
        )
        assert code == 2

    # 4. 超时返回退出码 2
    with _FakeGateServer(never_complete=True) as srv:
        code = aiih_eval.main(
            [
                "gate",
                "--base-url",
                srv.base_url,
                "--api-key",
                "aiih_live_test_key",
                "--config",
                str(cfg_file),
                "--poll-interval",
                "0.05",
                "--timeout",
                "0.2",
            ]
        )
        assert code == 2
