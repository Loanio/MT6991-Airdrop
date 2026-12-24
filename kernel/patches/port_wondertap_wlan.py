#!/usr/bin/env python3
"""Port isolated WonderTap WLAN changes from the A16 tree onto the A15 tree."""

from __future__ import annotations

import argparse
import difflib
import re
import shutil
from pathlib import Path


FEATURE = re.compile(r"WonderTap|WONDER(?:TAP)?|wondertap|wonder|_WON(?:_|\b)|won[A-Z][A-Za-z0-9_]*|nicRxHandleWonPkt")
REQUIRED_FILES = (
    "Kbuild.main",
    "include/config.h",
    "include/precomp.h",
    "include/nic/adapter.h",
    "include/nic/wlan_def.h",
    "os/linux/gl_wondertap.c",
    "os/linux/include/gl_wondertap.h",
)


def wonder_action_routed(source: str) -> bool:
    """Check that the port dispatches only matching AWDL actions to Wonder."""
    return re.search(
        r"if\s*\(\s*prAdapter->fgIsWONRunning\s*&&\s*prAdapter->fgIsWONRegistered\s*\)\s*\{"
        r"[\s\S]*?EQUAL_MAC_ADDR\s*\(\s*prHdr->aucAddr3\s*,\s*aucAwdlBssid\s*\)\s*\)\s*\{\s*"
        r"wonRxProcessActionFrame\s*\(\s*prAdapter\s*,\s*prSwRfb\s*\)\s*;\s*"
        r"return\s+WLAN_STATUS_PENDING\s*;\s*\}",
        source,
        re.S,
    ) is not None


def route_wonder_action_frames(path: Path) -> None:
    """Deliver AWDL action frames to Wonder before ordinary Wi-Fi handlers consume them."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    match = re.search(r"\bnicRxProcessActionFrame\s*\([^;{}]*\)\s*\{", source, re.S)
    if match is None:
        raise SystemExit("Cannot locate nicRxProcessActionFrame")
    start = match.end()
    depth = 1
    end = start
    while end < len(source) and depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    if depth:
        raise SystemExit("Unclosed nicRxProcessActionFrame")
    body = source[start:end - 1]
    old = ("#if CFG_SUPPORT_WONDERTAP\n"
           "\tif (prAdapter->fgIsWONRegistered) {\n"
           "\t\twonRxProcessActionFrame(prAdapter, prSwRfb);\n"
           "\t\treturn WLAN_STATUS_PENDING;\n"
           "\t}\n#endif\n")
    anchor = "\tif (nicIsUnprotectedRobustActionFrame(prAdapter, prSwRfb)) {"
    if body.count(old) != 1 or body.count(anchor) != 1:
        raise SystemExit("Unexpected Wonder action-frame dispatch")
    dispatch = """#if CFG_SUPPORT_WONDERTAP
\tif (prAdapter->fgIsWONRunning && prAdapter->fgIsWONRegistered) {
\t\tstatic const uint8_t aucAwdlBssid[MAC_ADDR_LEN] = {
\t\t\t0x00, 0x25, 0x00, 0xff, 0x94, 0x73
\t\t};
\t\tstruct WLAN_MAC_HEADER *prHdr = prSwRfb->pvHeader;

\t\t/* AWDL uses its own BSSID and has no infrastructure STA record. */
\t\tif (EQUAL_MAC_ADDR(prHdr->aucAddr3, aucAwdlBssid)) {
\t\t\twonRxProcessActionFrame(prAdapter, prSwRfb);
\t\t\treturn WLAN_STATUS_PENDING;
\t\t}
\t}
#endif

"""
    body = body.replace(old, "", 1).replace(anchor, dispatch + anchor, 1)
    source = source[:start] + body + source[end - 1:]
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


# Raw AWDL QoS frames have an 802.11 header, so Ethernet classification would
# interpret the beginning of the BSSID as an 802.3 length.
WONDER_DATA_TX_CLASSIFIER = """#if CFG_SUPPORT_WONDERTAP
	if (GLUE_TEST_PKT_FLAG(prPacket, ENUM_PKT_802_11) &&
	    IS_BSS_INDEX_WON(prAdapter, GLUE_GET_PKT_BSS_IDX(prPacket))) {
		uint8_t *pucFrame = NULL;
		uint32_t u4FrameLen = kalQueryPacketLength(prPacket);

		kalGetPacketBuf(prPacket, &pucFrame);
		/* The project emits three-address QoS data without HT control. */
		if (!pucFrame || u4FrameLen < 26 || u4FrameLen > 0xffff ||
		    pucFrame[0] != 0x88 || (pucFrame[1] & 0x83) ||
		    (pucFrame[24] & 0x0f) > 7)
			return FALSE;

		GLUE_GET_PKT_PRIVATE_COMMON_DATA(prPacket)->u2Flag = BIT(ENUM_PKT_802_11);
		GLUE_SET_PKT_TID(prPacket, pucFrame[24] & 0x0f);
		GLUE_SET_PKT_HEADER_LEN(prPacket, 26);
		GLUE_SET_PKT_FRAME_LEN(prPacket, u4FrameLen);
		GLUE_SET_PKT_ARRIVAL_TIME(prPacket, kalGetTimeTick());
		return TRUE;
	}
#endif

"""


def patch_wonder_data_tx(wlan_path: Path, tx_path: Path) -> None:
    """Preserve raw AWDL data headers through classification and TX descriptor setup."""
    wlan = wlan_path.read_text(encoding="utf-8", errors="surrogateescape")
    tx = tx_path.read_text(encoding="utf-8", errors="surrogateescape")

    def replace_in_function(source: str, name: str, old: str, new: str) -> str:
        """Replace one anchor inside a pinned function, rejecting unexpected layouts."""
        start = source.index(name)
        end = source.index("\n}", start) + 2
        body = source[start:end]
        if body.count(old) != 1:
            raise SystemExit("Unexpected PLC110 TX layout in " + name)
        return source[:start] + body.replace(old, new, 1) + source[end:]

    wlan = replace_in_function(
        wlan, "u_int8_t wlanProcessTxFrame(",
        "\tif (kalQoSFrameClassifierAndPacketInfo(",
        WONDER_DATA_TX_CLASSIFIER + "\tif (kalQoSFrameClassifierAndPacketInfo(",
    )
    old = ("\tkalGetEthDestAddr(prAdapter->prGlueInfo, prPacket,\n"
           "\t\t\t  prMsduInfo->aucEthDestAddr);")
    new = """#if CFG_SUPPORT_WONDERTAP
	if (GLUE_TEST_PKT_FLAG(prPacket, ENUM_PKT_802_11) &&
	    IS_BSS_INDEX_WON(prAdapter, GLUE_GET_PKT_BSS_IDX(prPacket))) {
		uint8_t *pucFrame = NULL;

		kalGetPacketBuf(prPacket, &pucFrame);
		if (!pucFrame || kalQueryPacketLength(prPacket) < 26)
			return FALSE;
		COPY_MAC_ADDR(prMsduInfo->aucEthDestAddr, pucFrame + 4);
	} else
#endif
"""
    new += old
    start = tx.index("u_int8_t nicTxFillMsduInfo(")
    end = tx.index("\n}", start) + 2
    body = tx[start:end]
    if body.count(old) == 1:
        tx = replace_in_function(tx, "u_int8_t nicTxFillMsduInfo(", old, new)
    elif not ("IS_BSS_INDEX_WON" in body and
              "COPY_MAC_ADDR(prMsduInfo->aucEthDestAddr," in body and
              "prWlanHeader->aucAddr1" in body):
        raise SystemExit("Unexpected PLC110 TX destination layout")
    old = "\t/* Add dummy Tx done */"
    new = """#if CFG_SUPPORT_WONDERTAP
	if (GLUE_TEST_PKT_FLAG(prPacket, ENUM_PKT_802_11) &&
	    IS_BSS_INDEX_WON(prAdapter, GLUE_GET_PKT_BSS_IDX(prPacket))) {
		prMsduInfo->fgIs802_11 = TRUE;
		prMsduInfo->fgIs802_3 = FALSE;
	}
#endif

""" + old
    tx = replace_in_function(tx, "u_int8_t nicTxFillMsduInfo(", old, new)
    wlan_path.write_bytes(wlan.encode("utf-8", errors="surrogateescape"))
    tx_path.write_bytes(tx.encode("utf-8", errors="surrogateescape"))


def patch_wonder_bulk_rate(path: Path) -> None:
    """Request a conservative OFDM rate for eligible raw Wonder data descriptors."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    include = '#include "precomp.h"'
    if source.count(include) != 1:
        raise SystemExit("Unexpected TX descriptor includes")
    counter = """
#if CFG_SUPPORT_WONDERTAP
#include <linux/atomic.h>
#include <linux/module.h>

static atomic64_t plc110_won_bulk_rate = ATOMIC64_INIT(0);

/**
 * @brief Read the number of Wonder bulk descriptors requesting OFDM 24 Mb/s.
 * @param buf Kernel output buffer.
 * @param kp Read-only parameter containing the counter.
 * @return Number of bytes written.
 */
static int plc110_won_bulk_rate_get(char *buf, const struct kernel_param *kp)
{
\treturn scnprintf(buf, 32, "%lld\\n", (long long)atomic64_read(kp->arg));
}

static const struct kernel_param_ops plc110_won_bulk_rate_ops = {
\t.get = plc110_won_bulk_rate_get,
};
module_param_cb(plc110_won_bulk_rate, &plc110_won_bulk_rate_ops,
\t&plc110_won_bulk_rate, 0444);
#endif
"""
    source = source.replace(include, include + counter, 1)
    signature = "void nic_txd_v3_set_pkt_fixed_rate_option("
    start = source.index(signature)
    end = source.index("\n}", start) + 2
    body = source[start:end]
    anchor = "\tucSpeIdx = getSpeIdx(prAdapter, prMsduInfo);\n"
    if body.count(anchor) != 1 or "case RATE_OFDM_24M:" not in body:
        raise SystemExit("Unexpected Connac3x fixed-rate layout")
    selection = """
#if CFG_SUPPORT_WONDERTAP
	/*
	 * Use the classified MSDU metadata. Internal management packets can
	 * contain a raw buffer instead of an skb in prPacket.
	 */
	if (ucSpeIdx == 0 && prMsduInfo->ucRateMode == MSDU_RATE_MODE_MANUAL_DESC &&
	    prMsduInfo->eSrc == TX_PACKET_OS &&
	    prMsduInfo->ucPacketType == TX_PACKET_TYPE_DATA &&
	    prMsduInfo->ucStaRecIndex == STA_REC_INDEX_BMCAST &&
	    prMsduInfo->fgIs802_11 && prMsduInfo->ucMacHeaderLength == 26 &&
	    prMsduInfo->u2FrameLength >= 512 &&
	    IS_BSS_INDEX_WON(prAdapter, prMsduInfo->ucBssIndex) &&
	    !IS_BMCAST_MAC_ADDR(prMsduInfo->aucEthDestAddr) &&
	    (u2RateCode == RATE_CCK_1M_LONG || u2RateCode == RATE_OFDM_6M ||
	     u2RateCode == RATE_OFDM_12M || u2RateCode == RATE_OFDM_18M)) {
		struct BSS_INFO *prWonBssInfo = GET_BSS_INFO_BY_INDEX(
			prAdapter, prMsduInfo->ucBssIndex);

		if (prWonBssInfo && prWonBssInfo->eBand == BAND_2G4 &&
		    prWonBssInfo->u4CoexPhyRateLimit == 0) {
			u2RateCode = RATE_OFDM_24M;
			atomic64_inc(&plc110_won_bulk_rate);
		}
	}
#endif
"""
    body = body.replace(anchor, anchor + selection, 1)
    source = source[:start] + body + source[end:]
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


