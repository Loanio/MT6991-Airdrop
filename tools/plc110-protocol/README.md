# PLC110 protocol service

This service adapts the Owly AWDL and AirDrop implementations to the PLC110 WonderTap radio. The Android app communicates with the service over the `owly-android` abstract Unix socket. The service checks the connecting UID and asks for user approval before receiving a file.

The radio follows the existing watchdog channel policy. For lower 5 GHz Wi-Fi frequencies the daemon prefers AWDL channel 6. For higher 5 GHz frequencies and other cases, including an unavailable Wi-Fi frequency, it prefers channel 149. The selected channel is passed to the session script and used by both the radio stack and protocol constraints. The share sheet and received AirDrop BLE advertisements can request one bounded scan of channels 6, 44, and 149 in preference order. Each channel is checked for twenty seconds of idle time. Radio startup waits for WonderTap readiness, and a failed preparation is cleaned up before retrying. Active peers, probes, requests, and transfers keep the current channel. The service returns to the preferred channel when idle after scanning. Opening the home screen alone does not start a scan. The PLC110 monitor uses a stable, locally administered address derived from its persistent TLS identity. Each session advances the service update index. The radio also uses the AWDL BSSID filter, a TCP MSS of 1344, and configurable unicast-copy counts. `PLC110_TX_COPIES=1` keeps the independent fixed-channel SYN sweep enabled and still requires hardware comparison. The service discovers peers through the radio and the AirDrop discovery exchange. The service reports packet-socket receive counts by AWDL frame type and transmit write results every 15 seconds. Accepted writes do not confirm over-the-air delivery. Received files appear in `Download/Owly`.

## Build

Install Rust with the `aarch64-linux-android` target and Android NDK r28c. Set `ANDROID_NDK_HOME` to the NDK directory and run:

```sh
bash tools/plc110-protocol/build.sh /tmp/plc110
PLC110_OWLY_BINARY=/tmp/plc110/plc110-owly \
PLC110_SPEED_VCMD_BINARY=/tmp/plc110/plc110-speed-vcmd \
python3 app/src/main/radio/package-mt6991.py
```

The GitHub Actions workflow builds the service, packages the radio, and produces a debug APK. The source patch applies to Owly revision `0f2ca4087e6d938d823e76c856fcd04d0a0162b6`. Owly is distributed under the MIT license.

Outgoing transfers use the matching receiver's mDNS capability flags to select the archive format. Unknown endpoints use the interoperable fallback format.

