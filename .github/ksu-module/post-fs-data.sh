#!/system/bin/sh
MODDIR=${0%/*}
LOG=/data/local/tmp/airdrop-wondertap-postfs.log
exec >>"$LOG" 2>&1
set -x

EXPECTED=$(cat "$MODDIR/kernel.release" 2>/dev/null)
ACTUAL=$(uname -r)
if [ -z "$EXPECTED" ] || [ "$ACTUAL" != "$EXPECTED" ]; then
    echo "kernel mismatch: expected=$EXPECTED actual=$ACTUAL; disabling module"
    touch "$MODDIR/disable"
    exit 1
fi

echo "Kernel release verified: $ACTUAL; WonderTap modules were prepared during preinit"

