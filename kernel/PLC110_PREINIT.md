# PLC110 preinit provider handling

The WLAN provider consists of cfg80211, mac80211 and the WonderTap WLAN module. The stock vendor dependency list controls their boot order. The project must preserve the vendor file's SELinux label on each decompressed bind source. A file created under /dev otherwise receives the device label and may be rejected by the Android module loader.

The preinit helper reads the original label, applies it to the temporary file, sets mode 0644 and verifies the label before binding. If any operation fails, the target remains untouched and the group helper rolls back completed binds. The preinit stage runs before Android loads its SELinux policy. Before binding, the group helper durably creates a boot-pending marker in the versioned stage. A subsequent boot with that marker present leaves the stock modules untouched. The service clears the marker only after the project provider, boot completion, baseband property, wlan0 and RIL service are present. With an unlocked SIM and airplane mode off, it also waits for a current voice or data registration in service. Airplane mode and absent or locked SIMs cannot establish cellular registration and are handled separately. Host tests exercise the syscall results and ordering. Hardware validation is still required.

The vendor sets vendor.all.modules.ready during early-init, before insmod_sh has finished. The project fallback waits for init.svc.insmod_sh to stop and for the existing CCCI, rfkill, libarc4 and connectivity providers to load. It checks all three bind mounts before invoking modprobe once, then records the loader output and verifies the project symbol. It never unloads or replaces CCCI. Identical compressed payloads can be hard-linked from the previous stage to conserve metadata space. Installation verifies each staged copy before publishing it.

## Recovery

Disable the module through KernelSU's module manager or `ksud module disable mt6991_z_airdrop_wondertap` and check `ksud module preinit status` before rebooting. KernelSU copies enabled preinit resources to metadata for the next boot. Moving the module directory alone can leave the cached preinit action active for one more boot. The boot-pending marker provides an additional fallback when the preceding boot was unconfirmed. Keep the original CCCI provider unchanged.

After reboot, verify boot completion, the baseband property, the WLAN interface and the absence of project bind mounts. If the module is disabled, the stock WLAN provider should remain available.

The PLC110 protocol service starts when its own `plc110-enabled` marker is present. The boot entry does not depend on the vendor sharing setting.

The WLAN RX diagnostic exposes `plc110_won_rx_routed` at the direct Wonder data routing handler. The regular `plc110_won_rx_data` counter classifies raw AWDL frames at the data handler. The routed counter records successful Wonder BSS routing. The counters can overlap and should be read separately.

The registration check is a boot-time safeguard. It cannot establish call quality,
mobile data throughput or continued modem stability. If the check times out,
the module is disabled for the next boot and the pending marker remains in place.
An out-of-coverage SIM can also cause the safeguard to leave the stock fallback
in place.

The service checks the pending marker in the same versioned stage as preinit. Source and package tests verify this path against the module version.

The boot guard requires six consecutive successful checks, five seconds apart, within 24 attempts. An interrupted sequence restarts the count. This observes initial stability and cannot guarantee later modem health.

## PLC110 1.64 firmware assertion

The 1.64 Wonder unicast station path caused a WLAN firmware assertion and reset on PLC110. The project returns to the 1.63 BMC descriptor path and disables automatic Wonder peer creation. The reset was observed approximately 180 ms after station creation. Do not enable station creation on this firmware without a validated MTK firmware implementation.