def use_wonder_peer_tx(path: Path) -> None:
    """Use a live MTK peer STA for Wonder unicast and retain BMC fallback."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    start = source.index("void qmDetermineStaRecIndex(")
    anchor = "\tswitch (prBssInfo->eCurrentOPMode) {"
    pos = source.index(anchor, start)
    insert = """#if CFG_SUPPORT_WONDERTAP
\tif (IS_BSS_INDEX_WON(prAdapter, prMsduInfo->ucBssIndex) &&
\t    prMsduInfo->fgIs802_11) {
\t\tstruct STA_RECORD *prWonStaRec;

\t\tif (IS_BMCAST_MAC_ADDR(prMsduInfo->aucEthDestAddr)) {
\t\t\tprMsduInfo->ucStaRecIndex = STA_REC_INDEX_BMCAST;
\t\t\treturn;
\t\t}
\t\tprWonStaRec = cnmGetStaRecByAddress(prAdapter,
\t\t\tprMsduInfo->ucBssIndex, prMsduInfo->aucEthDestAddr);
\t\tif (prWonStaRec && prWonStaRec->fgIsInUse)
\t\t\tprMsduInfo->ucStaRecIndex = prWonStaRec->ucIndex;
\t\telse
\t\t\tprMsduInfo->ucStaRecIndex = STA_REC_INDEX_BMCAST;
\t\treturn;
\t}
#endif
"""
    source = source[:pos] + insert + source[pos:]
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))

def allow_wonder_peer_tx(path: Path) -> None:
    """Enable TX only after state 3, matching the MTK Wonder OID path."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    start = source.index("uint32_t wonPeerAddImpl(")
    end = source.index("\nuint32_t wonPeerAddOid(", start)
    body = source[start:end]
    if "qmSetStaRecTxAllowed(prAdapter, prStaRec, TRUE);" in body:
        return
    state = "\t\tcnmStaRecChangeState(prAdapter, prStaRec,\n\t\t\tSTA_STATE_3);"
    setup = "\t\twonSetupStaRec(prAdapter, prStaRec);"
    if body.count(state) != 1 or body.count(setup) != 1:
        raise SystemExit("Unexpected Wonder peer setup/state layout")
    body = body.replace(setup, "", 1)
    body = body.replace(state, state + "\n\t\tqmSetStaRecTxAllowed(prAdapter, prStaRec, TRUE);\n" + setup, 1)
    source = source[:start] + body + source[end:]
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))

def map_wonder_sta_connection(path: Path) -> None:
    """Translate Wonder STA records to the firmware's Wonder connection type."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    start = source.index("uint32_t nicUniCmdStaRecConnType(")
    end = source.index("\nuint32_t nicUniCmdStaRecTagBasic(", start)
    body = source[start:end]
    if "STA_TYPE_WON" in body:
        return
    anchor = "\tDBGLOG(NIC, ERROR, \"wrong sta_type=%d\\n\", legacy_sta_type);"
    if body.count(anchor) != 1:
        raise SystemExit("Cannot locate firmware STA connection mapping")
    branch = "#if CFG_SUPPORT_WONDERTAP\n\telse if (legacy_sta_type == STA_TYPE_WON)\n\t\treturn CONNECTION_WON;\n#endif\n"
    body = body.replace(anchor, branch + anchor)
    path.write_bytes((source[:start] + body + source[end:]).encode(
        "utf-8", errors="surrogateescape"))


def renew_wonder_channel_grant(path: Path) -> None:
    """Renew the PLC110 Wonder channel request while its BSS remains active.

    The grant interval is supplied by CNM. The original Wonder timeout only
    releases the request, leaving later traffic without a renewed request.
    """
    source = path.read_text(encoding="utf-8", errors="surrogateescape")

    def replace_in_function(name: str, old: str, new: str) -> None:
        """Replace one exact fragment in a pinned driver function."""
        nonlocal source
        start = source.index(name)
        end = source.index("\n}", start) + 2
        body = source[start:end]
        if body.count(old) != 1:
            raise SystemExit("Unexpected Wonder channel layout in " + name)
        source = source[:start] + body.replace(old, new, 1) + source[end:]

    # Insert constants immediately before their first use.
    start = source.index("void wonFsmRunEventTimeout(")
    if "PLC110_WON_LEASE_MS" in source:
        raise SystemExit("Wonder channel renewal was already applied")
    source = (source[:start] +
              "/** @brief Maximum requested Wonder channel interval in milliseconds. */\n"
              "#define PLC110_WON_LEASE_MS 2000U\n"
              "/** @brief Maximum delay before renewing a channel request. */\n"
              "#define PLC110_WON_RENEW_MS 1500U\n\n" + source[start:])

    replace_in_function(
        "static void wonStartBssReqCh(",
        "prChnlReqInfo->u4MaxInterval = 500; /* ms */",
        "prChnlReqInfo->u4MaxInterval = PLC110_WON_LEASE_MS;",
    )
    release = """\t\tif (prWonChnlReqInfo->fgIsChannelRequested)
\t\t\twonFuncReleaseCh(prAdapter, ucBssIndex,
\t\t\t\tprWonChnlReqInfo);
"""
    replace_in_function(
        "void wonFsmRunEventTimeout(", release,
        release + """
\t\t/* Renew only a live Wonder BSS; IDLE must remain stopped. */
\t\tif (prWonRoleFsmInfo->eCurrentState == WON_ROLE_STATE_NORMAL_TR &&
\t\t    prAdapter->fgIsWONRunning && IS_BSS_ACTIVE(prWonBssInfo)) {
\t\t\twonFuncAcquireCh(prAdapter, ucBssIndex, prWonChnlReqInfo);
\t\t\tcnmTimerStartTimer(prAdapter,
\t\t\t\t&(prWonRoleFsmInfo->rWonFsmTimeoutTimer),
\t\t\t\tPLC110_WON_LEASE_MS);
\t\t}
""",
    )
    grant = "\tnicUpdateBssEx(prAdapter, prMsgChGrant->ucBssIndex, FALSE);"
    replace_in_function(
        "void wonChGrant(",
        grant,
        grant + """

\t/* Renew before the interval granted by CNM expires. */
\tif (prAdapter->fgIsWONRunning && prMsgChGrant->u4GrantInterval >= 100) {
\t\tstruct WON_ROLE_FSM_INFO *role =
\t\t\tWON_ROLE_INDEX_2_ROLE_FSM_INFO(prAdapter, WON_DEFAULT_INDEX);

\t\tif (role && role->ucBssIndex == prMsgChGrant->ucBssIndex &&
\t\t    role->eCurrentState == WON_ROLE_STATE_NORMAL_TR &&
\t\t    role->rChnlReqInfo.fgIsChannelRequested &&
\t\t    role->rChnlReqInfo.ucSeqNumOfChReq == prMsgChGrant->ucTokenID) {
\t\t\tuint32_t delay = prMsgChGrant->u4GrantInterval / 2;

\t\t\tif (delay > PLC110_WON_RENEW_MS)
\t\t\t\tdelay = PLC110_WON_RENEW_MS;
\t\t\tcnmTimerStartTimer(prAdapter, &role->rWonFsmTimeoutTimer,
\t\t\t\tdelay);
\t\t}
\t}
""",
    )
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


def disable_wonder_fixed_rate(path: Path) -> None:
    """Use firmware rate selection for WonderTap peers during PLC110 bring-up."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    start = source.index("uint32_t wondertapSetFixRate(")
    end = source.index("\nuint32_t wondertapSetFixRateByBss(", start)
    signature = source[start:source.index("{", start)]
    replacement = signature + "{\n\treturn WONDERTAP_STATUS_OK;\n}\n"
    path.write_bytes((source[:start] + replacement + source[end:]).encode(
        "utf-8", errors="surrogateescape"))



def preserve_wonder_regulatory_domain(path: Path) -> None:
    """Keep Wonder sessions from changing the platform-wide WLAN country setting."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    old = ("\t/* Country Code */\n"
           "\twondertapSetCountryCode(\n"
           "\t\tprAdapter,\n"
           "\t\tparams->country_code);")
    replacement = ("\t/* Retain the platform regulatory domain throughout the session. */")
    for name in ("static int wondertap_init(\n", "static void wondertap_deinit(\n"):
        start = source.index(name)
        end = source.index("\n}", start) + 2
        body = source[start:end]
        if body.count(old) != 1:
            raise SystemExit("Unexpected Wonder regulatory initialization layout: " + name.strip())
        source = source[:start] + body.replace(old, replacement, 1) + source[end:]
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


def defer_wonder_bss_initialization(path: Path) -> None:
    """Initialize the Wonder BSS only after the requested MAC and BSSID are available."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")

    def replace_once(text: str, old: str, new: str) -> str:
        """Replace one known vendor fragment, rejecting unexpected source layouts."""
        if text.count(old) != 1:
            raise SystemExit("Unexpected Wonder BSS initialization layout: " + old[:70])
        return text.replace(old, new, 1)

    source = replace_once(
        source,
        "static uint8_t wonFsmInit(struct ADAPTER *prAdapter, uint8_t aucMacAddr[]);",
        "static uint8_t wonFsmInit(struct ADAPTER *prAdapter, uint8_t aucMacAddr[],\n"
        "\tconst uint8_t aucBssid[]);",
    )
    source = replace_once(
        source,
        "static uint8_t wonFsmInit(\n\tstruct ADAPTER *prAdapter,\n\tuint8_t aucMacAddr[])\n{",
        "static uint8_t wonFsmInit(\n\tstruct ADAPTER *prAdapter,\n\tuint8_t aucMacAddr[],\n"
        "\tconst uint8_t aucBssid[])\n{",
    )
    source = replace_once(
        source,
        "\tCOPY_MAC_ADDR(prWonBssInfo->aucOwnMacAddr,\n\t\t      aucMacAddr);",
        "\tCOPY_MAC_ADDR(prWonBssInfo->aucOwnMacAddr,\n\t\t      aucMacAddr);\n"
        "\t/* Firmware activation must use the configured AWDL BSSID. */\n"
        "\tCOPY_MAC_ADDR(prWonBssInfo->aucBSSID, aucBssid);",
    )
    source = replace_once(
        source,
        "\tif (!IS_BSS_INDEX_WON(prAdapter,\n\t\tprNetDevPriv->ucBssIdx)) {",
        "\tif (prNetDevPriv->ucBssIdx >= MAX_BSSID_NUM ||\n"
        "\t    !IS_BSS_INDEX_WON(prAdapter, prNetDevPriv->ucBssIdx)) {",
    )
    source = replace_once(
        source,
        "\t\tprNetDevPriv->ucBssIdx =\n\t\t\twonFsmInit(prAdapter, aucMacAddr);",
        "\t\tprNetDevPriv->ucBssIdx =\n\t\t\twonFsmInit(prAdapter, aucMacAddr, params->bssid);\n"
        "\t\tif (prNetDevPriv->ucBssIdx >= MAX_BSSID_NUM)\n"
        "\t\t\treturn WONDERTAP_STATUS_FAIL;",
    )
    source = replace_once(
        source,
        "\tprNetDevPriv->ucBssIdx = wonFsmInit(prAdapter, aucIntfMac);\n"
        "\tif (prNetDevPriv->ucBssIdx == MAX_BSSID_NUM)\n"
        '\t\tDBGLOG(WON, ERROR, "wonFsmInit failed.\\n");\n'
        "\t/* Currently wpasupplicant can't support create interface. */\n"
        "\t/* so initial the corresponding data structure here. */\n"
        "\twlanBindBssIdxToNetInterface(\n"
        "\t\tprGlueInfo,\n\t\tprNetDevPriv->ucBssIdx,\n"
        "\t\t(void *) prWONInfo->aprRoleHandler);",
        "\t/* The WonderTap init callback supplies the final MAC and BSSID. */",
    )
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


