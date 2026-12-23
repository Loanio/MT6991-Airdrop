# PLC110 Wonder bulk transmit rate

The MediaTek driver uses the BMC station index for the 1.65 raw Wonder path. The 1.68 candidate inspected packet bytes in the TX descriptor path. A real boot crashed at that access in `nic_txd_v3_set_pkt_fixed_rate_option`. Internal management frames can carry a raw buffer in `prPacket`, which the skb accessor cannot safely interpret.

The 1.69 candidate uses the classified MSDU metadata. It requests OFDM 24 Mb/s for eligible raw unicast QoS data frames of at least 512 bytes on 2.4 GHz. Management packets, other sources, other BSSs, other bands, coexistence limits and special spatial-index rates retain the vendor behavior.

The read-only module parameter `plc110_won_bulk_rate` counts descriptors requesting 24 Mb/s. It does not measure the over-the-air rate, acknowledgement or delivery. The BMC path lacks normal unicast acknowledgement and the requested rate may reduce reliability.

KSU 1.69 retains the 1.65 staging fallback and does not replace CCCI. Installation and reboot require a separate device authorization.
