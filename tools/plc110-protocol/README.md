# PLC110 protocol service

This service adapts the Owly AWDL and AirDrop implementations to the PLC110 WonderTap radio. The Android app communicates with the service over the `owly-android` abstract Unix socket. The service checks the connecting UID and asks for user approval before receiving a file.

By default, the radio uses channel 149, the AWDL BSSID filter, a TCP MSS of 600, and three transmissions of unicast data frames. The daemon and session script read `/data/adb/owly/plc110-channel` as their shared channel source. Values `6`, `44`, and `149` are supported. A missing or invalid value defaults to `149`. The service discovers peers through the radio and the AirDrop discovery exchange. Received files appear in `Download/Owly`.

## Build

Install Rust with the `aarch64-linux-android` target and Android NDK r28c. Set `ANDROID_NDK_HOME` to the NDK directory and run:

```sh
bash tools/plc110-protocol/build.sh /tmp/plc110
PLC110_OWLY_BINARY=/tmp/plc110/plc110-owly \
PLC110_SPEED_VCMD_BINARY=/tmp/plc110/plc110-speed-vcmd \
python3 app/src/main/radio/package-mt6991.py
```

The GitHub Actions workflow builds the service, packages the radio, and produces a debug APK. The source patch applies to Owly revision `0f2ca4087e6d938d823e76c856fcd04d0a0162b6`. Owly is distributed under the MIT license.
