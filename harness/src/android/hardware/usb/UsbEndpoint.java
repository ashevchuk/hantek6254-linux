package android.hardware.usb;

public class UsbEndpoint {
    private final int address, type;

    public UsbEndpoint(int address, int type) {
        this.address = address;
        this.type = type;
    }

    public int getAddress() { return address; }
    public int getType() { return type; }
    public int getDirection() { return address & 0x80; }
}
