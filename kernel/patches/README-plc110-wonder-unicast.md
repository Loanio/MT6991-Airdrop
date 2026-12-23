# PLC110 Wonder unicast candidate

The working 1.65 port sends raw Wonder data using the MediaTek BMC station index. The vendor transmit path sets BMC and NO_ACK for that index and selects a fixed low rate. The actual over-the-air rate and any benefit require a device measurement.

The 1.66 candidate did not discover the Mac during the single 32 MiB test. No file was sent and the unicast-selection counter remained zero. The cause is unconfirmed.

The 1.67 candidate preserves the 1.65 BMC path for multicast, discovery and frames shorter than 1000 bytes. It queues at most one asynchronous peer creation for larger unicast data. A station is selected only after it is valid, in state 3 and transmit-enabled. Selected raw unicast frames bypass reusable Ethernet descriptor templates and aggregation. All changes are restricted to the Wonder BSS.

Read-only module parameters `plc110_won_unicast` and `plc110_won_bmc_fallback` count descriptor selections. They do not establish successful delivery. Compare them with discovery, file completion and elapsed time. A device test should also confirm Wi-Fi and cellular service. The candidate has not been verified on a device.
