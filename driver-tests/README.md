# Tests for the libsigrok driver

The libsigrok driver `hantek-6xx4` is developed in a libsigrok tree (branch
`hantek-6xx4`). `run.sh` checks its command encoding against the same
recorded Android SDK traffic as the Python tool:

```
driver-tests/run.sh /path/to/libsigrok      # a configured tree with config.h
```

`gen_cases.py` turns `hantek6254/tests/vectors` into a plain text case file
(settings, calibration tables, expected configure commands, capture
pointers with the expected read address, the raw-to-code table).
`test_protocol.c` is compiled with the driver's `protocol.c` and compares,
for every vector, each command the driver builds and the read start
address. It stubs the few libsigrok internals that `protocol.c` references
for acquisition, which the test never calls.
