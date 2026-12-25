#!/system/bin/sh
set -u
D=/data/adb/o13
S=/data/adb/owly/plc110-network
# The AWDL interface MTU is 1450; 1344 fits with IPv6 and maximum TCP options.
PLC110_AWDL_TCP_MSS=1344
mkdir -p "$S"

case "${1:-}" in
    prepare)
        # @brief Do not start the project radio while cellular transport is unavailable.
        if ! timeout 8 sh "$D/bin/plc110-cellular-health.sh"; then
            echo "PLC110 cellular transport unavailable"
            exit 78
        fi
        channel=${PLC110_RADIO_CHANNEL:-}
        case "$channel" in
            6|44|149) ;;
            *) echo "PLC110 radio channel is missing or unsupported: $channel"; exit 2 ;;
        esac
        frequency=5745
        [ "$channel" = 6 ] && frequency=2437
        [ "$channel" = 44 ] && frequency=5220
        echo "PLC110 radio channel $channel ($frequency MHz)"
        sh "$D/bin/plc110-radio-ready.sh" "$D/kernel/mtk_wonder_dev.ko" "$D/kernel/wonder.ko" || exit 78
        PLC110_SESSION=1 WONDER_CHANNEL="$channel" sh "$D/bin/stack.sh" up
        rc=$?
        [ "$rc" = 0 ] || exit "$rc"
        iw dev wonder0 set freq "$frequency" HT20
        ;;
    network)
        [ -e /sys/class/net/awdl0 ] || exit 1
        ip6tables -I INPUT 1 -i awdl0 -p tcp --dport 8771 -j ACCEPT || exit 1
        : > "$S/input"
        ip6tables -t mangle -I OUTPUT 1 -o awdl0 -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --set-mss "$PLC110_AWDL_TCP_MSS" || exit 1
        : > "$S/mss"
        ip -6 route replace fe80::/64 dev awdl0 table 9001 || exit 1
        : > "$S/route"
        ip -6 rule add pref 9001 oif awdl0 lookup 9001 || exit 1
        : > "$S/rule"
        ;;
    down)
        [ ! -f "$S/rule" ] || ip -6 rule del pref 9001 oif awdl0 lookup 9001 2>/dev/null
        [ ! -f "$S/route" ] || ip -6 route del fe80::/64 dev awdl0 table 9001 2>/dev/null
        [ ! -f "$S/mss" ] || ip6tables -t mangle -D OUTPUT -o awdl0 -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --set-mss "$PLC110_AWDL_TCP_MSS" 2>/dev/null
        [ ! -f "$S/input" ] || ip6tables -D INPUT -i awdl0 -p tcp --dport 8771 -j ACCEPT 2>/dev/null
        rm -f "$S/rule" "$S/route" "$S/mss" "$S/input"
        PLC110_SESSION=1 sh "$D/bin/stack.sh" down
        ;;
    *) exit 2 ;;
esac
