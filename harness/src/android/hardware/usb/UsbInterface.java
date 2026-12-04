package android.hardware.usb;

public class UsbInterface {
    private final UsbEndpoint[] endpoints;

    public UsbInterface(UsbEndpoint... endpoints) { this.endpoints = endpoints; }

    public int getEndpointCount() { return endpoints.length; }
    public UsbEndpoint getEndpoint(int i) { return endpoints[i]; }
}
