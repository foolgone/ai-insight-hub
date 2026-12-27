#!/usr/bin/env python3
"""AI Insight Hub CI/CD RAG 回归门禁轻量 CLI（零第三方重依赖，纯 Python 标准库可运行）。

用法示例::

    python scripts/aiih_eval.py gate \\
      --base-url https://bjwplus.dpdns.org:8443 \\
      --api-key "$AIIH_API_KEY" \\
      --config .aiih-gate.yaml \\
      --timeout 600 \\
      --markdown-out gate-summary.md

退出码约定::

    0  门禁通过（verdict == "pass"）
    1  门禁未通过（verdict == "fail"）
    2  配置错误 / 鉴权失败 / 网络错误 / 轮询超时
"""
from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import sys
import time
from pathlib import Path
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

USER_AGENT = "aiih-eval-cli/1.0"
TERMINAL_STATUSES = frozenset({"completed", "partial_failed", "failed", "cancelled"})
TRANSIENT_HTTP_CODES = frozenset({429, 502, 503, 504})
_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


class CliError(Exception):
    """CLI 执行期可预期错误（统一映射为退出码 2）。"""


# --------------------------------------------------------------------------- 配置解析（零依赖）


def _parse_scalar(raw: str) -> Any:
    text = raw.strip()
    if not text or text in ("null", "Null", "NULL", "~"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if (text.startswith('"') and text.endswith('"')) or (
        text.startswith("'") and text.endswith("'")
    ):
        if text.startswith('"'):
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text[1:-1]
        return text[1:-1].replace("''", "'")
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return [_parse_scalar(part) for part in inner.split(",") if part.strip()]
    if text.startswith("{") and text.endswith("}"):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise CliError(f"无法解析内联映射: {text}") from exc
    if re.fullmatch(r"-?[0-9]+", text):
        return int(text)
    if re.fullmatch(r"-?[0-9]+\.[0-9]+", text):
        return float(text)
    return text


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def parse_simple_yaml(text: str) -> Any:
    """纯标准库 YAML 子集解析器（覆盖 dict / list / 标量 / 内联 JSON，便于无 PyYAML 环境运行）。"""
    raw_lines: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        cleaned = _strip_yaml_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        raw_lines.append((indent, cleaned.lstrip(" ")))

    if not raw_lines:
        return {}

    def _parse_block(index: int, expected_indent: int) -> tuple[Any, int]:
        if index >= len(raw_lines):
            return {}, index
        indent, content = raw_lines[index]
        if indent < expected_indent:
            return {}, index

        if content.startswith("- ") or content == "-":
            items: list[Any] = []
            while index < len(raw_lines):
                cur_indent, cur_content = raw_lines[index]
                if cur_indent < indent or not (
                    cur_content.startswith("- ") or cur_content == "-"
                ):
                    break
                if cur_indent > indent:
                    raise CliError(f"YAML 列表缩进非法: {cur_content}")
                rest = cur_content[2:].strip() if cur_content.startswith("- ") else ""
                index += 1
                if not rest:
                    if index < len(raw_lines) and raw_lines[index][0] > cur_indent:
                        nested, index = _parse_block(index, raw_lines[index][0])
                        items.append(nested)
                    else:
                        items.append(None)
                elif ":" in rest and not rest.startswith(('"', "'", "{", "[")):
                    key_part, _, val_part = rest.partition(":")
                    entry: dict[str, Any] = {}
                    val_str = val_part.strip()
                    if val_str:
                        entry[key_part.strip()] = _parse_scalar(val_str)
                    elif index < len(raw_lines) and raw_lines[index][0] > cur_indent:
                        entry[key_part.strip()], index = _parse_block(
                            index, raw_lines[index][0]
                        )
                    else:
                        entry[key_part.strip()] = None
                    if index < len(raw_lines) and raw_lines[index][0] > cur_indent:
                        extra, index = _parse_block(index, raw_lines[index][0])
                        if isinstance(extra, dict):
                            entry.update(extra)
                    items.append(entry)
                else:
                    items.append(_parse_scalar(rest))
            return items, index

        mapping: dict[str, Any] = {}
        while index < len(raw_lines):
            cur_indent, cur_content = raw_lines[index]
            if cur_indent < indent:
                break
            if cur_indent > indent:
                raise CliError(f"YAML 映射缩进非法: {cur_content}")
            if cur_content.startswith("- ") or cur_content == "-":
                break
            if ":" not in cur_content:
                raise CliError(f"YAML 语法错误（缺少冒号）: {cur_content}")
            key_raw, _, val_raw = cur_content.partition(":")
            key = str(_parse_scalar(key_raw.strip()))
            val_str = val_raw.strip()
            index += 1
            if val_str:
                mapping[key] = _parse_scalar(val_str)
            elif index < len(raw_lines) and raw_lines[index][0] > cur_indent:
                nested, index = _parse_block(index, raw_lines[index][0])
                mapping[key] = nested
            else:
                mapping[key] = None
        return mapping, index

    parsed, _ = _parse_block(0, raw_lines[0][0])
    return parsed


def interpolate_env(value: Any, env: dict[str, str] | None = None) -> Any:
    """递归展开配置字符串中的 ``${VAR}`` / ``${VAR:-default}`` 占位符。"""
    source = os.environ if env is None else env
    if isinstance(value, str):

        def _replace(match: re.Match[str]) -> str:
            var_name = match.group(1)
            default_val = match.group(2)
            resolved = source.get(var_name)
            if resolved is not None and resolved != "":
                return resolved
            if default_val is not None:
                return default_val
            raise CliError(f"配置文件引用的环境变量未设置: ${{{var_name}}}")

        return _ENV_PATTERN.sub(_replace, value)
    if isinstance(value, list):
        return [interpolate_env(item, env=source) for item in value]
    if isinstance(value, dict):
        return {k: interpolate_env(v, env=source) for k, v in value.items()}
    return value


def load_config(
    config_path: str | Path, *, env: dict[str, str] | None = None
) -> dict[str, Any]:
    """加载 JSON 或 YAML 门禁配置文件并展开环境变量。"""
    path = Path(config_path)
    if not path.is_file():
        raise CliError(f"配置文件不存在: {path}")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CliError(f"JSON 配置文件解析失败: {exc}") from exc
    else:
        try:
            import yaml  # type: ignore[import-untyped]

            data = yaml.safe_load(text)
        except ImportError:
            data = parse_simple_yaml(text)
        except Exception as exc:  # noqa: BLE001
            raise CliError(f"YAML 配置文件解析失败: {exc}") from exc

    if not isinstance(data, dict):
        raise CliError("门禁配置根节点必须为对象（mapping）")
    interpolated = interpolate_env(data, env=env)
    return dict(interpolated)


# --------------------------------------------------------------------------- HTTP 客户端


def _build_ssl_context(insecure: bool) -> ssl.SSLContext | None:
    if not insecure:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def http_json_request(
    *,
    method: str,
    url: str,
    api_key: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
    insecure: bool = False,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    """发起 JSON HTTP 请求，返回 ``(status_code, json_body, lower_headers)``。"""
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
        "X-API-Key": api_key,
    }
    body_bytes: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib_request.Request(
        url=url, data=body_bytes, headers=headers, method=method
    )
    ssl_ctx = _build_ssl_context(insecure)

    try:
        with urllib_request.urlopen(
            req, timeout=timeout, context=ssl_ctx
        ) as resp:  # nosec B310
            raw = resp.read().decode("utf-8", errors="replace")
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            parsed = json.loads(raw) if raw.strip() else {}
            return int(resp.status), parsed, resp_headers
    except urllib_error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        resp_headers = (
            {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        )
        try:
            parsed = json.loads(raw) if raw.strip() else {"raw": raw}
        except json.JSONDecodeError:
            parsed = {"raw": raw}
        return int(exc.code), parsed, resp_headers
    except urllib_error.URLError as exc:
        raise CliError(f"网络请求失败 ({url}): {exc.reason}") from exc
    except TimeoutError as exc:
        raise CliError(f"请求超时 ({url})") from exc


def _format_api_error(status: int, body: dict[str, Any]) -> str:
    err = body.get("error")
    if isinstance(err, dict):
        code = err.get("code") or "HTTP_ERROR"
        msg = err.get("message") or str(body)
        return f"HTTP {status} [{code}]: {msg}"
    return f"HTTP {status}: {body}"


def _retry_delay(
    attempt: int, base_interval: float, headers: dict[str, str] | None = None
) -> float:
    if headers and headers.get("retry-after"):
        try:
            return max(0.0, min(30.0, float(headers["retry-after"])))
        except ValueError:
            pass
    return min(30.0, max(0.05, base_interval * (1.5 ** max(attempt - 1, 0))))


# --------------------------------------------------------------------------- Gate 主流程


def run_gate(
    *,
    base_url: str,
    api_key: str,
    config: dict[str, Any],
    base_ui_url: str | None = None,
    poll_interval: float = 5.0,
    timeout: float = 600.0,
    markdown_out: str | None = None,
    json_out: str | None = None,
    insecure: bool = False,
    stream: Any | None = None,
) -> int:
    """触发门禁、轮询进度、拉取判定报告并按 verdict 返回退出码（0/1/2）。"""
    out = sys.stdout if stream is None else stream
    root = base_url.rstrip("/")
    ui_root = (base_ui_url or root).rstrip("/")
    deadline = time.monotonic() + max(1.0, float(timeout))

    # 1. 触发门禁评测（POST /api/v1/rag/evaluations/gate）
    gate_url = f"{root}/api/v1/rag/evaluations/gate"
    status, created, _ = http_json_request(
        method="POST",
        url=gate_url,
        api_key=api_key,
        payload=config,
        timeout=min(30.0, timeout),
        insecure=insecure,
    )
    if status not in (200, 201, 202):
        raise CliError(f"触发回归门禁失败: {_format_api_error(status, created)}")

    run_id = str(created.get("run_id") or "")
    baseline_run_id = created.get("baseline_run_id")
    if not run_id:
        raise CliError(f"服务端响应缺少 run_id: {created}")

    print(
        f"[aiih-eval] 已触发门禁评测 run_id={run_id} baseline_run_id={baseline_run_id or 'none'}",
        file=out,
        flush=True,
    )

    # 2. 轮询 Run 进度直至进入终态
    run_url = f"{root}/api/v1/rag/evaluations/{run_id}"
    last_log_line = ""
    transient_attempts = 0

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CliError(f"等待门禁评测完成超时（>{timeout:.0f}s，run_id={run_id}）")

        try:
            poll_status, run_data, poll_headers = http_json_request(
                method="GET",
                url=run_url,
                api_key=api_key,
                timeout=min(30.0, remaining),
                insecure=insecure,
            )
        except CliError as exc:
            transient_attempts += 1
            sleep_s = _retry_delay(transient_attempts, poll_interval)
            if time.monotonic() + sleep_s >= deadline:
                raise CliError(f"轮询网络异常且已超时: {exc}") from exc
            print(
                f"[aiih-eval] 轮询网络波动（重试 #{transient_attempts}）: {exc}",
                file=out,
                flush=True,
            )
            time.sleep(sleep_s)
            continue

        if poll_status in TRANSIENT_HTTP_CODES:
            transient_attempts += 1
            sleep_s = _retry_delay(transient_attempts, poll_interval, poll_headers)
            if time.monotonic() + sleep_s >= deadline:
                raise CliError(
                    f"轮询持续收到瞬态错误且超时: {_format_api_error(poll_status, run_data)}"
                )
            print(
                f"[aiih-eval] 收到 HTTP {poll_status}，{sleep_s:.1f}s 后重试...",
                file=out,
                flush=True,
            )
            time.sleep(sleep_s)
            continue

        if poll_status != 200:
            raise CliError(f"查询评测进度失败: {_format_api_error(poll_status, run_data)}")

        transient_attempts = 0
        run_status = str(run_data.get("status") or "pending")
        completed_items = int(run_data.get("completed_items") or 0)
        total_items = int(run_data.get("total_items") or 0)
        cache_info = (run_data.get("aggregate") or {}).get("judge_cache") or {}
        cache_hits = int(cache_info.get("hits") or 0)
        progress_line = (
            f"[aiih-eval] status={run_status} progress={completed_items}/{total_items}"
            + (f" · cache hits={cache_hits}" if cache_hits > 0 else "")
        )
        if progress_line != last_log_line:
            print(progress_line, file=out, flush=True)
            last_log_line = progress_line

        if run_status in TERMINAL_STATUSES:
            break

        sleep_s = min(poll_interval, max(0.0, deadline - time.monotonic()))
        if sleep_s <= 0:
            raise CliError(f"等待门禁评测完成超时（>{timeout:.0f}s，run_id={run_id}）")
        time.sleep(sleep_s)

    # 3. 拉取门禁判定报告（GET /api/v1/rag/evaluations/{run_id}/gate-report）
    query = urllib_parse.urlencode({"base_ui_url": ui_root})
    report_url = f"{root}/api/v1/rag/evaluations/{run_id}/gate-report?{query}"
    report_status, report, _ = http_json_request(
        method="GET",
        url=report_url,
        api_key=api_key,
        timeout=min(30.0, max(5.0, deadline - time.monotonic())),
        insecure=insecure,
    )
    if report_status != 200:
        raise CliError(f"获取门禁报告失败: {_format_api_error(report_status, report)}")

    markdown_summary = str(report.get("markdown_summary") or "")
    if markdown_out:
        md_path = Path(markdown_out)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(markdown_summary, encoding="utf-8")

    if json_out:
        json_path = Path(json_out)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    verdict = str(report.get("verdict") or "fail")
    exit_code = int(
        report.get("exit_code") if report.get("exit_code") is not None else 1
    )
    reasons = list(report.get("reasons") or [])
    print(f"[aiih-eval] verdict={verdict} exit_code={exit_code}", file=out, flush=True)
    for reason in reasons:
        print(f"  - {reason}", file=out, flush=True)
    return exit_code


# --------------------------------------------------------------------------- CLI 入口


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aiih-eval",
        description="AI Insight Hub CI/CD RAG 回归门禁轻量 CLI（零第三方重依赖）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    gate_cmd = sub.add_parser("gate", help="触发 RAG 回归门禁并等待判定结论")
    gate_cmd.add_argument(
        "--base-url",
        default=os.environ.get("AIIH_BASE_URL", ""),
        help="AI Insight Hub 后端/网关地址（也可通过环境变量 AIIH_BASE_URL 设置）",
    )
    gate_cmd.add_argument(
        "--api-key",
        default=os.environ.get("AIIH_API_KEY", ""),
        help="Scoped API Key（需包含 rag:eval 与 rag:read，或通过 AIIH_API_KEY 设置）",
    )
    gate_cmd.add_argument(
        "--config",
        required=True,
        help="门禁配置文件路径（支持 .yaml / .yml / .json）",
    )
    gate_cmd.add_argument(
        "--base-ui-url",
        default=os.environ.get("AIIH_BASE_UI_URL", ""),
        help="PR 评论中跳转 CaseDetail 的前端地址（默认同 --base-url）",
    )
    gate_cmd.add_argument(
        "--poll-interval",
        type=float,
        default=5.0,
        help="轮询间隔秒数（默认 5.0）",
    )
    gate_cmd.add_argument(
        "--timeout",
        type=float,
        default=600.0,
        help="总超时时间秒数（默认 600）",
    )
    gate_cmd.add_argument(
        "--markdown-out",
        default=None,
        help="输出 PR 评论 Markdown 报告的文件路径（如 gate-summary.md）",
    )
    gate_cmd.add_argument(
        "--json-out",
        default=None,
        help="输出完整 JSON 门禁报告的文件路径（如 gate-report.json）",
    )
    gate_cmd.add_argument(
        "--insecure",
        action="store_true",
        help="跳过 HTTPS 证书校验（仅限内网自签名测试环境）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "gate":
        base_url = (args.base_url or "").strip()
        api_key = (args.api_key or "").strip()
        if not base_url:
            print(
                "[aiih-eval] ERROR: 必须提供 --base-url 或环境变量 AIIH_BASE_URL",
                file=sys.stderr,
            )
            return 2
        if not api_key:
            print(
                "[aiih-eval] ERROR: 必须提供 --api-key 或环境变量 AIIH_API_KEY", file=sys.stderr
            )
            return 2

        try:
            config = load_config(args.config)
            return run_gate(
                base_url=base_url,
                api_key=api_key,
                config=config,
                base_ui_url=(args.base_ui_url or "").strip() or None,
                poll_interval=args.poll_interval,
                timeout=args.timeout,
                markdown_out=args.markdown_out,
                json_out=args.json_out,
                insecure=bool(args.insecure),
            )
        except CliError as exc:
            print(f"[aiih-eval] ERROR: {exc}", file=sys.stderr)
            return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
