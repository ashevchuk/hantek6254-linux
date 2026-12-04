# SDK harness: recording reference traffic

The test vectors in `hantek6254/tests/vectors/` were recorded by running
Hantek's Android SDK (`ht6000api.aar`) on a desktop JVM against a fake
device. The SDK is not part of this repository; this folder holds only the
code around it:

- `src/android/...`: minimal stand-ins for the Android classes the SDK uses
  (`UsbDeviceConnection`, `UsbInterface`, `UsbEndpoint`, and `Context` and
  `AssetManager` so the classes load).
- `src/com/hantek/ht6000api/HantekNative.java`: replaces the SDK's JNI
  class so its Android-only DSP library is never loaded. The capture path
  used here does not need it.
- `RecordingConnection.java`: the fake device. It answers EEPROM reads from
  `backup/data-factory-2016`, reports the given FPGA version, status and
  capture pointer, returns a deterministic ramp as sample data, and prints
  every transfer as one JSON line.
- `VectorHarness.java`: opens the SDK device class, stops its polling
  thread, applies the settings given as `key=value` arguments, runs the
  SDK's configure routine and one capture, then prints the decoded samples.
- `gen_vectors.py`: runs the harness for all scenarios and writes
  `*.json.gz` files.

## Getting the SDK

The `.aar` is bundled with the open-source Android app
[hackhantek/hantek6004](https://github.com/hackhantek/hantek6004) at
`app/libs/ht6000api.aar`. The vectors were recorded from the file with
SHA-256 `d3f9ae6b4fb5db6269e98606e0b64a7766edc9000ed60d8c27c3dfe595fdd629`.

```
mkdir -p vendor
curl -L -o vendor/ht6000api.aar \
  https://github.com/hackhantek/hantek6004/raw/master/app/libs/ht6000api.aar
sha256sum vendor/ht6000api.aar
(cd vendor && unzip -o ht6000api.aar classes.jar)
```

`vendor/` and `build/` are ignored by git.

`roll=1 ptrs=p1,p2,...` makes the harness run the SDK's roll read once
per pointer reply instead of a capture and print the SDK's read state after
each; the `roll_*` vectors cover 1-4 channels, odd gaps, capped reads and
the buffer wrap.

## Building and running

```
javac -d build -cp vendor/classes.jar $(find src -name '*.java')
python3 gen_vectors.py /tmp/vectors
diff -r /tmp/vectors ../hantek6254/tests/vectors
```

The output is deterministic; with the same `.aar` and EEPROM data the
files are byte-identical to the committed ones (except `README.md`). The
SDK classes are package-private, so the harness lives in their package
and reaches the synthetic configure accessor and the protocol object
through reflection.
