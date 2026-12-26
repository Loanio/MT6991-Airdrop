#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
destination="${1:?Provide a destination for the patched upstream checkout}"
git clone --quiet --no-checkout "${PLC110_UPSTREAM:-https://github.com/t4t5/owly.git}" "$destination"
git -C "$destination" checkout --quiet --detach 0f2ca4087e6d938d823e76c856fcd04d0a0162b6
git -C "$destination" apply --check "$here/owly.patch"
git -C "$destination" apply "$here/owly.patch"
git -C "$destination" apply --check "$here/qos-data.patch"
git -C "$destination" apply "$here/qos-data.patch"
git -C "$destination" apply --check "$here/service-advertisement.patch"
git -C "$destination" apply "$here/service-advertisement.patch"
git -C "$destination" apply --check "$here/ht-capabilities.patch"
git -C "$destination" apply "$here/ht-capabilities.patch"
git -C "$destination" apply --check "$here/monitor-diagnostics.patch"
git -C "$destination" apply "$here/monitor-diagnostics.patch"
git -C "$destination" apply --check "$here/sender-stages.patch"
git -C "$destination" apply "$here/sender-stages.patch"
git -C "$destination" apply --check "$here/host-header.patch"
git -C "$destination" apply "$here/host-header.patch"
git -C "$destination" apply --check "$here/upload-total.patch"
git -C "$destination" apply "$here/upload-total.patch"
git -C "$destination" apply --check "$here/discovery-segments.patch"
git -C "$destination" apply "$here/discovery-segments.patch"
git -C "$destination" apply --check "$here/identity-advertisement.patch"
git -C "$destination" apply "$here/identity-advertisement.patch"
git -C "$destination" apply --check "$here/refresh-discovery.patch"
git -C "$destination" apply "$here/refresh-discovery.patch"
git -C "$destination" apply --check "$here/paced-transmissions.patch"
git -C "$destination" apply "$here/paced-transmissions.patch"
git -C "$destination" apply --check "$here/directed-mdns.patch"
git -C "$destination" apply "$here/directed-mdns.patch"
git -C "$destination" apply --check "$here/awdl-service-responses.patch"
git -C "$destination" apply "$here/awdl-service-responses.patch"
git -C "$destination" apply --check "$here/awdl-service-discovery.patch"
git -C "$destination" apply "$here/awdl-service-discovery.patch"
git -C "$destination" apply --check "$here/mdns-hop-limit.patch"
git -C "$destination" apply "$here/mdns-hop-limit.patch"
git -C "$destination" apply --check "$here/mdns-shared-socket.patch"
git -C "$destination" apply "$here/mdns-shared-socket.patch"
git -C "$destination" apply --check "$here/mdns-native-fixture.patch"
git -C "$destination" apply "$here/mdns-native-fixture.patch"
git -C "$destination" apply --check "$here/mdns-native-txt.patch"
git -C "$destination" apply "$here/mdns-native-txt.patch"
git -C "$destination" apply --check "$here/native-decline.patch"
git -C "$destination" apply "$here/native-decline.patch"
git -C "$destination" apply --check "$here/native-discover.patch"
git -C "$destination" apply "$here/native-discover.patch"
git -C "$destination" apply --check "$here/tls12-transfer.patch"
git -C "$destination" apply "$here/tls12-transfer.patch"
git -C "$destination" apply --check "$here/paced-upload.patch"
git -C "$destination" apply "$here/paced-upload.patch"
git -C "$destination" apply --check "$here/scheduled-transmissions.patch"
git -C "$destination" apply "$here/scheduled-transmissions.patch"
git -C "$destination" apply --check "$here/fresh-transfer.patch"
git -C "$destination" apply "$here/fresh-transfer.patch"
git -C "$destination" apply --check "$here/independent-transmissions.patch"
git -C "$destination" apply "$here/independent-transmissions.patch"
git -C "$destination" apply --check "$here/observed-airtime.patch"
git -C "$destination" apply "$here/observed-airtime.patch"
git -C "$destination" apply --check "$here/bounded-airtime.patch"
git -C "$destination" apply "$here/bounded-airtime.patch"
git -C "$destination" apply --check "$here/phase-retries.patch"
git -C "$destination" apply "$here/phase-retries.patch"
git -C "$destination" apply --check "$here/phase-distribution.patch"
git -C "$destination" apply "$here/phase-distribution.patch"
git -C "$destination" apply --check "$here/syn-sweep.patch"
git -C "$destination" apply "$here/syn-sweep.patch"
git -C "$destination" apply --check "$here/permission-stage.patch"
git -C "$destination" apply "$here/permission-stage.patch"
git -C "$destination" apply --check "$here/tcp-send-buffer.patch"
git -C "$destination" apply "$here/tcp-send-buffer.patch"
git -C "$destination" apply --check "$here/ack-retry.patch"
git -C "$destination" apply "$here/ack-retry.patch"
git -C "$destination" apply --check "$here/selective-retry.patch"
git -C "$destination" apply "$here/selective-retry.patch"
git -C "$destination" apply --check "$here/sequence-at-send.patch"
git -C "$destination" apply "$here/sequence-at-send.patch"
git -C "$destination" apply --check "$here/phase-window.patch"
git -C "$destination" apply "$here/phase-window.patch"
git -C "$destination" apply --check "$here/retry-timestamp.patch"
git -C "$destination" apply "$here/retry-timestamp.patch"
git -C "$destination" apply --check "$here/tcp-link-ack.patch"
git -C "$destination" apply "$here/tcp-link-ack.patch"

