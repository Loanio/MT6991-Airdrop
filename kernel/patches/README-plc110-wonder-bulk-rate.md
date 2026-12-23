# PLC110 Wonder bulk transmit rate

The MediaTek driver selects the BMC station index for the proven 1.65 raw Wonder path. Its fixed-rate descriptor path can select a low basic rate. The 1.68 candidate retains that station behavior and requests OFDM 24 Mb/s for eligible raw unicast data frames of at least 512 bytes on 2.4 GHz. It preserves vendor coexistence limits and special spatial-index rates. Management, multicast, other BSSs, other bands and explicitly selected higher rates keep the vendor behavior.

The read-only module parameter `plc110_won_bulk_rate` counts descriptors for which the project requested 24 Mb/s. It does not report over-the-air rate, acknowledgement or delivery. The BMC path still lacks normal unicast acknowledgement, and the higher requested rate may reduce reliability. A single device transfer can establish whether this candidate helps.

KSU 1.68 retains the 1.65 staging fallback and does not replace CCCI. Installation and reboot require a separate device authorization.
