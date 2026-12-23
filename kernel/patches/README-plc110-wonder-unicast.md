# PLC110 Wonder unicast candidate

The working 1.65 port sends raw Wonder data using the MediaTek BMC station index. The vendor transmit path sets BMC and NO_ACK for that index and selects a fixed low rate. This makes the packet path independent of ordinary station rate selection. The actual over-the-air rate and the benefit of this candidate require a device measurement.

The 1.66 candidate queues one asynchronous Wonder peer creation at a time. Raw unicast uses the station only after the record is valid, in state 3 and transmit-enabled. Multicast, unknown peers and peers that are not ready retain the BMC path. Raw frames bypass reusable Ethernet descriptor templates and aggregation. The changes are restricted to the Wonder BSS.

Read-only module parameters `plc110_won_unicast` and `plc110_won_bmc_fallback` count descriptor selections. They do not establish successful delivery. Compare them with a completed file transfer and elapsed time. A device test should also confirm discovery, Wi-Fi and cellular service. The candidate has not been verified on a device.
