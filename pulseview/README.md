# PulseView patch

A ready-built PulseView with this patch and the `hantek-6xx4` driver is
released as an AppImage in
[pulseview-hantek6xx4](https://github.com/ashevchuk/pulseview-hantek6xx4/releases).

PulseView's device popup does not show the trigger level, the horizontal
trigger position or peak detection, although oscilloscope drivers offer
them (`SR_CONF_TRIGGER_LEVEL`, `SR_CONF_HORIZ_TRIGGERPOS`,
`SR_CONF_PEAK_DETECTION`). The patch adds the three controls; it is
independent of the Hantek driver and helps every scope driver with these
keys. Base: PulseView git master `af021987`.

Without the patch PulseView still sets the trigger position, through the
driver's `SR_CONF_CAPTURE_RATIO` ("Pre-trigger capture ratio", percent),
but not the trigger level or peak detection.

## Build

```
git clone https://github.com/sigrokproject/pulseview.git
cd pulseview
git checkout -b scope-trigger-options af021987
git am /path/to/hantek6254-linux/pulseview/*.patch
mkdir build && cd build
PKG_CONFIG_PATH=$HOME/opt/sigrok/lib/pkgconfig cmake .. \
    -DCMAKE_INSTALL_PREFIX=$HOME/opt/sigrok -DCMAKE_INSTALL_RPATH=$HOME/opt/sigrok/lib
make -j$(nproc) && make install
```

PulseView from git needs libsigrok and libsigrokdecode from git in the
same prefix, and Boost.

## Using the scope in PulseView

- Channel options (the probe button): probe factor, coupling, V/div and
  bandwidth limit (Filter) per channel. The probe factor defaults to 1x;
  set it to the probe's attenuation, or every voltage reads too low.
- The V/div shown next to each trace is PulseView's display scale, chosen
  automatically from the data; it is not the scope's V/div.
- Device options (the settings button): continuous (auto) sampling,
  frame limit, timebase, record length, trigger source, slope, level and
  position, peak detection.
- PulseView keeps every frame as a segment; set a frame limit for long
  sessions.
- Clicking Run/Stop again while an acquisition is starting (about 0.3 s)
  can hang PulseView: it treats the acquisition as stopped until the
  driver's start returns.
