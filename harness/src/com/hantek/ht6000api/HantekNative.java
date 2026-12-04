package com.hantek.ht6000api;

/** Shadows the SDK class so the Android-only DSP library is never loaded. */
final class HantekNative {
    static void dsoSFProcessInsertData(short[] a, short[] b, short[] c, short[] d, int i1, int i2, int i3,
                                       int i4, int i5, int i6, int i7, int i8, int i9, int i10, int i11) {
        throw new UnsupportedOperationException("interpolation path reached; use a slower timebase");
    }
    static void ht_measure_init(int a, int b, int c, int d) {}
    static void ht_measure_update_channel(int a, short[] b, int c, double d, double e, int f) {}
    static double ht_automeasure_result(int a, int b) { return 0; }
    static int ht_measure_calc_vpp(short[] a, int b) { return 0; }
    static int ht_measure_calc_wave_center(short[] a, int b) { return 0; }
    static int ht_fft(short[] a, int b, double c, int d, double[] e, int f, double[] g, int h, double[] i,
                      int j, int[] k, int l) { return 0; }
}
