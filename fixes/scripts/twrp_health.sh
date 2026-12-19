#!/system/bin/sh
T=/system/bin/toybox
i=0
while [ $i -lt 60 ]; do
  if [ -n "$($T pidof servicemanager 2>/dev/null)" ]; then break; fi
  $T sleep 1
  i=$((i+1))
done
$T sleep 1
export LD_LIBRARY_PATH=/system/etc/healthlib64:/system/lib64
exec /system/bin/hw/android.hardware.health-service.qti_recovery
