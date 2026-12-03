#!/bin/bash
# 逐镜像 KASAN 复现：qemu-system-aarch64，日志入 results/
# 用法: ./run_tests.sh [镜像...]（无参数 = 全部 44 exFAT + 17 FAT32）
# source 本文件仅加载函数，便于不启动 QEMU 的离线回归。

run_qemu() { # $1=超时秒 $2=日志 $3=cpu $4=accel
  local t=$1 log=$2 cpu=$3 accel=$4 qpid wpid rc
  "$QEMU" -M virt -cpu "$cpu" -accel "$accel" -m 512 \
    -kernel "$KERNEL" -initrd "$INITRD" \
    -drive "file=$img,format=raw,if=virtio,readonly=on" \
    -nographic -no-reboot -append "console=ttyAMA0 oops=panic panic=1 fstype=$fstype" \
    > "$log" 2>&1 &
  qpid=$!
  # QEMU 自己处理 SIGALRM，使用独立 watchdog 发送 SIGKILL。
  ( sleep "$t"; kill -9 "$qpid" 2>/dev/null ) &
  wpid=$!
  wait "$qpid"; rc=$?
  kill "$wpid" 2>/dev/null
  return "$rc"
}

get_res() {
  res="$(sed -n 's/.*RESULT=\([A-Z_]*\).*/\1/p' "$log" | head -1)"
  [ -n "$res" ] || res="${1:-NOBOOT?}"
}

hvf_startup_failed() {
  # 只对明确的 HVF/host CPU 启动错误重试；未知非零退出不当作加速器故障。
  LC_ALL=C grep -Eiq \
    'qemu-system-[^:]+:.*(invalid accelerator hvf|failed to initialize hvf|Error: hv_vm_create|Error: HV_ERROR|HVF is not supported|CPU type .host. requires (HVF|KVM))|^Error: (hv_vm_create|HV_ERROR)' \
    "$1"
}

run_attempts() { # 设置 log（最终选用日志）、rc、res，保留首次日志
  local first_log=$1
  log=$first_log
  if run_qemu 90 "$log" host hvf; then
    rc=0
    get_res
    return
  else
    rc=$?
  fi
  if [ "$rc" -eq 137 ]; then
    # 保留首轮日志中的 RESULT；超时绝不触发 TCG 重跑。
    get_res 'NOBOOT(超时90s)'
  elif hvf_startup_failed "$log"; then
    # 失败日志保留在 *.log，TCG 另写 *.tcg.log，避免覆盖首轮证据。
    log="${first_log%.log}.tcg.log"
    if run_qemu 180 "$log" cortex-a57 tcg; then
      rc=0
    else
      rc=$?
    fi
    get_res "NOBOOT(rc=$rc)"
  else
    get_res "NOBOOT(rc=$rc)"
  fi
}

main() {
  set -uo pipefail
  cd "$(dirname "$0")" || return 1
  KERNEL=linux-5.7/arch/arm64/boot/Image
  INITRD=initramfs.cpio.gz
  QEMU=qemu-system-aarch64
  mkdir -p results
  [ -f "$KERNEL" ] || { echo "先跑 ./build.sh"; return 1; }
  if [ $# -eq 0 ]; then
    targets=(../images_exfat/*.img ../images_fat32/*.img)
  else
    targets=("$@")
  fi
  echo "共 ${#targets[@]} 张镜像"
  SUMMARY=results/_summary.txt
  [ $# -eq 0 ] && : > "$SUMMARY"
  for img in "${targets[@]}"; do
    name=$(basename "$img" .img)
    case "$img" in
      *fat32*) fstype=vfat ;;
      *)       fstype=exfat ;;
    esac
    printf "%-32s " "$name"
    run_attempts "results/$name.log"
    grep -q 'LS_DONE=TIMEOUT' "$log" && res="$res+LS_HANG"
    grep -q 'CAT_DONE=TIMEOUT' "$log" && res="$res+CAT_HANG"
    kas=$(grep -cE 'KASAN:|BUG: KASAN|Unable to handle kernel|Internal error: Oops' "$log")
    echo "=> $res  kasan=$kas"
    echo "$name $res kasan=$kas" >> "$SUMMARY"
  done
  echo "--- 汇总 results/_summary.txt ---"
  cat "$SUMMARY"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
