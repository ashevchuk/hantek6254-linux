package com.hantek.ht6000api;

import android.hardware.usb.UsbEndpoint;
import android.hardware.usb.UsbInterface;
import com.hantek.ht6000api.ht6000.InputCoupling;
import com.hantek.ht6000api.ht6000.TimeBase;
import com.hantek.ht6000api.ht6000.TriggerSlope;
import com.hantek.ht6000api.ht6000.TriggerSweep;
import com.hantek.ht6000api.ht6000.VoltsPerDivision;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.Map;

/**
 * Runs the vendor SDK against a recording fake device and prints the USB traffic.
 *
 * Arguments: eeprom-data-dir [key=value ...]. Keys (comma lists are per channel):
 * en=1,0,0,0 vdiv=Vdiv1V,... cpl=DC,... level=192,160,96,64 tb=Tdiv1ms
 * sweep=Auto slope=Rising src=0 tlevel=128 hpos=50 fpga=0 status=3 ptr=0
 * roll=1 ptrs=p1,p2,... runs the SDK's roll read once per pointer reply instead of a capture.
 */
public final class VectorHarness {
    private static final int BULK = 2;

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("usage: VectorHarness <eeprom-backup-data-dir> [key=value ...]");
            System.exit(2);
        }
        Map<String, String> opt = new HashMap<>(Map.of(
                "en", "1,0,0,0", "vdiv", "Vdiv1V,Vdiv1V,Vdiv1V,Vdiv1V", "cpl", "DC,DC,DC,DC",
                "level", "192,160,96,64", "tb", "Tdiv1ms", "sweep", "Auto", "slope", "Rising",
                "src", "0", "tlevel", "128", "hpos", "50"));
        opt.putAll(Map.of("fpga", "0", "status", "3", "ptr", "0", "roll", "0", "ptrs", ""));
        for (int i = 1; i < args.length; i++) {
            String[] kv = args[i].split("=", 2);
            if (!opt.containsKey(kv[0])) {
                throw new IllegalArgumentException("unknown key: " + kv[0]);
            }
            opt.put(kv[0], kv[1]);
        }

        RecordingConnection connection = new RecordingConnection(Path.of(args[0]), System.out);
        connection.fpgaVersion = Integer.parseInt(opt.get("fpga"));
        connection.status = Integer.parseInt(opt.get("status"));
        connection.pointer = Long.parseLong(opt.get("ptr"));
        UsbInterface usbInterface = new UsbInterface(new UsbEndpoint(0x02, BULK), new UsbEndpoint(0x86, BULK));

        q device = new q();
        connection.mark("open");
        device.open(connection, usbInterface);
        device.u = true; // stop the SDK polling thread before settings make it start capturing
        java.lang.reflect.Field pollThread = q.class.getDeclaredField("B");
        pollThread.setAccessible(true);
        ((Thread) pollThread.get(device)).join();
        device.loadDefaultSettings();

        String[] en = opt.get("en").split(","), vdiv = opt.get("vdiv").split(","),
                cpl = opt.get("cpl").split(","), level = opt.get("level").split(",");
        for (int ch = 0; ch < 4; ch++) {
            Channel c = device.getChannels()[ch];
            c.setEnabled(en[ch].equals("1"));
            c.setVoltsPerDivision(VoltsPerDivision.valueOf(vdiv[ch]));
            c.setInputCoupling(InputCoupling.valueOf(cpl[ch]));
            c.setLevel(Integer.parseInt(level[ch]));
        }
        device.setTimeBase(TimeBase.valueOf(opt.get("tb")));
        u trigger = device.getTrigger();
        trigger.b = TriggerSweep.valueOf(opt.get("sweep"));
        trigger.d = TriggerSlope.valueOf(opt.get("slope"));
        trigger.f = Integer.parseInt(opt.get("src"));
        trigger.e = Integer.parseInt(opt.get("tlevel"));
        trigger.a(Integer.parseInt(opt.get("hpos")));

        boolean roll = opt.get("roll").equals("1");
        if (roll) {
            device.a(com.hantek.ht6000api.ht6000.CaptureMode.Roll);
        }

        connection.mark("configure");
        // The SDK's configure and protocol accessors are synthetic statics javac will not call directly.
        java.lang.reflect.Method configure = q.class.getDeclaredMethod("d", q.class);
        configure.setAccessible(true);
        configure.invoke(null, device);

        connection.mark("capture");
        java.lang.reflect.Field protocolField = q.class.getDeclaredField("z");
        protocolField.setAccessible(true);
        f protocol = (f) protocolField.get(device);
        // Package com.hantek.ht6000api.a is shadowed by class com.hantek.ht6000api.a in source.
        java.lang.reflect.Method voltsPerDiv = Class.forName("com.hantek.ht6000api.a.j").getDeclaredMethod(
                "a", VoltsPerDivision.class, com.hantek.ht6000api.ht6000.AttenuationFactor.class);
        voltsPerDiv.setAccessible(true);
        if (roll) {
            for (String p : opt.get("ptrs").split(",")) {
                connection.pointer = Long.parseLong(p);
                connection.mark("roll_read");
                int got = protocol.b(device.getChannels()[0].getSamples(), device.getChannels()[1].getSamples(),
                        device.getChannels()[2].getSamples(), device.getChannels()[3].getSamples(), device.b);
                System.out.printf("{\"roll\":{\"received\":%d,\"last\":%d,\"count\":%d}}%n",
                        got, device.b.l, device.b.i);
            }
            connection.mark("end");
            System.exit(0);
        }
        int status = protocol.c();
        int received = protocol.a(device.getChannels()[0].getSamples(), device.getChannels()[1].getSamples(),
                device.getChannels()[2].getSamples(), device.getChannels()[3].getSamples(), device.b);
        System.out.printf("{\"result\":{\"status\":%d,\"received\":%d,\"sample_rate\":%s,\"active\":%d",
                status, received, device.getSampleRate(), device.b());
        for (int ch = 0; ch < 4; ch++) {
            Channel c = device.getChannels()[ch];
            short[] s = c.getSamples();
            StringBuilder sb = new StringBuilder();
            for (short v : s) {
                sb.append(String.format("%02x", v & 0xFF));
            }
            System.out.printf(",\"ch%d\":{\"samples\":\"%s\",\"v_per_code\":%s}", ch, sb,
                    (double) voltsPerDiv.invoke(null, c.getVoltsPerDivision(), c.getAttenuationFactor()) / 31.0d);
        }
        System.out.println("}}");
        connection.mark("end");
        System.exit(0);
    }
}