def honor_wonder_20mhz(path: Path) -> None:
    """Keep the firmware BSS at 20 MHz when the caller requests that width."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    old = "\t} else if (ucMaxBandwidth >= MAX_BW_40MHZ) {"
    if source.count(old) != 1:
        raise SystemExit("Unexpected Wonder BSS bandwidth layout")
    source = source.replace(
        old,
        "\t} else if (prWonInfo->channel.bandwidth != 0 &&\n"
        "\t\t   ucMaxBandwidth >= MAX_BW_40MHZ) {",
        1,
    )
    old = "\tif (prWonBssInfo->ucPrimaryChannel == 149 &&"
    if source.count(old) != 1:
        raise SystemExit("Unexpected Wonder BSS center-channel layout")
    source = source.replace(
        old,
        "\tif (prWonInfo->channel.bandwidth != 0 &&\n"
        "\t    prWonBssInfo->ucPrimaryChannel == 149 &&",
        1,
    )
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


def add_wonder_rx_counters(path: Path) -> None:
    """Expose read-only counters at the WLAN driver's raw RX boundary."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    def replace_once(old: str, new: str) -> None:
        """Replace one expected source fragment."""
        nonlocal source
        if source.count(old) != 1:
            raise SystemExit("Unexpected Wonder RX counter layout: " + old[:60])
        source = source.replace(old, new, 1)

    replace_once(
        '#include "precomp.h"',
        '#include "precomp.h"\n#if CFG_SUPPORT_WONDERTAP\n'
        '#include <linux/atomic.h>\n#include <linux/module.h>\n#endif',
    )
    anchor = 'static uint8_t nicRxGetWonBssIdx('
    counters = """/**
 * @brief Read a PLC110 Wonder RX counter from sysfs.
 *
 * @param buf Output buffer supplied by the kernel.
 * @param kp Parameter referring to the counter.
 * @return Number of bytes written.
 */
static int plc110_won_count_get(char *buf, const struct kernel_param *kp)
{
	return scnprintf(buf, 32, "%lld\\n", (long long)atomic64_read(kp->arg));
}

static const struct kernel_param_ops plc110_won_count_ops = {
	.get = plc110_won_count_get,
};
static atomic64_t plc110_won_rx_mgmt = ATOMIC64_INIT(0);
static atomic64_t plc110_won_rx_data = ATOMIC64_INIT(0);
static atomic64_t plc110_won_rx_translated = ATOMIC64_INIT(0);
/** @brief Count raw data frames routed directly to the Wonder BSS. */
static atomic64_t plc110_won_rx_routed = ATOMIC64_INIT(0);
module_param_cb(plc110_won_rx_mgmt, &plc110_won_count_ops, &plc110_won_rx_mgmt, 0444);
module_param_cb(plc110_won_rx_data, &plc110_won_count_ops, &plc110_won_rx_data, 0444);
module_param_cb(plc110_won_rx_translated, &plc110_won_count_ops, &plc110_won_rx_translated, 0444);
module_param_cb(plc110_won_rx_routed, &plc110_won_count_ops, &plc110_won_rx_routed, 0444);

/**
 * @brief Count raw AWDL frames and translated frames while Wonder is active.
 *
 * @param adapter WLAN adapter.
 * @param rfb Received frame descriptor.
 * @param management Whether the RX path handles management frames.
 */
static void plc110_won_count_rx(struct ADAPTER *adapter, struct SW_RFB *rfb,
				bool management)
{
	static const uint8_t bssid[MAC_ADDR_LEN] = {0x00, 0x25, 0x00, 0xff, 0x94, 0x73};
	struct WLAN_MAC_HEADER *header;

	if (!adapter->fgIsWONRunning)
		return;
	if (rfb->fgHdrTran) {
		atomic64_inc(&plc110_won_rx_translated);
		return;
	}
	if (!rfb->pvHeader || rfb->u2HeaderLen < sizeof(struct WLAN_MAC_HEADER) ||
	    rfb->u2PacketLen < rfb->u2HeaderLen)
		return;
	header = (struct WLAN_MAC_HEADER *)rfb->pvHeader;
	if (EQUAL_MAC_ADDR(header->aucAddr3, bssid)) {
		if (management)
			atomic64_inc(&plc110_won_rx_mgmt);
		else
			atomic64_inc(&plc110_won_rx_data);
	}
}

"""
    replace_once(anchor, counters + anchor)
    for name, flag in (("nicRxProcessDataPacket", "false"), ("nicRxProcessMgmtPacket", "true")):
        start = source.index("void " + name + "(")
        fill = "\tnicRxFillRFB(prAdapter, prSwRfb);"
        pos = source.index(fill, start) + len(fill)
        source = source[:pos] + (
            "\n#if CFG_SUPPORT_WONDERTAP\n"
            "\tplc110_won_count_rx(prAdapter, prSwRfb, " + flag + ");\n"
            "#endif\n"
        ) + source[pos:]
    # Count successful Wonder routing separately from raw frame classification.
    handler = re.search(r"\b(?:u_int8_t|uint8_t)\s+nicRxHandleWonPkt\s*\([^;{}]*\)\s*\{", source, re.S)
    if handler is None:
        raise SystemExit("Cannot locate Wonder RX routing handler")
    end = source.index("\n}", handler.end())
    body = source[handler.end():end]
    anchor = "\tGLUE_SET_PKT_BSS_IDX(prSwRfb->pvPacket, ucBssIndex);"
    if body.count(anchor) != 1:
        raise SystemExit("Unexpected Wonder RX routing layout")
    body = body.replace(anchor, "\tatomic64_inc(&plc110_won_rx_routed);\n" + anchor, 1)
    source = source[:handler.end()] + body + source[end:]
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


def keep_wonder_bss_on_peer_add(path: Path) -> None:
    """Keep the initialized Wonder BSS when adding an individual peer."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    start = source.index("uint32_t wonPeerAddImpl(")
    end = source.index("\nuint32_t wonPeerAddOid(", start)
    body = source[start:end]
    old = """\t\t/* TODO */
\t\tprBssInfo->prStaRecOfAP = prStaRec;
\t\t/* COPY_MAC_ADDR(prBssInfo->aucBSSID, mac); */

\t\tprBssInfo->eConnectionState = MEDIA_STATE_CONNECTED;

