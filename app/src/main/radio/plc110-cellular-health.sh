#!/system/bin/sh

# @brief Check the RIL service or the PLC110 MediaTek RIL process and CCCI state.
# @return Zero when the radio interface is ready.
plc110_ril_ready() {
    md_state=$(getprop vendor.ril.md_status_from_ccci)
    case "$md_state" in
        ''|ready) ;;
        *) return 1 ;;
    esac
    [ "$(getprop init.svc.vendor.ril-daemon-mtk)" != running ] || return 0
    [ "$md_state" = ready ] &&
        [ "$(getprop init.svc.ccci_mdinit)" = running ] &&
        [ "$(getprop init.svc.mtk-modem-daemon-0)" = running ] &&
        pidof mtkfusionrild >/dev/null 2>&1
}

# @brief Check the cellular transport without changing any device settings.
# @return Zero when the transport is available or airplane mode is enabled.
plc110_cellular_alive() {
    # @brief Airplane mode can intentionally stop the cellular transport.
    [ "$(settings get global airplane_mode_on 2>/dev/null)" != 1 ] || return 0
    plc110_ril_ready || return 1
    for service in init.svc.ccci_mdinit init.svc.mtk-modem-daemon-0; do
        case "$(getprop "$service")" in
            ''|running) ;;
            *) return 1 ;;
        esac
    done
    case "$(getprop gsm.version.baseband)" in
        ''|unknown|UNKNOWN|N/A) return 1 ;;
    esac
    case ",$(getprop gsm.sim.state)," in
        *",CARD_IO_ERROR,"*|*",CARD_RESTRICTED,"*) return 1 ;;
        *",READY,"*|*",LOADED,"*) return 0 ;;
        *",UNKNOWN,"*|*",NOT_READY,"*) return 1 ;;
        *",ABSENT,"*|*",PIN_REQUIRED,"*|*",PUK_REQUIRED,"*|*",NETWORK_LOCKED,"*) return 0 ;;
        *) return 1 ;;
    esac
}

plc110_cellular_alive
