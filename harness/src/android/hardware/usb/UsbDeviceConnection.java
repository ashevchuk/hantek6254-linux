package android.hardware.usb;

public abstract class UsbDeviceConnection {
    public abstract int controlTransfer(int requestType, int request, int value, int index,
                                        byte[] buffer, int length, int timeout);
    public abstract int bulkTransfer(UsbEndpoint endpoint, byte[] buffer, int length, int timeout);
}