\t\tnicUpdateBss(prAdapter, prBssInfo->ucBssIndex);
"""
    if body.count(old) != 1:
        raise SystemExit("Cannot locate Wonder peer BSS update")
    body = body.replace(old, "")
    path.write_bytes((source[:start] + body + source[end:]).encode(
        "utf-8", errors="surrogateescape"))


def disable_wonder_peer_add(path: Path) -> None:
    """Keep raw Wonder data on the BMC TX descriptor path."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    start = source.index("static netdev_tx_t __wonHardStartXmit(")
    end = source.index("\nnetdev_tx_t wonHardStartXmit(", start)
    body = source[start:end]
    begin = body.index("#if CFG_WONDERTAP_AUTO_ADD_STA")
    finish = body.index("#endif", begin) + len("#endif")
    body = body[:begin] + body[finish:]
    source = source[:start] + body + source[end:]
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


def guard_wonder_tx_peer(path: Path) -> None:
    """Queue peer creation before submitting its first unicast data frame."""
    source = path.read_text(encoding="utf-8", errors="surrogateescape")
    start = source.index("static netdev_tx_t __wonHardStartXmit(")
    end = source.index("\nnetdev_tx_t wonHardStartXmit(", start)
    body = source[start:end]
    old = "if (!IS_BMCAST_MAC_ADDR(hdr->addr1)) {"
    new = ("if (!IS_BMCAST_MAC_ADDR(hdr->addr1) &&\n"
           "\t\t\t!cnmGetStaRecByAddress(prAdapter, ucBssIndex, hdr->addr1)) {")
    if body.count(old) != 1:
        raise SystemExit("Cannot locate WonderTap data peer initialization")
    body = body.replace(old, new)
    old = "prMsgWonTx->eIsDataMgmtFrame = WON_MSG_TX_DATA;"
    new = old + "\n\t\t\tprMsgWonTx->prMsduInfo = NULL;"
    if body.count(old) != 1:
        raise SystemExit("Cannot locate WonderTap data message")
    body = body.replace(old, new)
    old = "MSG_SEND_METHOD_BUF);"
    new = (old + "\n\t\t\t/* The mailbox installs the peer asynchronously. */"
           "\n\t\t\tdev_kfree_skb(prSkb);\n\t\t\treturn NETDEV_TX_OK;")
    if body.count(old) != 2:
        raise SystemExit("Unexpected WonderTap transmit message layout")
    body = body.replace(old, new, 1)
    source = source[:start] + body + source[end:]
    path.write_bytes(source.encode("utf-8", errors="surrogateescape"))


def feature_hunks(base: list[str], feature: list[str]) -> tuple[list[str], int]:
    """Apply changed source blocks that name WonderTap."""
    matcher = difflib.SequenceMatcher(a=base, b=feature, autojunk=False)
    edits = []
    selected_lines = 0
    for tag, start, end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            continue
        old_lines = base[start:end]
        new_lines = feature[new_start:new_end]
        if tag == "insert":
            selected = select_feature_blocks(new_lines)
            if selected:
                edits.append((start, end, selected))
                selected_lines += len(selected)
        elif tag == "delete":
            if FEATURE.search("".join(old_lines)):
                edits.append((start, end, []))
                selected_lines += len(old_lines)
        else:
            inner = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
            inner_edits = []
            for inner_tag, old_start, old_end, feature_start, feature_end in inner.get_opcodes():
                if inner_tag == "equal":
                    continue
                previous = old_lines[old_start:old_end]
                updated = new_lines[feature_start:feature_end]
                if inner_tag == "insert":
                    selected = select_feature_blocks(updated)
                    if selected:
                        inner_edits.append((old_start, old_end, selected))
                        selected_lines += len(selected)
                elif inner_tag == "delete":
                    if FEATURE.search("".join(previous)):
                        inner_edits.append((old_start, old_end, []))
                        selected_lines += len(previous)
                elif FEATURE.search("".join(previous + updated)):
                    inner_edits.append((old_start, old_end, updated))
                    selected_lines += len(previous) + len(updated)
            if inner_edits:
                merged = list(old_lines)
                for old_start, old_end, updated in reversed(inner_edits):
                    merged[old_start:old_end] = updated
                edits.append((start, end, merged))

    result = list(base)
    for start, end, new_lines in reversed(edits):
        result[start:end] = new_lines
    return result, selected_lines


def select_feature_blocks(lines: list[str]) -> list[str]:
    """Keep WonderTap blocks and the closing syntax immediately before them."""
    selected: list[str] = []
    pending_closers: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue

        if re.match(r"\s*(}\s*|#\s*endif\b|endif\b)", line):
            pending_closers.append(line)
            index += 1
            continue

        if re.match(r"\s*(#\s*(if|ifdef|ifndef)\b|if(?:n?def|eq|neq)\s*\()", line):
            block = [line]
            depth = 1
            index += 1
            while index < len(lines) and depth:
                current = lines[index]
                block.append(current)
                if re.match(r"\s*(#\s*(if|ifdef|ifndef)\b|if(?:n?def|eq|neq)\s*\()", current):
                    depth += 1
                elif re.match(r"\s*(#\s*endif\b|endif\b)", current):
                    depth -= 1
                index += 1
            if FEATURE.search("".join(block)):
                selected.extend(pending_closers)
                pending_closers.clear()
                selected.extend(block)
            else:
                pending_closers.clear()
            continue

        block = [line]
        index += 1
        while index < len(lines) and lines[index].strip() and not re.match(
            r"\s*(}\s*|#\s*(if|ifdef|ifndef|endif)\b|if(?:n?def|eq|neq)\s*\(|endif\b)", lines[index]
        ):
            block.append(lines[index])
            index += 1
        if FEATURE.search("".join(block)):
            selected.extend(pending_closers)
            pending_closers.clear()
            selected.extend(block)
        else:
            pending_closers.clear()
    return selected


def check_preprocessor_balance(paths: list[Path]) -> None:
    for path in paths:
        if path.suffix not in {".c", ".h"}:
            continue
        stack = []
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(), 1
        ):
            directive = re.match(r"\s*#\s*(if|ifdef|ifndef|endif)\b", line)
            if not directive:
                continue
            if directive.group(1) == "endif":
                if not stack:
                    raise SystemExit(f"Extra #endif in {path}:{line_number}")
                stack.pop()
            else:
                stack.append(line_number)
        if stack:
            raise SystemExit(f"Unclosed preprocessor block in {path}:{stack[-1]}")


def restore_missing_feature_endifs(
    merged_lines: list[str], feature_lines: list[str], relative: Path
) -> tuple[list[str], int]:
    """Restore closing directives that a repeated-line diff can align elsewhere."""
    restored = 0
    while True:
        stack: list[tuple[int, str]] = []
        for line_number, line in enumerate(merged_lines):
            directive = re.match(r"\s*#\s*(if|ifdef|ifndef|endif)\b", line)
            if not directive:
                continue
            if directive.group(1) == "endif":
                if not stack:
                    raise SystemExit(f"Extra #endif in {relative}:{line_number + 1}")
                stack.pop()
            else:
                stack.append((line_number, line.strip()))
        if not stack:
            return merged_lines, restored

        opener_line, opener_text = stack[-1]
        if not FEATURE.search(opener_text):
            raise SystemExit(
                f"Unclosed non-WonderTap preprocessor block in {relative}:{opener_line + 1}"
            )
        occurrence = sum(
            line.strip() == opener_text for line in merged_lines[: opener_line + 1]
        )
        feature_openers = [
            index
            for index, line in enumerate(feature_lines)
            if line.strip() == opener_text
        ]
        if occurrence > len(feature_openers):
            raise SystemExit(
                f"Cannot map unclosed WonderTap block in {relative}:{opener_line + 1}"
            )
        feature_open = feature_openers[occurrence - 1]
        feature_stack = 1
        feature_close = None
        for index in range(feature_open + 1, len(feature_lines)):
            directive = re.match(r"\s*#\s*(if|ifdef|ifndef|endif)\b", feature_lines[index])
            if not directive:
                continue
            if directive.group(1) == "endif":
                feature_stack -= 1
                if feature_stack == 0:
                    feature_close = index
                    break
            else:
                feature_stack += 1
        if feature_close is None:
            raise SystemExit(f"Feature source has an unclosed block in {relative}")

        anchor = next(
            (line for line in feature_lines[feature_close + 1 :] if line.strip()), None
        )
        if anchor is None:
            insertion = len(merged_lines)
        else:
            try:
                insertion = next(
                    index
                    for index in range(opener_line + 1, len(merged_lines))
                    if merged_lines[index].strip() == anchor.strip()
                )
            except StopIteration:
                raise SystemExit(
                    f"Cannot locate post-WonderTap anchor for {relative}:{opener_line + 1}"
                ) from None
        merged_lines.insert(insertion, feature_lines[feature_close])
        restored += 1


