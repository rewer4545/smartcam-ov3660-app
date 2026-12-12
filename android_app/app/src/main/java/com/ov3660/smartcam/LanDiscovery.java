package com.ov3660.smartcam;

import android.content.Context;
import android.net.wifi.WifiManager;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Authenticated UDP LAN discovery matching server/discovery.py (port 37020, HMAC-SHA256).
 */
public final class LanDiscovery {
    public static final int UDP_PORT = 37020;

    private LanDiscovery() {}

    public static String discoverServerUrl(Context context, String token, String cameraId) {
        if (token == null || token.length() < 16) return null;
        String cam = (cameraId == null || cameraId.isEmpty()) ? "cam01" : cameraId;

        WifiManager.MulticastLock lock = null;
        try {
            WifiManager wifi = (WifiManager) context.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wifi != null) {
                lock = wifi.createMulticastLock("ov3660-lan-discovery");
                lock.setReferenceCounted(false);
                lock.acquire();
            }
        } catch (Exception ignored) {
        }

        DatagramSocket socket = null;
        try {
            String nonce = randomHex(16);
            String tag = hmacHex(token, "find|" + nonce + "|" + cam);
            byte[] packetBytes = ("OV3660-FIND/1 " + nonce + " " + cam + " " + tag)
                    .getBytes(StandardCharsets.US_ASCII);

            socket = new DatagramSocket();
            socket.setBroadcast(true);
            socket.setSoTimeout(300);

            List<InetAddress> targets = broadcastTargets();
            long deadline = System.currentTimeMillis() + 2600L;
            byte[] buf = new byte[320];

            for (int round = 0; round < 3 && System.currentTimeMillis() < deadline; round++) {
                for (InetAddress target : targets) {
                    try {
                        socket.send(new DatagramPacket(packetBytes, packetBytes.length, target, UDP_PORT));
                    } catch (Exception ignored) {
                    }
                }
                long roundUntil = Math.min(deadline, System.currentTimeMillis() + 850L);
                while (System.currentTimeMillis() < roundUntil) {
                    try {
                        DatagramPacket reply = new DatagramPacket(buf, buf.length);
                        socket.receive(reply);
                        String text = new String(reply.getData(), 0, reply.getLength(), StandardCharsets.US_ASCII).trim();
                        String url = verifyReply(text, token, nonce, cam);
                        if (url != null) {
                            return url;
                        }
                    } catch (SocketTimeoutException ignored) {
                    }
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (socket != null) {
                try { socket.close(); } catch (Exception ignored) {}
            }
            if (lock != null && lock.isHeld()) {
                try { lock.release(); } catch (Exception ignored) {}
            }
        }
        return null;
    }

    static String verifyReply(String text, String token, String expectedNonce, String expectedCam) {
        // Expected: OV3660-HERE/1 <nonce> <camera> <ip> <port> <hmac64>
        String[] parts = text.split(" ");
        if (parts.length != 6 || !"OV3660-HERE/1".equals(parts[0])) return null;
        if (!expectedNonce.equals(parts[1]) || !expectedCam.equals(parts[2])) return null;
        String ip = parts[3];
        String portStr = parts[4];
        String givenMac = parts[5];
        int port;
        try {
            port = Integer.parseInt(portStr);
            if (port < 1 || port > 65535) return null;
        } catch (NumberFormatException e) {
            return null;
        }
        String expectedMac = hmacHex(token, parts[1] + "|" + parts[2] + "|" + ip + "|" + portStr);
        if (!MessageDigest.isEqual(
                givenMac.getBytes(StandardCharsets.US_ASCII),
                expectedMac.getBytes(StandardCharsets.US_ASCII))) {
            return null;
        }
        return "http://" + ip + ":" + port;
    }

    private static List<InetAddress> broadcastTargets() {
        Set<InetAddress> out = new LinkedHashSet<>();
        try {
            Enumeration<NetworkInterface> ifaces = NetworkInterface.getNetworkInterfaces();
            while (ifaces != null && ifaces.hasMoreElements()) {
                NetworkInterface nif = ifaces.nextElement();
                if (!nif.isUp() || nif.isLoopback()) continue;
                for (InterfaceAddress ia : nif.getInterfaceAddresses()) {
                    if (ia.getAddress() instanceof Inet4Address && ia.getBroadcast() != null) {
                        out.add(ia.getBroadcast());
                    }
                }
            }
        } catch (Exception ignored) {
        }
        try {
            out.add(InetAddress.getByName("255.255.255.255"));
        } catch (Exception ignored) {
        }
        return new ArrayList<>(out);
    }

    private static String randomHex(int numBytes) {
        byte[] b = new byte[numBytes];
        new SecureRandom().nextBytes(b);
        return toHex(b);
    }

    static String hmacHex(String key, String message) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            return toHex(mac.doFinal(message.getBytes(StandardCharsets.US_ASCII)));
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    private static String toHex(byte[] bytes) {
        char[] hex = "0123456789abcdef".toCharArray();
        char[] out = new char[bytes.length * 2];
        for (int i = 0; i < bytes.length; i++) {
            int v = bytes[i] & 0xFF;
            out[i * 2] = hex[v >>> 4];
            out[i * 2 + 1] = hex[v & 0x0F];
        }
        return new String(out);
    }
}
