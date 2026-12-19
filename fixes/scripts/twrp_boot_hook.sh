#!/system/bin/sh
# adb10 TWRP boot hook: input rescan, CPU temp, RTC time restore/persist, live fake battery (QBG vadc + iin) + health HAL restart on change
T=/system/bin/toybox
D=/system/bin
FL=/tmp/fake_ps/battery
OFFFILE=/metadata/twrp_time_offset
IIO=/sys/bus/iio/devices/iio:device0

$T sleep 8

# --- CPU temperature: bind a real CPU thermal zone over thermal_zone0/temp
CPUZ=
for z in /sys/class/thermal/thermal_zone*; do
  t=$($T cat $z/type 2>/dev/null)
  case "$t" in
    cpuss-0|cpu-0-0|cpu-0|cpu-0-0-0) CPUZ=$z; break;;
  esac
done
if [ -z "$CPUZ" ]; then
  for z in /sys/class/thermal/thermal_zone*; do
    t=$($T cat $z/type 2>/dev/null)
    case "$t" in *cpu*|*cpuss*) CPUZ=$z; break;; esac
  done
fi
if [ -n "$CPUZ" ] && [ "$CPUZ" != /sys/class/thermal/thermal_zone0 ]; then
  $T mount --bind $CPUZ/temp /sys/class/thermal/thermal_zone0/temp 2>/dev/null
fi

# --- time: locate metadata partition dynamically (UFS LUN enumeration order can change across boots),
#     mount it f2fs, and apply saved RTC->real offset if RTC itself is not valid
META=
MOUNTED=
find_meta() {
  for p in /sys/class/block/sd*; do
    if $T grep -q "^PARTNAME=metadata$" $p/uevent 2>/dev/null; then
      b=${p##*/}
      if [ -b /dev/block/$b ]; then META=/dev/block/$b; return 0; fi
    fi
  done
  return 1
}
ensure_meta() {
  $T grep -q " /metadata " /proc/mounts 2>/dev/null && return 0
  $T mkdir -p /metadata 2>/dev/null
  if [ -z "$META" ]; then find_meta || return 1; fi
  $T mount -t f2fs -o rw $META /metadata 2>/dev/null
  $T grep -q " /metadata " /proc/mounts 2>/dev/null
}
apply_time() {
  RTC=$($T cat /sys/class/rtc/rtc0/since_epoch 2>/dev/null | $T head -n 1)
  RTC=${RTC%%[!0-9]*}
  if [ -n "$RTC" ] && [ "$RTC" -lt 1704067200 ] && [ -f $OFFFILE ]; then
    OFF=$($T cat $OFFFILE 2>/dev/null | $T head -n 1)
    OFF=${OFF%%[!0-9]*}
    if [ -n "$OFF" ]; then
      NEW=$((RTC + OFF))
      if [ "$NEW" -ge 1704067200 ] && [ "$NEW" -lt 2000000000 ]; then
        $T date -u -s @$NEW >/dev/null 2>&1
      fi
    fi
  fi
}
i=0
while [ $i -lt 12 ]; do
  if ensure_meta; then MOUNTED=1; break; fi
  $T sleep 1
  i=$((i+1))
done
if [ -n "$MOUNTED" ]; then apply_time; fi

# --- fake battery power_supply from vbat thermal zone (mV)
VZ=
for z in /sys/class/thermal/thermal_zone*; do
  t=$($T cat $z/type 2>/dev/null)
  if [ "$t" = "vbat" ]; then VZ=$z; break; fi
done
$T mkdir -p /tmp/fake_ps/battery
echo Battery > $FL/type
echo 1 > $FL/present
echo Discharging > $FL/status
echo 100 > $FL/capacity
echo 3600000 > $FL/voltage_now
echo 300 > $FL/temp
if ! $T grep -q " /sys/class/power_supply " /proc/mounts 2>/dev/null; then
  $T mount --bind /tmp/fake_ps /sys/class/power_supply 2>/dev/null
fi

read_uv() {
  v=$($T cat $IIO/in_voltage_pm8550b_vbat_sns_qbg_input 2>/dev/null)
  case "$v" in ''|*[!0-9]*) ;; *) echo "$v"; return;; esac
  v=$($T cat $VZ/temp 2>/dev/null)
  case "$v" in ''|*[!0-9]*) echo 3700000; return;; esac
  echo $((v * 1000))
}

