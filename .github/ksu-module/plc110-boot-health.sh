#!/system/bin/sh

# @brief Check the cellular services needed to confirm the PLC110 WLAN boot.
# @return Zero when the RIL is running and an available SIM has service.
plc110_cellular_ready() {
    [ "$(getprop init.svc.vendor.ril-daemon-mtk)" = running ] || return 1
    plc110_sim=$(getprop gsm.sim.state)
    case ",$plc110_sim," in
        *,UNKNOWN,*|*,NOT_READY,*|*,CARD_IO_ERROR,*|*,CARD_RESTRICTED,*|,,) return 1 ;;
        *,READY,*|*,LOADED,*) ;;
        *,ABSENT,*|*,PIN_REQUIRED,*|*,PUK_REQUIRED,*|*,NETWORK_LOCKED,*) return 0 ;;
        *) return 1 ;;
    esac
    case "$(settings get global airplane_mode_on 2>/dev/null)" in
        1) return 0 ;;
        0) ;;
        *) return 1 ;;
    esac
    # Restrict the check to current service states and avoid logging registry details.
    timeout 5 dumpsys telephony.registry 2>/dev/null |
        grep -E '^[[:space:]]*mServiceState=' |
        grep -qE 'm(Voice|Data)RegState=0\(IN_SERVICE\)'
}

# @brief Require consecutive successful boot checks before confirming the provider.
# @param predicate Shell function or command that checks current boot readiness.
# @return Zero when six consecutive checks pass, or one when the limit is reached.
plc110_wait_for_stable_boot() {
    [ "$#" -gt 0 ] || return 1
    plc110_attempts=0
    plc110_stable=0
    while [ "$plc110_attempts" -lt 24 ]; do
        if "$@"; then
            plc110_stable=$((plc110_stable + 1))
            [ "$plc110_stable" -lt 6 ] || return 0
        else
            plc110_stable=0
        fi
        plc110_attempts=$((plc110_attempts + 1))
        [ "$plc110_attempts" -ge 24 ] || sleep 5
    done
    return 1
}