git -C "$destination" apply --check "$here/monitor-reconnect.patch"
git -C "$destination" apply "$here/monitor-reconnect.patch"

git -C "$destination" apply --check "$here/track-acked-data.patch"
git -C "$destination" apply "$here/track-acked-data.patch"
git -C "$destination" apply --check "$here/monitor-down-backoff.patch"
git -C "$destination" apply "$here/monitor-down-backoff.patch"

git -C "$destination" apply --check "$here/retry-phase-continuity.patch"
git -C "$destination" apply "$here/retry-phase-continuity.patch"

git -C "$destination" apply --check "$here/fixed-radio-election.patch"
git -C "$destination" apply "$here/fixed-radio-election.patch"

git -C "$destination" apply --check "$here/election-counter.patch"
git -C "$destination" apply "$here/election-counter.patch"

git -C "$destination" apply --check "$here/receive-progress.patch"
git -C "$destination" apply "$here/receive-progress.patch"

git -C "$destination" apply --check "$here/upload-latency.patch"
git -C "$destination" apply "$here/upload-latency.patch"

git -C "$destination" apply --check "$here/sack-fast-retry.patch"
git -C "$destination" apply "$here/sack-fast-retry.patch"

git -C "$destination" apply --check "$here/bbr-sender.patch"
git -C "$destination" apply "$here/bbr-sender.patch"

git -C "$destination" apply --check "$here/sender-keepalive.patch"
git -C "$destination" apply "$here/sender-keepalive.patch"

git -C "$destination" apply --check "$here/sender-segment.patch"
git -C "$destination" apply "$here/sender-segment.patch"



git -C "$destination" apply --check "$here/sack-parallel-retry.patch"
git -C "$destination" apply "$here/sack-parallel-retry.patch"

git -C "$destination" apply --check "$here/bulk-rate.patch"
git -C "$destination" apply "$here/bulk-rate.patch"

git -C "$destination" apply --check "$here/rate-pacing.patch"
git -C "$destination" apply "$here/rate-pacing.patch"

# @brief Align TLS upload records and pace bulk traffic independently of requested PHY rates.
git -C "$destination" apply --check "$here/aligned-upload.patch"
git -C "$destination" apply "$here/aligned-upload.patch"

# @brief Pace TCP data retries separately from the SYN sweep.
git -C "$destination" apply --check "$here/data-retry-window.patch"
git -C "$destination" apply "$here/data-retry-window.patch"

# @brief Reserve the end of observed peer windows for bulk data.
git -C "$destination" apply --check "$here/data-window-guard.patch"
git -C "$destination" apply "$here/data-window-guard.patch"

# @brief Keep TCP ACK feedback immediate instead of phase-gating it.
git -C "$destination" apply --check "$here/ack-window-bypass.patch"
git -C "$destination" apply "$here/ack-window-bypass.patch"

# @brief Spread pure TCP ACK copies across AWDL slot opportunities.
git -C "$destination" apply --check "$here/ack-copy-spacing.patch"
git -C "$destination" apply "$here/ack-copy-spacing.patch"

# @brief Preserve the SYN sweep while reducing ordinary unicast copies.
git -C "$destination" apply --check "$here/single-data-copy-preserve-syn.patch"
git -C "$destination" apply "$here/single-data-copy-preserve-syn.patch"