capof() {
  $D/awk -v uv="$1" 'BEGIN{
    v = uv / 1000;
    split("3400 3500 3600 3700 3800 3900 4000 4100 4200 4300 4400", vs, " ");
    split("0 5 12 22 35 50 65 78 88 95 100", pc, " ");
    if (v <= vs[1]) { print 0; exit }
    if (v >= vs[11]) { print 100; exit }
    for (i = 1; i < 11; i++) if (v <= vs[i+1]) { printf "%d\n", pc[i] + (pc[i+1] - pc[i]) * (v - vs[i]) / (vs[i+1] - vs[i]); exit }
    print 50;
  }'
}

CUR_C=15
CUR_ST=Discharging
update_batt() {
  uv=$(read_uv)
  case "$uv" in ''|*[!0-9]*) uv=3700000;; esac
  c=$(capof "$uv")
  case "$c" in ''|*[!0-9]*) c=50;; esac
  iin=$($T cat $IIO/in_current_pm8550b_iin_fb_input 2>/dev/null)
  case "$iin" in ''|*[!0-9]*) iin=0;; esac
  if [ "$iin" -ge 100000 ]; then st=Charging; else st=Discharging; fi
  CUR_C=$c
  CUR_ST=$st
  echo "$c" > $FL/capacity
  echo "$st" > $FL/status
  echo "$uv" > $FL/voltage_now
  echo 300 > $FL/temp
}
LAST_C=
LAST_ST=
SINCE_RESTART=0
restart_health() {
  $D/toolbox setprop ctl.stop twrp_health >/dev/null 2>&1
  $T sleep 1
  $D/toolbox setprop ctl.start twrp_health >/dev/null 2>&1
}
update_batt
LAST_C=$CUR_C
LAST_ST=$CUR_ST

# --- input rescan (same timing as adb8)
$T touch /dev/input
$T sleep 6
$T touch /dev/input

# --- start health HAL (after fake battery is in place and servicemanager is up)
if [ -z "$($T pidof servicemanager 2>/dev/null)" ]; then
  $D/toolbox setprop ctl.start servicemanager >/dev/null 2>&1
fi
$T sleep 1
$D/toolbox setprop ctl.start twrp_health >/dev/null 2>&1

# --- background loop: refresh fake battery & persist RTC->real time offset once clock is valid
while true; do
  $T sleep 10
  SINCE_RESTART=$((SINCE_RESTART+1))
  update_batt
  if [ "$CUR_C" != "$LAST_C" ] || [ "$CUR_ST" != "$LAST_ST" ]; then
    if [ "$SINCE_RESTART" -ge 3 ]; then
      LAST_C=$CUR_C
      LAST_ST=$CUR_ST
      SINCE_RESTART=0
      restart_health
    fi
  fi
  if $T grep -q " /metadata " /proc/mounts 2>/dev/null; then
    MOUNTED=1
  else
    MOUNTED=
    if ensure_meta; then
      MOUNTED=1
      apply_time
    fi
  fi
  RTC=$($T cat /sys/class/rtc/rtc0/since_epoch 2>/dev/null | $T head -n 1)
  RTC=${RTC%%[!0-9]*}
  NOW=$($T date -u +%s 2>/dev/null)
  NOW=${NOW%%[!0-9]*}
  if [ -n "$RTC" ] && [ -n "$NOW" ]; then
    if [ "$RTC" -lt 1704067200 ] && [ "$NOW" -ge 1704067200 ] && [ "$NOW" -lt 2000000000 ]; then
      NOFF=$((NOW - RTC))
      if [ -n "$MOUNTED" ]; then
        OLD=$($T cat $OFFFILE 2>/dev/null | $T head -n 1)
        if [ "$OLD" != "$NOFF" ]; then
          echo "$NOFF" > $OFFFILE
        fi
      fi
    elif [ "$RTC" -ge 1704067200 ] && [ -n "$MOUNTED" ]; then
      if [ -f $OFFFILE ]; then $T rm -f $OFFFILE 2>/dev/null; fi
    fi
  fi
done