def port_header_length_helper(
    relative: Path, feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Port the packet-header helper required by the WonderTap transmit path."""
    name = "kalQuery80211HeaderLength"
    path = relative.as_posix()
    if path == "os/linux/gl_kal.c":
        # The diff can align the helper's debug guard with a later A15 guard.
        for index, line in enumerate(merged_lines):
            if "Calculated MacLenRet:" not in line:
                continue
            start = next(
                (n for n in range(index, -1, -1)
                 if re.match(r"\s*#\s*if\s+CFG_WONDERTAP_TX_RX_DEBUG\b", merged_lines[n])),
                None,
            )
            end = next(
                (n for n in range(index, len(merged_lines))
                 if re.match(r"\s*#\s*endif\b", merged_lines[n])),
                None,
            )
            if start is None or end is None or end < index:
                raise SystemExit(f"Cannot isolate WonderTap helper debug block in {relative}")
            del merged_lines[start : end + 1]
            break

        if any(re.search(rf"\b{re.escape(name)}\s*\(", line) for line in merged_lines):
            return merged_lines, 0
        start = next(
            (i for i, line in enumerate(feature_lines)
             if re.match(rf"\s*uint8_t\s+{re.escape(name)}\s*\(", line)),
            None,
        )
        if start is None:
            raise SystemExit(f"Feature source is missing the {name} definition")
        opening = next(
            (i for i in range(start, len(feature_lines)) if "{" in feature_lines[i]), None
        )
        if opening is None:
            raise SystemExit(f"Cannot locate the {name} function body")
        depth = 0
        end = None
        for i in range(opening, len(feature_lines)):
            depth += feature_lines[i].count("{") - feature_lines[i].count("}")
            if depth == 0:
                end = i
                break
        if end is None:
            raise SystemExit(f"Unclosed {name} function in feature source")
        function = feature_lines[start : end + 1]
        anchor = next(
            (i for i, line in enumerate(merged_lines)
             if "kalQueryPacketLength(void *pvPacket)" in line),
            None,
        )
        if anchor is None:
            raise SystemExit("Cannot locate A15 kalQueryPacketLength insertion anchor")
        separators = [
            i for i in range(anchor)
            if merged_lines[i].strip() == "/*----------------------------------------------------------------------------*/"
        ]
        insertion = separators[-2] if len(separators) >= 2 else anchor
        merged_lines[insertion:insertion] = ["\n", *function, "\n"]
        return merged_lines, len(function)

    if path == "os/linux/include/gl_kal.h":
        if any(name in line for line in merged_lines):
            return merged_lines, 0
        prototype = next(
            (line for line in feature_lines if name in line and line.strip().endswith(";")),
            None,
        )
        if prototype is None:
            raise SystemExit(f"Feature source is missing the {name} prototype")
        anchor = next(
            (i for i, line in enumerate(merged_lines)
             if "kalQueryPacketLength(void *pvPacket);" in line),
            None,
        )
        if anchor is None:
            raise SystemExit("Cannot locate A15 kalQueryPacketLength prototype anchor")
        merged_lines[anchor:anchor] = [prototype, "\n"]
        return merged_lines, 1

    return merged_lines, 0


def port_uni_cmd_hdr_trans(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Backport the Wonder STA header-translation types, handler, and table entry."""
    relative_path = relative.as_posix()
    feature_source = "".join(feature_lines)
    base_source = "".join(base_lines)

    if relative_path == "include/nic_uni_cmd_event.h":
        tag_name = "UNI_CMD_STAREC_TAG_HDR_TRANS"
        struct_name = "UNI_CMD_STAREC_HDR_TRANS"
        if tag_name not in feature_source or struct_name not in feature_source:
            return merged_lines, 0

        added = 0
        if tag_name not in base_source:
            tag_line = next((line for line in feature_lines if tag_name in line), None)
            tag_anchor = next(
                (i for i, line in enumerate(merged_lines)
                 if "UNI_CMD_STAREC_TAG_INSTALL_KEY_V3" in line),
                None,
            )
            if tag_line is None or tag_anchor is None:
                raise SystemExit("Cannot locate the A15 STA header-translation tag anchor")
            merged_lines.insert(tag_anchor + 1, tag_line)
            added += 1

        if struct_name not in base_source:
            struct_index = next(
                (i for i, line in enumerate(feature_lines)
                 if re.match(rf"\s*struct\s+{re.escape(struct_name)}\s*\{{", line)),
                None,
            )
            if struct_index is None or struct_index < 2:
                raise SystemExit(f"Feature source is missing the {struct_name} definition")
            start = struct_index - 2
            if feature_lines[start + 1].strip() != "__KAL_ATTRIB_PACKED_FRONT__":
                raise SystemExit(f"Unexpected packed declaration for {struct_name}")
            end = next(
                (i for i in range(struct_index, len(feature_lines))
                 if "} __KAL_ATTRIB_PACKED__;" in feature_lines[i]),
                None,
            )
            if end is None:
                raise SystemExit(f"Unclosed {struct_name} definition in feature source")
            block = feature_lines[start : end + 1]
            struct_anchor = next(
                (i for i, line in enumerate(merged_lines)
                 if "/* MLR information (Tag 0x2d) */" in line),
                None,
            )
            if struct_anchor is None:
                raise SystemExit("Cannot locate the A15 MLR structure anchor")
            merged_lines[struct_anchor:struct_anchor] = [*block, "\n"]
            added += len(block)
        return merged_lines, added

    if relative_path != "nic/nic_uni_cmd_event.c":
        return merged_lines, 0

    function_name = "nicUniCmdStaRecTagHdrTrans"
    if function_name not in feature_source:
        return merged_lines, 0

    array_marker = "struct UNI_CMD_STAREC_TAG_HANDLE arUpdateStaRecTable[] = {"
    merged_source = "".join(merged_lines)
    array_start = merged_source.find(array_marker)
    if array_start < 0:
        raise SystemExit("Cannot locate the A15 STA record table anchor")

    added = 0
    if function_name not in base_source:
        feature_index = next(
            (i for i, line in enumerate(feature_lines)
             if re.match(rf"\s*uint32_t\s+{re.escape(function_name)}\s*\(", line)),
            None,
        )
        if feature_index is None:
            raise SystemExit(f"Feature source is missing the {function_name} definition")
        opening = next(
            (i for i in range(feature_index, len(feature_lines)) if "{" in feature_lines[i]),
            None,
        )
        if opening is None:
            raise SystemExit(f"Cannot locate the {function_name} function body")
        depth = 0
        end = None
        for i in range(opening, len(feature_lines)):
            depth += feature_lines[i].count("{") - feature_lines[i].count("}")
            if depth == 0:
                end = i
                break
        if end is None:
            raise SystemExit(f"Unclosed {function_name} function in feature source")
        function = feature_lines[feature_index : end + 1]

        array_line = next(
            i for i, line in enumerate(merged_lines) if array_marker in line
        )
        prefix = merged_lines[:array_line]
        suffix = merged_lines[array_line:]
        last_endif = max(
            (i for i, line in enumerate(prefix) if line.strip() == "#endif"),
            default=-1,
        )
        if last_endif >= 0 and any(
            "IS_BSS_INDEX_WON" in line for line in prefix[last_endif + 1 :]
        ):
            prefix = prefix[: last_endif + 1]
        while prefix and not prefix[-1].strip():
            prefix.pop()
        merged_lines = [*prefix, "\n", *function, "\n", *suffix]
        added += len(function)

    merged_source = "".join(merged_lines)
    array_start = merged_source.find(array_marker)
    array_end = merged_source.find("\n};", array_start)
    if array_end < 0:
        raise SystemExit("Cannot locate the end of the A15 STA record table")
    table = merged_source[array_start:array_end]
    if function_name not in table:
        row = f"\t{{sizeof(struct UNI_CMD_STAREC_HDR_TRANS), {function_name}}},\n"
        mlr = re.search(
            r"(?m)^\s*#if\s*(?:\(\s*CFG_SUPPORT_MLR\s*==\s*1\s*\)|CFG_SUPPORT_MLR)\s*$",
            table,
        )
        insertion = array_start + (mlr.start() if mlr else len(table))
        merged_source = merged_source[:insertion] + row + merged_source[insertion:]
        merged_lines = merged_source.splitlines(keepends=True)
        added += 1

    return merged_lines, added


def port_txd_v3_chksum_op(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Keep the A16 Wonder checksum signature and condition in matching contexts."""
    if relative.as_posix() == "include/nic/nic_txd_v3.h":
        function_name = "nic_txd_v3_chksum_op"

        def declaration_end(lines: list[str], start: int) -> int:
            return next(
                (i for i in range(start, len(lines)) if ";" in lines[i]),
                -1,
            )

        base_start = next(
            (i for i, line in enumerate(base_lines) if function_name in line), None
        )
        feature_start = next(
            (i for i, line in enumerate(feature_lines) if function_name in line), None
        )
        merged_start = next(
            (i for i, line in enumerate(merged_lines) if function_name in line), None
        )
        if base_start is None or feature_start is None or merged_start is None:
            raise SystemExit(f"Cannot locate the {function_name} header prototype")
        base_end = declaration_end(base_lines, base_start)
        feature_end = declaration_end(feature_lines, feature_start)
        merged_end = declaration_end(merged_lines, merged_start)
        if min(base_end, feature_end, merged_end) < 0:
            raise SystemExit(f"Cannot locate the end of the {function_name} prototype")
        base_prototype = base_lines[base_start : base_end + 1]
        if any("struct ADAPTER *prAdapter" in line for line in base_prototype):
            return merged_lines, 0
        prototype = feature_lines[feature_start : feature_end + 1]
        if not any("struct ADAPTER *prAdapter" in line for line in prototype):
            raise SystemExit(f"Wonder checksum prototype is missing prAdapter")
        merged_lines[merged_start : merged_end + 1] = prototype
        return merged_lines, len(prototype)

    if relative.as_posix() != "nic/nic_txd_v3.c":
        return merged_lines, 0

    function_name = "nic_txd_v3_chksum_op"
    feature_source = "".join(feature_lines)
    if function_name not in feature_source:
        return merged_lines, 0

    base_start = next(
        (i for i, line in enumerate(base_lines)
         if re.match(rf"\s*void\s+{re.escape(function_name)}\s*\(", line)),
        None,
    )
    feature_start = next(
        (i for i, line in enumerate(feature_lines)
         if re.match(rf"\s*void\s+{re.escape(function_name)}\s*\(", line)),
        None,
    )
    merged_start = next(
        (i for i, line in enumerate(merged_lines)
         if re.match(rf"\s*void\s+{re.escape(function_name)}\s*\(", line)),
        None,
    )
    if base_start is None or feature_start is None or merged_start is None:
        raise SystemExit(f"Cannot locate {function_name} in the A15/A16 WLAN sources")

    base_opening = next(
        (i for i in range(base_start, len(base_lines)) if "{" in base_lines[i]),
        None,
    )
    if base_opening is None:
        raise SystemExit(f"Cannot locate the A15 {function_name} signature")
    if any("struct ADAPTER *prAdapter" in line for line in base_lines[base_start:base_opening]):
        return merged_lines, 0

    opening = next(
        (i for i in range(feature_start, len(feature_lines)) if "{" in feature_lines[i]),
        None,
    )
    if opening is None:
        raise SystemExit(f"Cannot locate the {function_name} function body")
    depth = 0
    end = None
    for i in range(opening, len(feature_lines)):
        depth += feature_lines[i].count("{") - feature_lines[i].count("}")
        if depth == 0:
            end = i
            break
    if end is None:
        raise SystemExit(f"Unclosed {function_name} function in feature source")
    function = feature_lines[feature_start : end + 1]
    if not any("struct ADAPTER *prAdapter" in line for line in function):
        raise SystemExit(f"Wonder checksum function is missing the prAdapter parameter")

    endif = next(
        (i for i in range(merged_start, len(merged_lines))
         if merged_lines[i].strip() == "#endif /* CFG_TCP_IP_CHKSUM_OFFLOAD == 1 */"),
        None,
    )
    if endif is None:
        raise SystemExit(f"Cannot locate the {function_name} feature guard end")
    merged_lines[merged_start:endif] = function
    return merged_lines, len(function)


def port_txd_chksum_callback_api(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Backport the adapter-aware checksum callback ABI across all TX descriptor versions."""
    path = relative.as_posix()

    def declaration(lines: list[str], marker: str) -> tuple[int, int] | None:
        start = next((i for i, line in enumerate(lines) if marker in line), None)
        if start is None:
            return None
        end = next((i for i in range(start, len(lines)) if ";" in lines[i]), None)
        return (start, end + 1) if end is not None else None

    def function(lines: list[str], name: str) -> tuple[int, int] | None:
        start = next(
            (
                i
                for i, line in enumerate(lines)
                if re.match(rf"\s*void\s+{re.escape(name)}\s*\(", line)
            ),
            None,
        )
        if start is None:
            return None
        opening = next((i for i in range(start, len(lines)) if "{" in lines[i]), None)
        if opening is None:
            return None
        depth = 0
        for i in range(opening, len(lines)):
            depth += lines[i].count("{") - lines[i].count("}")
            if depth == 0:
                return start, i + 1
        return None

    def copy_span(
        base: tuple[int, int] | None,
        source: tuple[int, int] | None,
        merged: tuple[int, int] | None,
        label: str,
    ) -> int:
        if base is None or source is None or merged is None:
            raise SystemExit(f"Cannot locate the {label} checksum callback declaration")
        if any("struct ADAPTER *prAdapter" in line for line in base_lines[base[0] : base[1]]):
            return 0
        source_block = feature_lines[source[0] : source[1]]
        if not any("struct ADAPTER *prAdapter" in line for line in source_block):
            raise SystemExit(f"A16 {label} checksum callback is missing prAdapter")
        old_size = merged[1] - merged[0]
        merged_lines[merged[0] : merged[1]] = source_block
        return old_size + len(source_block)

    if path == "include/nic/nic_tx.h":
        marker = "(*nic_txd_chksum_op)("
        return merged_lines, copy_span(
            declaration(base_lines, marker),
            declaration(feature_lines, marker),
            declaration(merged_lines, marker),
            "TX_DESC_OPS_T",
        )

    for version in ("v1", "v2"):
        name = f"nic_txd_{version}_chksum_op"
        if path == f"include/nic/nic_txd_{version}.h":
            return merged_lines, copy_span(
                declaration(base_lines, name),
                declaration(feature_lines, name),
                declaration(merged_lines, name),
                name,
            )
        if path == f"nic/nic_txd_{version}.c":
            return merged_lines, copy_span(
                function(base_lines, name),
                function(feature_lines, name),
                function(merged_lines, name),
                name,
            )

    if path == "nic/nic_tx.c":
        marker = "prTxDescOps->nic_txd_chksum_op("
        base = declaration(base_lines, marker)
        source = declaration(feature_lines, marker)
        merged = declaration(merged_lines, marker)
        if base is None or source is None or merged is None:
            raise SystemExit("Cannot locate the nic_txd_chksum_op call site")
        if any("prAdapter" in line for line in base_lines[base[0] : base[1]]):
            return merged_lines, 0
        call = feature_lines[source[0] : source[1]]
        merged_lines[merged[0] : merged[1]] = call
        return merged_lines, (merged[1] - merged[0]) + len(call)

    return merged_lines, 0


def preprocessor_block_end(lines: list[str], start: int, relative: Path) -> int:
    """Find the matching #endif for a preprocessor opener."""
    opener = re.match(r"\s*#\s*(if|ifdef|ifndef)\b", lines[start])
    if not opener:
        raise SystemExit(f"Expected preprocessor opener in {relative}:{start + 1}")
    depth = 1
    for index in range(start + 1, len(lines)):
        directive = re.match(r"\s*#\s*(if|ifdef|ifndef|endif)\b", lines[index])
        if not directive:
            continue
        if directive.group(1) == "endif":
            depth -= 1
            if depth == 0:
                return index
        else:
            depth += 1
    raise SystemExit(f"Unclosed preprocessor block in {relative}:{start + 1}")


def port_rxd_v3_radiotap(
    relative: Path, feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Replace the complete A15 radiotap function with its A16 WonderTap form."""
    if relative.as_posix() != "nic/nic_rxd_v3.c":
        return merged_lines, 0

    function_name = "nic_rxd_v3_fill_radiotap"

    def function_guard(lines: list[str]) -> tuple[int, int]:
        signature = next(
            (i for i, line in enumerate(lines) if re.search(rf"\b{function_name}\s*\(", line)),
            None,
        )
        if signature is None:
            raise SystemExit(f"Cannot locate {function_name} in nic_rxd_v3.c")
        guard = next(
            (i for i in range(signature - 1, -1, -1)
             if re.match(r"\s*#\s*ifdef\s+CFG_SUPPORT_SNIFFER_RADIOTAP\b", lines[i])),
            None,
        )
        if guard is None:
            raise SystemExit(f"Cannot locate the {function_name} feature guard")
        return guard, preprocessor_block_end(lines, guard, relative)

    feature_start, feature_end = function_guard(feature_lines)
    merged_start, merged_end = function_guard(merged_lines)
    replacement = feature_lines[feature_start : feature_end + 1]
    if not any("IS_BSS_INDEX_WON" in line for line in replacement):
        raise SystemExit(f"A16 {function_name} is missing the Wonder BSS handling")
    merged_lines[merged_start : merged_end + 1] = replacement
    return merged_lines, len(replacement)


def port_rx_group3_rcpi_macros(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Port the Group3 RCPI accessors used when WonderTap receives Group5-free frames."""
    if relative.as_posix() != "include/nic/nic_connac3x_rx.h":
        return merged_lines, 0

    names = (
        "HAL_MAC_CONNAC3X_RX_VT_GET_RCPI0_G3",
        "HAL_MAC_CONNAC3X_RX_VT_GET_RCPI1_G3",
    )
    base_text = "".join(base_lines)
    if all(name in base_text for name in names):
        return merged_lines, 0

    comment = "/* Group3 C-B-3 */"
    start = next(
        (i for i, line in enumerate(feature_lines) if line.strip() == comment), None
    )
    if start is None:
        raise SystemExit("A16 RX header is missing the Group3 RCPI accessor block")
    end = next(
        (i for i in range(start + 1, len(feature_lines))
         if re.match(r"\s*/\* Group5 C-B-0 \*/", feature_lines[i])),
        None,
    )
    if end is None:
        raise SystemExit("Cannot locate the end of the Group3 RCPI accessor block")
    block = feature_lines[start:end]
    if not all(name in "".join(block) for name in names):
        raise SystemExit("A16 RX Group3 RCPI accessor block is incomplete")

    anchor = next(
        (i for i, line in enumerate(merged_lines)
         if re.match(r"\s*/\* Group5 C-B-0 \*/", line)),
        None,
    )
    if anchor is None:
        raise SystemExit("Cannot locate the A15 Group5 RX accessor anchor")
    merged_lines[anchor:anchor] = [*block, "\n"]
    return merged_lines, len(block) + 1


def port_mac_header_lengths(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Add the short-control-frame lengths required by the Wonder header helper."""
    if relative.as_posix() != "include/nic/mac.h":
        return merged_lines, 0

    names = (
        "WLAN_MAC_CTS_ACK_HEADER_LEN",
        "WLAN_MAC_CF_END_HEADER_LEN",
    )
    base_text = "".join(base_lines)
    missing = [name for name in names if name not in base_text]
    if not missing:
        return merged_lines, 0

    definitions = {}
    for line in feature_lines:
        match = re.match(r"\s*#\s*define\s+(WLAN_MAC_(?:CTS_ACK|CF_END)_HEADER_LEN)\b", line)
        if match:
            definitions[match.group(1)] = line
    if any(name not in definitions for name in missing):
        raise SystemExit("A16 MAC header is missing a short-control-frame length definition")

    anchor = next(
        (i for i, line in enumerate(merged_lines)
         if re.match(r"\s*#\s*define\s+QOS_CTRL_LEN\b", line)),
        None,
    )
    if anchor is None:
        raise SystemExit("Cannot locate the A15 MAC header length insertion point")
    block = [definitions[name] for name in missing]
    merged_lines[anchor:anchor] = [*block, "\n"]
    return merged_lines, len(block) + 1


def port_wlan_lib_apis(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Port the ready mask and fixed-rate helper used by the Wonder control path."""
    path = relative.as_posix()
    feature_source = "".join(feature_lines)
    base_source = "".join(base_lines)
    added = 0

    if path == "include/wlan_lib.h":
        if "WLAN_DRV_READY_CHECK_ALL" not in base_source:
            fast = next(
                (i for i, line in enumerate(feature_lines)
                 if re.match(r"\s*#\s*define\s+WLAN_DRV_READY_CHECK_FAST_ON_OFF\b", line)),
                None,
            )
            all_start = next(
                (i for i, line in enumerate(feature_lines)
                 if re.match(r"\s*#\s*define\s+WLAN_DRV_READY_CHECK_ALL\b", line)),
                None,
            )
            reset = next(
                (i for i, line in enumerate(merged_lines)
                 if re.match(r"\s*#\s*define\s+WLAN_DRV_READY_CHECK_RESET\b", line)),
                None,
            )
            if fast is None or all_start is None or reset is None:
                raise SystemExit("Cannot locate the A16 driver-ready mask or A15 insertion point")
            all_end = all_start
            while all_end + 1 < len(feature_lines) and feature_lines[all_end].rstrip().endswith("\\"):
                all_end += 1
            block = feature_lines[fast : all_end + 1]
            if "WLAN_DRV_READY_CHECK_ALL" not in "".join(block):
                raise SystemExit("A16 driver-ready mask block is incomplete")
            merged_lines[reset + 1 : reset + 1] = block
            added += len(block)

        if "wlanSetFixRate" not in base_source:
            prototype_start = next(
                (i for i, line in enumerate(feature_lines)
                 if re.search(r"\buint32_t\s+wlanSetFixRate\s*\(", line)),
                None,
            )
            if prototype_start is None:
                raise SystemExit("A16 WLAN library header is missing wlanSetFixRate")
            prototype_end = next(
                (i for i in range(prototype_start, len(feature_lines))
                 if ";" in feature_lines[i]),
                None,
            )
            guard = next(
                (i for i, line in enumerate(merged_lines)
                 if line.strip() == "#endif /* _WLAN_LIB_H */"),
                None,
            )
            if prototype_end is None or guard is None:
                raise SystemExit("Cannot locate the WLAN library prototype insertion point")
            prototype = feature_lines[prototype_start : prototype_end + 1]
            merged_lines[guard:guard] = ["\n", *prototype, "\n"]
            added += len(prototype) + 2
        return merged_lines, added

    if path != "common/wlan_lib.c" or "wlanSetFixRate" in base_source:
        return merged_lines, 0
    if not re.search(r"(?m)^\s*wlanSetFixRate\s*\(", feature_source):
        return merged_lines, 0

    feature_name = next(
        i for i, line in enumerate(feature_lines)
        if re.match(r"\s*wlanSetFixRate\s*\(", line)
    )
    feature_start = feature_name - 1
    while feature_start >= 0 and not feature_lines[feature_start].strip():
        feature_start -= 1
    if feature_start < 0 or "uint32_t" not in feature_lines[feature_start]:
        raise SystemExit("Cannot locate the wlanSetFixRate return type")
    feature_open = next(
        (i for i in range(feature_name, len(feature_lines)) if "{" in feature_lines[i]), None
    )
    if feature_open is None:
        raise SystemExit("Cannot locate the wlanSetFixRate function body")
    depth = 0
    feature_end = None
    for i in range(feature_open, len(feature_lines)):
        depth += feature_lines[i].count("{") - feature_lines[i].count("}")
        if depth == 0:
            feature_end = i
            break
    if feature_end is None:
        raise SystemExit("Unclosed wlanSetFixRate function in A16 source")
    function = feature_lines[feature_start : feature_end + 1]

    update = next(
        (i for i, line in enumerate(merged_lines)
         if re.match(r"\s*void\s+wlanUpdateBusAccessStatus\s*\(", line)),
        None,
    )
    if update is None:
        raise SystemExit("Cannot locate the A15 wlanUpdateBusAccessStatus insertion anchor")
    opening = next(
        (i for i in range(update, len(merged_lines)) if "{" in merged_lines[i]), None
    )
    if opening is None:
        raise SystemExit("Cannot locate the wlanUpdateBusAccessStatus body")
    depth = 0
    update_end = None
    for i in range(opening, len(merged_lines)):
        depth += merged_lines[i].count("{") - merged_lines[i].count("}")
        if depth == 0:
            update_end = i
            break
    if update_end is None:
        raise SystemExit("Unclosed wlanUpdateBusAccessStatus function in A15 source")
    merged_lines[update_end + 1 : update_end + 1] = ["\n", *function]
    return merged_lines, len(function) + 1


def port_rlm_abg_helper(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Add the 11a/b/g PHY predicate used by WonderTap rate configuration."""
    if relative.as_posix() != "include/mgmt/rlm.h":
        return merged_lines, 0
    name = "RLM_NET_IS_11ABG"
    if name in "".join(base_lines):
        return merged_lines, 0
    start = next(
        (i for i, line in enumerate(feature_lines)
         if re.match(rf"\s*#\s*define\s+{name}\b", line)),
        None,
    )
    anchor = next(
        (i for i, line in enumerate(merged_lines)
         if re.match(r"\s*#\s*define\s+RLM_NET_IS_11N\b", line)),
        None,
    )
    if start is None or anchor is None:
        raise SystemExit("Cannot locate the A16 ABG predicate or A15 RLM insertion point")
    end = start
    while end + 1 < len(feature_lines) and feature_lines[end].rstrip().endswith("\\"):
        end += 1
    block = feature_lines[start : end + 1]
    merged_lines[anchor:anchor] = [*block, "\n"]
    return merged_lines, len(block) + 1


def port_netdev_wonder_flag(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Add the per-netdev WonderTap marker consumed by the new glue device."""
    if relative.as_posix() != "os/linux/include/gl_os.h":
        return merged_lines, 0
    name = "ucIsWondertap"

    def struct_bounds(lines: list[str]) -> tuple[int, int] | None:
        start = next(
            (
                i
                for i, line in enumerate(lines)
                if re.search(r"\bstruct\s+NETDEV_PRIVATE_GLUE_INFO\s*\{", line)
            ),
            None,
        )
        if start is None:
            return None
        depth = 0
        for i in range(start, len(lines)):
            depth += lines[i].count("{") - lines[i].count("}")
            if depth == 0:
                return start, i + 1
        return None

    base_bounds = struct_bounds(base_lines)
    feature_bounds = struct_bounds(feature_lines)
    merged_bounds = struct_bounds(merged_lines)
    if base_bounds is None or feature_bounds is None or merged_bounds is None:
        raise SystemExit("Cannot locate NETDEV_PRIVATE_GLUE_INFO in A15/A16 WLAN headers")
    base_start, base_end = base_bounds
    feature_start, feature_end = feature_bounds
    merged_start, merged_end = merged_bounds
    if name in "".join(base_lines[base_start:base_end]):
        return merged_lines, 0
    if name in "".join(merged_lines[merged_start:merged_end]):
        return merged_lines, 0
    field = next(
        (line for line in feature_lines[feature_start:feature_end] if name in line), None
    )
    anchor = next(
        (
            i
            for i in range(merged_start, merged_end)
            if "u4OsMgmtFrameFilter;" in merged_lines[i]
        ),
        None,
    )
    if field is None or anchor is None:
        raise SystemExit("Cannot locate the A16 WonderTap netdev field or A15 insertion point")
    merged_lines.insert(anchor + 1, field)
    return merged_lines, 1


def port_kal_is_pdma_scatter_allowed(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Keep the WonderTap PDMA predicate as a complete function during diff selection."""
    if relative.as_posix() != "os/linux/hif/common/kal_pdma.c":
        return merged_lines, 0
    name = "kalIsPdmaScatterAllowed"
    if re.search(rf"\b{re.escape(name)}\s*\(", "".join(base_lines)):
        return merged_lines, 0

    start = next(
        (
            i
            for i, line in enumerate(feature_lines)
            if re.match(rf"\s*static\s+bool\s+{re.escape(name)}\s*\(", line)
        ),
        None,
    )
    if start is None:
        raise SystemExit(f"A16 WLAN source is missing {name}")
    opening = next(
        (i for i in range(start, len(feature_lines)) if "{" in feature_lines[i]), None
    )
    if opening is None:
        raise SystemExit(f"Cannot locate the {name} function body")
    depth = 0
    end = None
    for i in range(opening, len(feature_lines)):
        depth += feature_lines[i].count("{") - feature_lines[i].count("}")
        if depth == 0:
            end = i
            break
    if end is None:
        raise SystemExit(f"Unclosed {name} function in A16 WLAN source")
    function = feature_lines[start : end + 1]
    if "fgIsWONRunning" not in "".join(function):
        raise SystemExit(f"The A16 {name} function is missing the WonderTap condition")

    anchor = next(
        (
            i
            for i, line in enumerate(merged_lines)
            if re.match(r"\s*static\s+bool\s+kalWaitRxDmaDone\s*\(", line)
        ),
        None,
    )
    if anchor is None:
        raise SystemExit("Cannot locate the A15 kalWaitRxDmaDone insertion point")

    fragment = next(
        (
            i
            for i, line in enumerate(merged_lines[:anchor])
            if "fgIsWONRunning" in line or name in line or "struct ADAPTER *ad = pr->prAdapter;" in line
        ),
        None,
    )
    if fragment is None:
        merged_lines[anchor:anchor] = [*function, "\n"]
        return merged_lines, len(function) + 1

    function_start = next(
        (
            i
            for i in range(fragment, -1, -1)
            if re.match(rf"\s*static\s+bool\s+{re.escape(name)}\s*\(", merged_lines[i])
        ),
        None,
    )
    if function_start is None:
        function_start = next(
            (
                i
                for i in range(fragment, -1, -1)
                if re.match(r"\s*#\s*if\s+CFG_SUPPORT_WONDERTAP\b", merged_lines[i])
            ),
            None,
        )
    if function_start is None:
        raise SystemExit(f"Cannot isolate the incomplete {name} hunk")

    removed = anchor - function_start
    merged_lines[function_start:anchor] = [*function, "\n"]
    return merged_lines, removed + len(function) + 1


def port_scan_wondertap_beacon_handler(
    relative: Path, base_lines: list[str], feature_lines: list[str], merged_lines: list[str]
) -> tuple[list[str], int]:
    """Preserve the complete P2P call and append the WonderTap beacon callback."""
    if relative.as_posix() != "mgmt/scan.c":
        return merged_lines, 0

    def block_bounds(
        lines: list[str], marker: str, opener: re.Pattern[str]
    ) -> tuple[int, int] | None:
        marker_index = next(
            (i for i, line in enumerate(lines) if marker in line), None
        )
        if marker_index is None:
            return None
        start = next(
            (i for i in range(marker_index, -1, -1) if opener.match(lines[i])),
            None,
        )
        if start is None:
            return None
        depth = 0
        for i in range(start, len(lines)):
            if re.match(r"\s*#\s*(if|ifdef|ifndef)\b", lines[i]):
                depth += 1
            elif re.match(r"\s*#\s*endif\b", lines[i]):
                depth -= 1
                if depth == 0:
                    return start, i + 1
        return None

    p2p_opener = re.compile(r"\s*#\s*if\s+CFG_ENABLE_WIFI_DIRECT\b")
    wonder_opener = re.compile(r"\s*#\s*if\s+CFG_SUPPORT_WONDERTAP\b")
    p2p_base = block_bounds(
        base_lines, "scanP2pProcessBeaconAndProbeResp(", p2p_opener
    )
    wonder_feature = block_bounds(
        feature_lines, "scanWonProcessBeaconAndProbeResp(", wonder_opener
    )
    if p2p_base is None or wonder_feature is None:
        raise SystemExit("Cannot locate the A15 P2P or A16 WonderTap beacon callback block")

    p2p_start, p2p_end = p2p_base
    wonder_start, wonder_end = wonder_feature
    p2p_block = base_lines[p2p_start:p2p_end]
    wonder_block = feature_lines[wonder_start:wonder_end]
    p2p_merged = block_bounds(
        merged_lines, "scanP2pProcessBeaconAndProbeResp(", p2p_opener
    )
    if p2p_merged is None:
        raise SystemExit("Cannot locate the P2P beacon callback in merged A15 WLAN source")
    merged_start, merged_p2p_end = p2p_merged

    existing_wonder = block_bounds(
        merged_lines[merged_p2p_end:],
        "scanWonProcessBeaconAndProbeResp(",
        wonder_opener,
    )
    replace_end = merged_p2p_end
    if existing_wonder is not None:
        replace_end = merged_p2p_end + existing_wonder[1]

    removed = replace_end - merged_start
    merged_lines[merged_start:replace_end] = [*p2p_block, *wonder_block]
    return merged_lines, removed + len(p2p_block) + len(wonder_block)


def port_kbuild(base_text: str, feature_text: str) -> str:
    """Place WonderTap Kbuild blocks at their A15 top-level anchors."""
    patterns = (
        re.compile(
            r"ifneq \(\$\(filter \$\(MODULE_NAME\),[^\n]*\),\)\n"
            r"\s*CONFIG_SUPPORT_WONDERTAP=y\nendif"
        ),
        re.compile(
            r"ifeq \(\$\(CONFIG_SUPPORT_WONDERTAP\), y\)\n"
            r"\s*ccflags-y \+= -DCFG_SUPPORT_WONDERTAP=1\n"
            r"else\n\s*ccflags-y \+= -DCFG_SUPPORT_WONDERTAP=0\nendif"
        ),
        re.compile(
            r"ifeq \(\$\(CONFIG_SUPPORT_WONDERTAP\), y\)\n"
            r"\s*OS_OBJS \+= \$\(OS_DIR\)gl_wondertap\.o\nendif"
        ),
        re.compile(
            r"ifeq \(\$\(CONFIG_TX_GSO\), y\)\n"
            r"\s*ccflags-y \+= -DCFG_TX_GSO=1\n"
            r"else\n\s*ccflags-y \+= -DCFG_TX_GSO=0\nendif"
        ),
        re.compile(
            r"ifeq \(\$\(CONFIG_SW_TSO\), y\)\n"
            r"\s*ccflags-y \+= -DCFG_SW_TSO=1\n"
            r"else\n\s*ccflags-y \+= -DCFG_SW_TSO=0\nendif"
        ),
    )
    anchors = (
        "# ===== Before is project setting =====",
        "# Directory List",
        "# Platform Objects List",
        "# Directory List",
        "# Directory List",
    )
    blocks = []
    for pattern in patterns:
        match = pattern.search(feature_text)
        if not match:
            raise SystemExit(f"Could not locate WonderTap Kbuild block: {pattern.pattern}")
        blocks.append(match.group().rstrip() + "\n\n")
    for anchor, block in zip(anchors, blocks):
        if block.strip() in base_text:
            continue
        position = base_text.find(anchor)
        if position < 0:
            raise SystemExit(f"Could not locate A15 Kbuild insertion point: {anchor}")
        base_text = base_text[:position] + block + base_text[position:]

    rx_bypass_block = (
        "ifeq ($(CONFIG_SUPPORT_WONDERTAP), y)\n"
        "    ccflags-y += -DCFG_SUPPORT_WONDERTAP_RX_BYPASS=1\n"
        "endif"
    )
    rx_bypass_pattern = re.compile(
        r"(?m)^ifeq \(\$\(CONFIG_SUPPORT_WONDERTAP\), y\)\n"
        r"\s*ccflags-y \+= -DCFG_SUPPORT_WONDERTAP_RX_BYPASS=([01])\n"
        r"endif$"
    )
    rx_bypass_matches = list(rx_bypass_pattern.finditer(base_text))
    if len(rx_bypass_matches) > 1:
        raise SystemExit("Found multiple WonderTap RX bypass Kbuild blocks")
    if rx_bypass_matches:
        match = rx_bypass_matches[0]
        if match.group(1) != "1":
            base_text = base_text[:match.start()] + rx_bypass_block + base_text[match.end():]
    else:
        if "CFG_SUPPORT_WONDERTAP_RX_BYPASS" in base_text:
            raise SystemExit("Found a WonderTap RX bypass flag outside the expected Kbuild block")
        support_flag_pattern = re.compile(
            r"(?m)^ifeq \(\$\(CONFIG_SUPPORT_WONDERTAP\), y\)\n"
            r"\s*ccflags-y \+= -DCFG_SUPPORT_WONDERTAP=1\n"
            r"else\n\s*ccflags-y \+= -DCFG_SUPPORT_WONDERTAP=0\nendif$"
        )
        support_flag_match = support_flag_pattern.search(base_text)
        if not support_flag_match:
            raise SystemExit("Could not locate the WonderTap support flag Kbuild block")
        insertion = support_flag_match.end()
        base_text = base_text[:insertion] + "\n\n" + rx_bypass_block + base_text[insertion:]
    return base_text


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--feature", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    base_root = args.base.resolve()
    feature_root = args.feature.resolve()

    changed_files = 0
    changed_lines = 0
    touched_paths: list[Path] = []
    ported_paths: list[str] = []
    for feature_path in feature_root.rglob("*"):
        if not feature_path.is_file():
            continue
        if feature_path.suffix not in {".c", ".h"} and not (
            feature_path.name.startswith("Kbuild") or feature_path.name == "Makefile"
        ):
            continue
        relative = feature_path.relative_to(feature_root)
        base_path = base_root / relative
        if relative.as_posix() == "Kbuild.main" and base_path.is_file():
            base_text = base_path.read_text(encoding="utf-8", errors="surrogateescape")
            feature_text = feature_path.read_text(encoding="utf-8", errors="surrogateescape")
            merged_text = port_kbuild(base_text, feature_text)
            if merged_text != base_text:
                base_path.write_bytes(merged_text.encode("utf-8", errors="surrogateescape"))
                changed_files += 1
                changed_lines += 23
                touched_paths.append(base_path)
                ported_paths.append(relative.as_posix())
                print("ported Kbuild.main: WonderTap target, RX bypass, flag, and object blocks")
            continue
        if not base_path.is_file():
            feature_text = feature_path.read_text(encoding="utf-8", errors="surrogateescape")
            if FEATURE.search(feature_text):
                base_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(feature_path, base_path)
                changed_files += 1
                changed_lines += len(feature_text.splitlines())
                touched_paths.append(base_path)
                ported_paths.append(relative.as_posix())
                print(f"added {relative.as_posix()}")
            continue

        base_lines = base_path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
        feature_lines = feature_path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
        if base_lines == feature_lines:
            continue
        merged, selected = feature_hunks(base_lines, feature_lines)
        merged, uni_cmd_lines = port_uni_cmd_hdr_trans(
            relative, base_lines, feature_lines, merged
        )
        selected += uni_cmd_lines
        merged, txd_lines = port_txd_v3_chksum_op(
            relative, base_lines, feature_lines, merged
        )
        selected += txd_lines
        merged, txd_api_lines = port_txd_chksum_callback_api(
            relative, base_lines, feature_lines, merged
        )
        selected += txd_api_lines
        merged, rxd_lines = port_rxd_v3_radiotap(
            relative, feature_lines, merged
        )
        selected += rxd_lines
        merged, rx_macro_lines = port_rx_group3_rcpi_macros(
            relative, base_lines, feature_lines, merged
        )
        selected += rx_macro_lines
        merged, mac_length_lines = port_mac_header_lengths(
            relative, base_lines, feature_lines, merged
        )
        selected += mac_length_lines
        merged, wlan_lib_lines = port_wlan_lib_apis(
            relative, base_lines, feature_lines, merged
        )
        selected += wlan_lib_lines
        merged, rlm_lines = port_rlm_abg_helper(
            relative, base_lines, feature_lines, merged
        )
        selected += rlm_lines
        merged, scan_handler_lines = port_scan_wondertap_beacon_handler(
            relative, base_lines, feature_lines, merged
        )
        selected += scan_handler_lines
        merged, pdma_predicate_lines = port_kal_is_pdma_scatter_allowed(
            relative, base_lines, feature_lines, merged
        )
        selected += pdma_predicate_lines
        merged, netdev_flag_lines = port_netdev_wonder_flag(
            relative, base_lines, feature_lines, merged
        )
        selected += netdev_flag_lines
        if selected == 0:
            continue
        merged, helper_lines = port_header_length_helper(relative, feature_lines, merged)
        selected += helper_lines
        merged, restored_endifs = restore_missing_feature_endifs(
            merged, feature_lines, relative
        )
        selected += restored_endifs
        base_path.write_bytes("".join(merged).encode("utf-8", errors="surrogateescape"))
        changed_files += 1
        changed_lines += selected
        touched_paths.append(base_path)
        ported_paths.append(relative.as_posix())
        print(f"ported {relative.as_posix()}: {selected} changed lines")

    patch_wonder_data_tx(base_root / "common/wlan_lib.c", base_root / "nic/nic_tx.c")
    patch_wonder_bulk_rate(base_root / "nic/nic_txd_v3.c")
    use_wonder_peer_tx(base_root / "nic/que_mgt.c")
    allow_wonder_peer_tx(base_root / "os/linux/gl_wondertap.c")
    disable_wonder_fixed_rate(base_root / "os/linux/gl_wondertap.c")
    keep_wonder_bss_on_peer_add(base_root / "os/linux/gl_wondertap.c")
    preserve_wonder_regulatory_domain(base_root / "os/linux/gl_wondertap.c")
    defer_wonder_bss_initialization(base_root / "os/linux/gl_wondertap.c")
    honor_wonder_20mhz(base_root / "os/linux/gl_wondertap.c")
    renew_wonder_channel_grant(base_root / "os/linux/gl_wondertap.c")
    map_wonder_sta_connection(base_root / "nic/nic_uni_cmd_event.c")
    route_wonder_action_frames(base_root / "nic/nic_rx.c")
    add_wonder_rx_counters(base_root / "nic/nic_rx.c")
    missing = [name for name in REQUIRED_FILES if not (base_root / name).is_file()]
    if missing:
        raise SystemExit("Required WonderTap source files are missing: " + ", ".join(missing))
    config = (base_root / "include/config.h").read_text(encoding="utf-8", errors="surrogateescape")
    rx_header = (base_root / "include/nic/nic_rx.h").read_text(
        encoding="utf-8", errors="surrogateescape"
    )
    rx_source = (base_root / "nic/nic_rx.c").read_text(
        encoding="utf-8", errors="surrogateescape"
    )
    kbuild = (base_root / "Kbuild.main").read_text(encoding="utf-8", errors="surrogateescape")
    if "#define CFG_SUPPORT_WONDERTAP 0" not in config:
        raise SystemExit("A15 WonderTap config defaults were not ported")
    if "nicRxHandleWonPkt(" not in rx_header:
        raise SystemExit("WonderTap RX handler prototype was not ported to nic_rx.h")
    action_match = re.search(
        r"\bnicRxProcessActionFrame\s*\([^;{}]*\)\s*\{",
        rx_source,
        re.S,
    )
    if not action_match:
        raise SystemExit("Cannot locate nicRxProcessActionFrame definition in nic_rx.c")
    action_open = rx_source.find("{", action_match.start())
    action_depth = 0
    action_end = None
    for index in range(action_open, len(rx_source)):
        if rx_source[index] == "{":
            action_depth += 1
        elif rx_source[index] == "}":
            action_depth -= 1
            if action_depth == 0:
                action_end = index + 1
                break
    if action_end is None:
        raise SystemExit("Unclosed nicRxProcessActionFrame definition in nic_rx.c")
    action_body = rx_source[action_open:action_end]
    if not wonder_action_routed(action_body):
        raise SystemExit("WonderTap management Action RX hook was not ported into nicRxProcessActionFrame")
    if "OS_OBJS += $(OS_DIR)gl_wondertap.o" not in kbuild:
        raise SystemExit("A15 WonderTap Kbuild object was not ported")
    if "ccflags-y += -DCFG_SUPPORT_WONDERTAP_RX_BYPASS=1" not in kbuild:
        raise SystemExit("WonderTap RX bypass is not enabled in the A15 Kbuild")
    data_match = re.search(
        r"\bnicRxProcessDataPacket\s*\([^;{}]*\)\s*\{",
        rx_source,
        re.S,
    )
    if not data_match:
        raise SystemExit("Cannot locate nicRxProcessDataPacket definition in nic_rx.c")
    data_open = rx_source.find("{", data_match.start())
    data_depth = 0
    data_end = None
    for index in range(data_open, len(rx_source)):
        if rx_source[index] == "{":
            data_depth += 1
        elif rx_source[index] == "}":
            data_depth -= 1
            if data_depth == 0:
                data_end = index + 1
                break
    if data_end is None:
        raise SystemExit("Unclosed nicRxProcessDataPacket definition in nic_rx.c")
    data_body = rx_source[data_open:data_end]
    if not re.search(
        r"#if\s+CFG_SUPPORT_WONDERTAP_RX_BYPASS\s+"
        r"if\s*\(\s*nicRxHandleWonPkt\s*\(\s*prAdapter\s*,\s*prSwRfb\s*\)\s*\)\s*"
        r"return\s*;\s*#endif\b",
        data_body,
        re.S,
    ):
        raise SystemExit("WonderTap data RX bypass hook was not ported into nicRxProcessDataPacket")
    check_preprocessor_balance(touched_paths)
    if changed_files < 29 or changed_lines < 200:
        raise SystemExit(
            f"Incomplete WonderTap port: {changed_files} files, {changed_lines} lines"
        )
    print(f"WonderTap port complete: {changed_files} files, {changed_lines} changed lines")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        report = [
            f"WonderTap A15 port: {changed_files} files, {changed_lines} changed lines",
            *sorted(set(ported_paths)),
        ]
        args.report.write_text("\n".join(report) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
