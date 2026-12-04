package com.hantek.ht6000api;

import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbEndpoint;
import java.io.PrintStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;

/** Records every transfer as one JSON line and answers IN transfers from a fake device. */
final class RecordingConnection extends UsbDeviceConnection {
    private static final int REQ_EEPROM = 0xA2;
    private static final int REQ_SPEED = 0xB2;
    private static final int REQ_ID = 0xE3;

    private final PrintStream out;
    private final byte[] eeprom = new byte[0x10000];
    private int lastBulkCommand = -1;
    private int dataCounter = 0;
    int fpgaVersion;
    int status;
    long pointer;

    RecordingConnection(Path eepromDir, PrintStream out) throws Exception {
        this.out = out;
        Arrays.fill(eeprom, (byte) 0xFF);
        load(eepromDir.resolve("info_1580.bin"), 0x1580);
        load(eepromDir.resolve("calibration_1600.bin"), 0x1600);
        load(eepromDir.resolve("unknown_1b00.bin"), 0x1B00);
        idBytes = Files.readAllBytes(eepromDir.resolve("id_15f0.bin"));
    }

    private final byte[] idBytes;

    private void load(Path file, int address) throws Exception {
        byte[] data = Files.readAllBytes(file);
        System.arraycopy(data, 0, eeprom, address, data.length);
    }

    void mark(String phase) {
        out.printf("{\"phase\":\"%s\"}%n", phase);
    }

    @Override
    public int controlTransfer(int requestType, int request, int value, int index,
                               byte[] buffer, int length, int timeout) {
        boolean in = (requestType & 0x80) != 0;
        if (in) {
            byte[] reply = controlReply(request, value, length);
            System.arraycopy(reply, 0, buffer, 0, length);
        }
        out.printf("{\"op\":\"ctrl_%s\",\"rt\":%d,\"req\":%d,\"val\":%d,\"idx\":%d,\"len\":%d,\"data\":\"%s\"}%n",
                in ? "in" : "out", requestType, request, value, index, length, hex(buffer, length));
        return length;
    }

    private byte[] controlReply(int request, int value, int length) {
        byte[] reply = new byte[length];
        switch (request) {
            case REQ_EEPROM -> System.arraycopy(eeprom, value, reply, 0, length);
            case REQ_ID -> System.arraycopy(idBytes, 0, reply, 0, Math.min(length, idBytes.length));
            case REQ_SPEED -> reply[0] = 1; // high speed
            default -> { }
        }
        return reply;
    }

    @Override
    public int bulkTransfer(UsbEndpoint endpoint, byte[] buffer, int length, int timeout) {
        boolean in = endpoint.getDirection() != 0;
        if (in) {
            bulkReply(buffer, length);
        } else {
            lastBulkCommand = buffer[0] & 0xFF;
        }
        out.printf("{\"op\":\"bulk_%s\",\"ep\":%d,\"len\":%d,\"after_cmd\":%d,\"data\":\"%s\"}%n",
                in ? "in" : "out", endpoint.getAddress(), length, lastBulkCommand, hex(buffer, length));
        return length;
    }

    private void bulkReply(byte[] buffer, int length) {
        Arrays.fill(buffer, 0, length, (byte) 0);
        switch (lastBulkCommand) {
            case 0x0C -> { buffer[0] = (byte) fpgaVersion; buffer[1] = (byte) (fpgaVersion >> 8); }
            case 0x06 -> { buffer[0] = (byte) status; buffer[1] = (byte) (status >> 8); }
            case 0x0D -> {
                for (int i = 0; i < 5; i++) {
                    buffer[i] = (byte) (pointer >> (8 * i));
                }
            }
            case 0x05 -> {
                // Deterministic ramp inside the ADC's 28..228 window, different per byte position.
                for (int i = 0; i < length; i++) {
                    buffer[i] = (byte) (28 + (dataCounter++ % 201));
                }
            }
            default -> { }
        }
    }

    private static String hex(byte[] buffer, int length) {
        StringBuilder sb = new StringBuilder(length * 2);
        for (int i = 0; i < length; i++) {
            sb.append(String.format("%02x", buffer[i] & 0xFF));
        }
        return sb.toString();
    }
}
