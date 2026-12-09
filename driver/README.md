# libsigrok driver `hantek-6xx4`

The driver as a patch series against libsigrok git master (base commit
`0bc24877`, "bindings/python: Add __repr__() to 'ChannelGroup' class").
The same commits are the branch `hantek-6xx4` of
[libsigrok-hantek6xx4](https://github.com/ashevchuk/libsigrok-hantek6xx4).

| Patch | Content |
|---|---|
| 0001 | driver skeleton (sigrok-util `new-driver`) |
| 0002 | base driver: start-up, calibration, channels, V/div, coupling, probe factor, timebase, edge trigger, auto/normal sweep, frames of 4096 samples |
| 0003 | record lengths up to 65024 / 32256 / 15872 samples (`buffersize`) |
| 0004 | roll mode from 500 ms/div, timebases to 1000 s/div, `limit_samples`, `limit_msec` |
| 0005 | peak detection |
| 0006 | bandwidth limit (`filter`), sample rate as a 125 MHz divider (`samplerate`), unsigned capture pointer |
| 0007 | acquisition stop handled in the session thread (stopping from PulseView's GUI thread) |
| 0008 | sample values with enough digits to resolve one ADC step |
| 0009 | trigger position also as `capture_ratio` (percent), the form PulseView offers |

## Build

```
git clone https://github.com/sigrokproject/libsigrok.git
cd libsigrok
git checkout -b hantek-6xx4 0bc24877
git am /path/to/hantek6254-linux/driver/*.patch
./autogen.sh
./configure --prefix=$HOME/opt/sigrok --enable-hantek-6xx4
make -j$(nproc) && make install
```

Then build sigrok-cli (or PulseView, see `../pulseview/`) from git against that prefix
(`PKG_CONFIG_PATH=$HOME/opt/sigrok/lib/pkgconfig`) and run it with
`LD_LIBRARY_PATH=$HOME/opt/sigrok/lib`. The keys are listed in the main
README. `driver-tests/run.sh /path/to/libsigrok` checks the command
encoding against the recorded SDK traffic.

The patches may apply to later libsigrok revisions as well; they touch
only `configure.ac`, `Makefile.am` (one block each) and the driver's own
directory.
