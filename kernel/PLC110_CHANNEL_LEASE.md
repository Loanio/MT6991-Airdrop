# PLC110 Wonder channel requests

The MediaTek Wonder state machine requests the channel when the BSS starts and releases the request on its normal-state timeout. The project previously left that request released for the rest of the session. The WLAN trace showed the initial grant followed by the timeout. The 1.0.82 upload also lost all observed peer traffic while the userspace socket continued accepting writes. The connection between these observations needs device validation.

The PLC110 port now renews a request while the Wonder BSS is active and in the normal state. It requests at most 2,000 ms and schedules renewal halfway through a matching CNM grant, capped at 1,500 ms. The normal timeout provides a retry if a grant is delayed or absent. Idle, stopped and stale-token grants do not start renewal. The station creation and CCCI paths remain unchanged.

The port tests validate the generated state and token checks and reject unexpected vendor layouts. A matching kernel build and ABI validation are required before a device test. Observe WLAN and cellular health during the first boot and stop if either regresses.
