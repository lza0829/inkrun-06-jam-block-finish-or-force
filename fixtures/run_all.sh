#!/usr/bin/env bash
# 收口裁决全套验收：四个指定断言 + 口拨对调 + 杀 API + 并发双击 + 两个场景壳。
# 任一脚本退出非零，本 runner 最终退出非零（退出非零不得收）。
set -u
set -o pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PY="${INKRUN_PYTHON:-$ROOT/.venv/bin/python}"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3)"
fi

LOG_DIR="$ROOT/fixtures/.runs/logs"
mkdir -p "$LOG_DIR"

SCRIPTS=(
  "fixtures/jam_finish/assert_block_when_lamp.py"
  "fixtures/jam_finish/assert_force_complete.py"
  "fixtures/jam_finish/clear_lamp_then_done.py"
  "fixtures/jam_finish/peer_job_untouched.py"
  "fixtures/jam_finish/switch_swap_bing.py"
  "fixtures/kill_api_during_finish.py"
  "fixtures/concurrent_finish_click.py"
  "jam_finish_block/run.py"
  "jam_finish_force/run.py"
)

failed=()
for rel in "${SCRIPTS[@]}"; do
  log="$LOG_DIR$(echo "$rel" | tr '/.' '__').log"
  echo
  echo "####################################################################"
  echo "# RUN $rel"
  echo "# python: $PY"
  echo "# log:    $log"
  echo "####################################################################"
  "$PY" "$ROOT/$rel" 2>&1 | tee "$log"
  rc=${PIPESTATUS[0]}
  if [ "$rc" -eq 0 ]; then
    echo ">>> PASSED: $rel"
  else
    echo ">>> FAILED($rc): $rel"
    failed+=("$rel (rc=$rc)")
  fi
done

echo
echo "===================================================================="
if [ "${#failed[@]}" -eq 0 ]; then
  echo "ALL JAM-FINISH ACCEPTANCE SCRIPTS PASSED (${#SCRIPTS[@]}/${#SCRIPTS[@]})"
  exit 0
fi
echo "ACCEPTANCE FAILURES:"
for f in "${failed[@]}"; do
  echo "  - $f"
done
exit 1
