# PLC110 Wonder unicast experiments

The 1.65 port uses the MediaTek BMC station index for raw Wonder data. This preserves the 802.11 destination and avoids creating a firmware station. A 32 MiB transfer completed in both 1.94 and 1.95 at approximately 38 KiB/s.

The 1.66 candidate did not discover the Mac in its single test. The 1.67 candidate limited asynchronous peer creation and station selection to frames of at least 1000 bytes. It briefly discovered the Mac, then its single upload failed with an HTTP write timeout. The unicast selection counter remained zero, and the BMC fallback counter reached 1041. The project radio reported ENETDOWN. A causal link between peer initialization and the radio interruption is unconfirmed.

The 1000-byte gate also excludes the normal bulk data frames produced with the project's 600-byte TCP MSS. The 1.68 candidate restores the 1.65 station behavior and evaluates the narrower descriptor-rate change documented in README-plc110-wonder-bulk-rate.md.
