#!/bin/bash
# 仅以 stub 替换 run_qemu，执行真实的退出码、回退与日志选择函数。
set -eu
root=$(cd "$(dirname "$0")/../../.." && pwd)
source "$root/analysis/storage_exfat_20261011/kasan_harness/run_tests.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"

run_qemu() {
  calls=$((calls + 1))
  case "$scenario:$4" in
    timeout:hvf) printf 'first\nRESULT=MOUNT_HANG\n' > "$2"; return 137 ;;
    empty_timeout:hvf) printf 'first timeout\n' > "$2"; return 137 ;;
    fallback:hvf|fallback_timeout:hvf)
      printf 'qemu-system-aarch64: -accel hvf: invalid accelerator hvf\n' > "$2"; return 1 ;;
    fallback:tcg) printf 'second\nRESULT=MOUNTED\n' > "$2"; return 0 ;;
    fallback_timeout:tcg) printf 'second timeout\n' > "$2"; return 137 ;;
    unknown:hvf) printf 'unknown failure\n' > "$2"; return 42 ;;
    guest_failure:hvf) printf 'RESULT=MOUNT_FAILED\n' > "$2"; return 1 ;;
    success:hvf) printf 'RESULT=MOUNTED\n' > "$2"; return 0 ;;
    *) echo 'unexpected retry' >&2; return 99 ;;
  esac
}

check_case() {
  scenario=$1 calls=0
  first="$scenario.log"
  run_attempts "$first"
  [ "$calls" = "$2" ]
  [ "$rc" = "$3" ]
  [ "$res" = "$4" ]
  [ "$log" = "$5" ]
  if [ "$calls" = 1 ]; then [ ! -e "$scenario.tcg.log" ]; fi
  printf 'PASS: %s (calls=%s rc=%s result=%s)\n' "$scenario" "$calls" "$rc" "$res"
}

check_case timeout 1 137 MOUNT_HANG timeout.log
grep -q '^first$' timeout.log
check_case empty_timeout 1 137 'NOBOOT(超时90s)' empty_timeout.log
check_case fallback 2 0 MOUNTED fallback.tcg.log
grep -q 'invalid accelerator hvf' fallback.log
grep -q '^second$' fallback.tcg.log
check_case fallback_timeout 2 137 'NOBOOT(rc=137)' fallback_timeout.tcg.log
grep -q 'invalid accelerator hvf' fallback_timeout.log
check_case unknown 1 42 'NOBOOT(rc=42)' unknown.log
check_case guest_failure 1 1 MOUNT_FAILED guest_failure.log
check_case success 1 0 MOUNTED success.log
printf 'PASS: 7 offline runner cases; no QEMU or device calls\n'