AWDL advertisements carry a nonzero Service Update Index while the receiver is running. This follows the observed Apple peer behavior described in [OPAirDrop](https://github.com/cyan-lamp/OPAirDrop/blob/main/crates/awdl/src/action.rs).

The daemon integration tests exercise IPv6 loopback, TLS, discovery, user acceptance and refusal, and byte-for-byte file transfers with gzip and DVZip. They run in the cloud protocol build.

The sender includes the receiver's IPv6 authority in the HTTP/1.1 Host header for discovery, offers and uploads.

Upload requests report the sum of the offered files' uncompressed sizes in TotalBytes.

Discovery requests include the configured sender computer name, model name and ID. The sender and receiver request a maximum TCP segment size of 1344 bytes within the AWDL MTU to reduce per-frame overhead. The 1344-byte receive limit leaves room for IPv6 and maximum TCP options within the 1450-byte AWDL MTU.

A refused connection to an inferred endpoint is retried after a 15-second cooldown. An advertised endpoint or a new discovery session clears that cooldown. Radio peers without a confirmed receiver do not prevent the share-sheet channel scan from continuing.

The receiver advertises the SHA-256 fingerprint of its persistent TLS certificate in the DNS-SD TXT `h` field. Its instance and sender ID are derived from that fingerprint. Transfer connections offer the same certificate when requested. Discovery connections omit a client certificate. An unanswered or interrupted offer is reported as a failure, while explicit HTTP 401 and 403 responses are reported as refusals.

A selected receiver whose last successful discovery is at least three seconds old is checked again after archive preparation. Discovery uses an anonymous TLS connection and the transfer opens its own connection with the device identity. Failed discovery probes remove the matching endpoint from the device list.

Unicast retry copies are scheduled one AWDL slot apart without blocking the radio receive loop. Pending retries are bounded and cancelled when the radio session stops. The radio log separates original writes, retry writes, and skipped retries.

BLE wake advertising uses a high-rate discovery profile while browsing, a low-power profile during transfers, and a balanced profile while waiting. On supported controllers, discovery alternates payload versions every 1.5 seconds within the same advertising set. The legacy advertiser remains available as a fallback. An active receiver keeps the current advertisement stable.


The PLC110 Wonder module receives the persistent AWDL address through its read-only module parameter at load time. The APK build waits for the matching cloud kernel build and packages its Wonder module.


The PLC110 provider guard checks the running WLAN and stock CCCI modules and the WLAN WonderTap symbol before starting the radio. The WLAN package leaves the vendor CCCI module untouched. Installation checks these prerequisites before replacing an existing installation. A missing prerequisite stops automatic retries until the service is disabled and enabled again. The HT capabilities advertisement preserves the full MCS mask and includes at least two mask bytes.

## Raw WLAN data frames

PLC110 emits three-address QoS data frames on the Wonder interface. The WLAN port bypasses Ethernet classification for these frames, preserves the QoS TID and 26-byte MAC header length, and supplies the actual receiver address to the transmit descriptor. The port rejects unsupported header layouts. Host tests exercise the generated classifier and the pinned source transformations.

Wonder session initialization and shutdown retain the platform's regulatory domain. The cached Wonder country field remains part of the driver interface. Channel selection must respect the platform's existing regulatory rules.

PLC110 sessions require the direct WLAN provider. They leave global kernel pointer and memory policies unchanged. A failed radio preparation stops after one attempt and cleans up the project interfaces where possible. PLC110 installation uses the existing KSU startup entry and preserves global radio configuration files.

A failed or stopped PLC110 radio session remains stopped until AirDrop is disabled and enabled again. The service reports the failure to the app and keeps the logs for diagnosis.

PLC110 also queues bounded link-layer unicast copies of IPv6 multicast DNS packets for known AWDL peers. The original multicast frame remains available for new peers. The IPv6 destination and UDP payload are unchanged. Cloud tests cover peer selection, packet validation and queue limits. This follows the directed multicast approach described by [OPAirDrop](https://github.com/cyan-lamp/OPAirDrop/blob/main/CHANGELOG.md) and still requires PLC110 hardware validation.

Master indication frames carry complete AWDL Service Response descriptors derived from the same PTR, SRV, TXT and AAAA records as the mDNS registration. The descriptor budget is bounded, and cloud tests cover encoding, framing and invalid inputs. Apple capture metadata confirms the presence of these TLVs. Their payload interoperability still requires device validation.

Received complete AirDrop SRV descriptors can supply the peer TCP port before mDNS resolves. The radio retains the endpoint and reports changes to the daemon. Malformed and fragmented descriptors are ignored. A resolved mDNS endpoint remains authoritative.

The AWDL DNS suffix encoding is checked against the public [service response fixtures](https://github.com/Pendia/Apple-AirDrop-AWDL-/tree/main/test_bins). Only complete SRV descriptors are used for endpoint discovery.

The PLC110 sender bounds its TCP send buffer to keep application writes paced by the AWDL link. The write timeout reports a transport timeout.

PLC110 retains transmitted TCP data until a cumulative peer acknowledgement arrives. When an acknowledgement is delayed, the oldest pending frame in each flow is retried across AWDL channel visits. Retries stop on acknowledgement or after the bounded retention period; periodic logs report pending frames and retry attempts.

The TCP retry tracker also observes selective acknowledgements. It stops replaying a frame after any part is acknowledged, and replaces it with the latest kernel retransmission when the sequence starts at the same byte.

The driver assigns MAC and AWDL data sequence numbers immediately before injection. Queued originals and retries share the same sequence space, including for multicast data.

TCP data and retries are scheduled in activity windows learned from received peer frames over multiple AWDL periods. The history expires after eight periods and transmission falls back to the normal scheduler when no recent window is known. The PLC110 TCP MSS is bounded at 1024 bytes.

TCP retries sweep the full channel-visit cycle without being restricted to previously learned receive windows. A kernel retransmission updates the stored frame while preserving the radio sweep's progress and deadline. The timestamp is refreshed from the latest kernel frame. Cloud tests cover replacement and sequence handling.

Fixed-channel radios advertise an AWDL 3.x election metric of 536, within the observed 505–536 range. Shared radios retain the initial metric of 60. This allows a fixed radio to become the synchronization master when management-frame reception is unavailable. Higher-metric peers can still be followed.

The radio driver supplies a randomized initial election counter. The node advances it while it is the master, using the interval observed in Apple action-frame captures. Counter wrap and transitions to a follower are covered by cloud tests.

The Android bridge limits send progress notifications to twice per second and
keeps clients connected when old broadcast events are skipped. The receiver
reports bytes written to staging with the offered uncompressed size when known.
A missing or overflowing offered size is reported as unknown. Unit tests cover
progress timing, size accounting, and a lagging bridge client.

Each Android send carries a request identifier. The service keeps the last 64
terminal results and returns a requested result after a reconnect or event
backlog. The frontend ignores results from older requests to the same peer.
Cancellation is scoped to the active request.

Uploads now group up to eight TCP segments into each 8.192 ms AWDL pacing interval. The 1344-byte MSS yields a 10,627-byte plaintext block for TLS 1.2 AES-GCM, giving a roughly 1 MB/s pacing ceiling before radio overhead and retries. A slow write consumes its interval. Progress reports are limited to twice per second and include the final byte count. For TLS 1.2 AES-GCM, the sender aligns each plaintext block to two negotiated TCP segments. Other suites and unusual MSS values retain the 2 KiB fallback.

The radio advances the first retry of an unacknowledged TCP segment when a later SACK indicates a gap. A 20 ms grace period allows reordered data to arrive. Later retries retain the existing schedule. Unit tests cover sequence wrap, flow isolation, overlap and retry timing.

PLC110 send sockets prefer BBR when the kernel permits it and retain the existing congestion control on failure. This setting applies to each project socket only. Tests cover an unavailable algorithm and continued socket use.

PLC110 outgoing file sockets request a TCP MSS of 1344 bytes to reduce radio frame overhead. Incoming sockets retain the 1024-byte bound. The outgoing limit leaves room for IPv6 and TCP options within the PLC110 1450-byte AWDL MTU.

When SACK identifies several missing ranges in one flow, the radio permits one early retry for each confirmed gap after the existing reordering grace. Subsequent retries retain the per-flow ordering. Tests cover multiple gaps and kernel retransmission replacement.

PLC110 requests HT MCS 7 when the peer advertises support. Large TCP data frames without an advertised HT rate request 24 Mbit/s, and software retries use the 12 Mbit/s basic rate. Radio captures and completed transfers are needed to verify the actual rate and throughput.

Large TCP frames use a 1.5 ms injection interval. Control traffic retains the 2 ms interval. The MediaTek WonderTap transmit path can discard radiotap rate requests, so pacing does not assume that the requested PHY rate is applied. Tests cover the traffic type and record-size bounds.

The baseline schedules ordinary data retries no sooner than 100 ms and uses the peer’s observed activity windows for the first two attempts. The PLC110 50 ms retry experiment halves only that minimum; the 20 ms SACK-gap grace and phase-aware scheduling remain unchanged. It is evaluated against native transfer captures before adoption. Later retries can explore other phases. The SYN sweep remains unchanged. A live capture found up to 75 injections of one TCP segment, so data retries no longer use the 12.5 ms SYN sweep. Tests cover retry spacing and phase fallback.

Bulk transmissions retain the final learned 16.384 ms bin of each observed peer activity window when sufficient history exists, leaving the preceding bins available for payload. Sparse observations retain the previous scheduling behavior. A live capture showed long TCP data gaps aligned with multiples of the 65.536 ms AWDL slot; the prior two-bin guard narrowed an already short observed window. Tests cover sparse history, expiry, one-bin guarding and period wrap. The expanded window still requires PLC110 comparison testing.
