# Reference USB traffic of the vendor SDK

Each `*.json.gz` is one run of Hantek's Android SDK (`ht6000api.aar`, classes
`q`/`v`) on a desktop JVM against a recording fake device: open, configure with
the settings in `args`, one capture. `records` lists every transfer in order;
the `result` record holds the SDK's decoded samples per channel and its
volts-per-code factor.

The fake device answers EEPROM reads from `backup/data-factory-2016`,
reports FPGA version `args.fpga` (0xD001, read from the real device), status
`args.status` and capture pointer `args.ptr`, and returns a deterministic ramp
in the 28..228 ADC window as sample data.

Known properties of the SDK captured here:
- Timebases up to Tdiv200ns (Tdiv500ns with 2 channels, Tdiv1us with 3-4)
  produce identical hardware traffic; the SDK interpolates for display.
- AC and GND coupling produce identical traffic; GND is applied in software.
- Normal and Single sweep produce identical traffic; Single is app-level.
- A pointer reply with bit 31 set overflows the SDK's int arithmetic and the
  capture is abandoned (`ptr_4294901760_*`).

Vectors depend on the FPGA version (the SDK switches code paths at 0xB002).
Regenerate with `harness/gen_vectors.py` (see `harness/README.md`); the
vendor SDK it runs is not part of this repository.
