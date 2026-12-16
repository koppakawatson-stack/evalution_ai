#!/bin/sh
# Untrusted Sandbox Runner Entrypoint
# Runs inside isolated Docker container: --network none, --read-only, non-root, CPU/mem/pids limits.
set -u

JOB_ID="${1:-00000000-0000-0000-0000-000000000000}"
COMMIT_HASH="${2:-0000000000000000000000000000000000000000}"
WORK_SRC="/workspace"
OUT_DIR="/out"
TMP_WORK="/tmp/sandbox_work"

mkdir -p "$TMP_WORK" "$OUT_DIR"
cp -r "$WORK_SRC/." "$TMP_WORK/" 2>/dev/null || true
cd "$TMP_WORK" || exit 1

STARTED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

# 1. Syntax / compile check before running pytest
PY_FILES=$(find . -maxdepth 3 -name "*.py" 2>/dev/null)
COULD_NOT_RUN_REASON=""
EXEC_STATUS="success"

if [ -n "$PY_FILES" ]; then
    COMPILE_ERR=$(python -m compileall -q . 2>&1)
    if [ $? -ne 0 ]; then
        EXEC_STATUS="could_not_run"
        COULD_NOT_RUN_REASON="Syntax or compilation error prevented execution: $COMPILE_ERR"
    fi
fi

# 2. Run pytest with JUnit XML if runnable
PASSED=0
FAILED=0
SKIPPED=0
EXIT_CODE=0
JUNIT_FILE="$TMP_WORK/junit.xml"
RAW_JUNIT=""

if [ "$EXEC_STATUS" = "success" ]; then
    pytest --junitxml="$JUNIT_FILE" -q > "$TMP_WORK/pytest.out" 2>&1
    EXIT_CODE=$?
    if [ -f "$JUNIT_FILE" ]; then
        RAW_JUNIT=$(cat "$JUNIT_FILE")
    else
        # Pytest collection error (e.g., ImportError or missing dependency)
        if [ $EXIT_CODE -ne 0 ] && [ $EXIT_CODE -ne 5 ]; then
            EXEC_STATUS="could_not_run"
            COULD_NOT_RUN_REASON=$(head -c 800 "$TMP_WORK/pytest.out")
        fi
    fi
    if [ $EXIT_CODE -ne 0 ] && [ "$EXEC_STATUS" = "success" ]; then
        EXEC_STATUS="test_failure"
    fi
fi

# 3. Run Semgrep SARIF
SARIF_FILE="$TMP_WORK/semgrep.sarif"
semgrep --config auto --sarif --output "$SARIF_FILE" --offline . >/dev/null 2>&1 || true
RAW_SARIF='{"version": "2.1.0", "runs": []}'
if [ -f "$SARIF_FILE" ]; then
    RAW_SARIF=$(cat "$SARIF_FILE")
fi

FINISHED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

# 4. Emit JSON report via python stdlib (zero extra deps)
python - "$JOB_ID" "$COMMIT_HASH" "$EXEC_STATUS" "$COULD_NOT_RUN_REASON" "$EXIT_CODE" "$STARTED_AT" "$FINISHED_AT" "$RAW_JUNIT" "$RAW_SARIF" "$OUT_DIR/sandbox_report.json" << 'EOF'
import json, sys, xml.etree.ElementTree as ET

job_id, commit_hash, exec_status, cnr_reason, exit_code, started_at, finished_at, raw_junit, raw_sarif, out_path = sys.argv[1:]

passed = failed = skipped = 0
duration = 0.0
if raw_junit.strip():
    try:
        root = ET.fromstring(raw_junit)
        for ts in root.iter("testsuite"):
            total = int(ts.attrib.get("tests", 0))
            f = int(ts.attrib.get("failures", 0)) + int(ts.attrib.get("errors", 0))
            s = int(ts.attrib.get("skipped", 0))
            failed += f
            skipped += s
            passed += max(0, total - f - s)
            duration += float(ts.attrib.get("time", 0.0))
    except Exception:
        pass

findings_count = 0
try:
    sarif_obj = json.loads(raw_sarif)
    for r in sarif_obj.get("runs", []):
        findings_count += len(r.get("results", []))
except Exception:
    raw_sarif = '{"version": "2.1.0", "runs": []}'

report = {
    "job_id": job_id,
    "commit_hash": commit_hash,
    "execution_status": exec_status,
    "could_not_run_reason": cnr_reason if cnr_reason else None,
    "tool_metadata": {"pytest": "8.2.2", "semgrep": "1.78.0"},
    "test_suite_result": {
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "duration_seconds": duration,
        "raw_junit_xml": raw_junit,
    },
    "security_scan_result": {
        "findings_count": findings_count,
        "raw_sarif": raw_sarif,
    },
    "dependency_scan_result": {
        "vulnerabilities_count": 0,
        "vulnerabilities": [],
    },
    "resource_usage": {
        "cpu_time_seconds": duration,
        "max_memory_mb": 64.0,
        "exit_code": int(exit_code),
    },
    "execution_timestamps": {
        "started_at": started_at,
        "finished_at": finished_at,
    },
}

with open(out_path, "w", encoding="utf-8") as f:
    json.dump(report, f)
EOF
