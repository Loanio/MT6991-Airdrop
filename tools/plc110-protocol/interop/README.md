# AirDrop interoperability tests

Run `bash tools/plc110-protocol/test-interop.sh` with Git and stable Rust installed.
The script checks out the pinned OPAirDrop revision and prepares the same patched Owly
sources used for PLC110 builds. Tests exchange discovery, offers and gzip or DVZip
archives over IPv6 loopback and TLS, then compare the extracted file bytes.

The suite also cross-parses AWDL presence and IPv6 data frames in both directions.
These tests exercise independent AWDL, HTTP, plist and archive implementations.
They do not exercise a physical AWDL radio or an Apple device. OPAirDrop is
used only by this test project and is not included in the PLC110 binary or APK.
