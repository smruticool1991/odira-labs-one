# Skid to Hub — what we need (for Soumya / Project Kart)

Thank you for the sample message. **Your message format is accepted as it is.**
We tested this exact message on our hub and it reads all five machines correctly:

```json
{
  "skid_id": "SKID-B52-01",
  "event_type": "STATUS_CHANGE",
  "source": "ESP32",
  "knob_pct": {"MTR-01": 78, "BRG-02": 92, "GBX-03": 60, "PMP-04": 35, "FLT-05": 12},
  "stages":   {"MTR-01": "S1", "BRG-02": "S0", "GBX-03": "S2", "PMP-04": "S3", "FLT-05": "S4"}
}
```

Please keep the same format for `HEARTBEAT` (every 10 seconds) and send one
`"event_type": "BOOT"` message when the skid starts.

Only three things are left.

## 1. Send to our hub in place of Hookdeck

| Item | Value |
|---|---|
| Send messages to | `http://<LAPTOP-ADDRESS>:8080/api/v1/demo/skid-event` (POST) |
| Key header | `Authorization: Bearer <KEY>` (or `x-device-key: <KEY>`) |
| Content type | `application/json` |

- The address is plain **http://**, not https. Please use the normal `HTTPClient`
  with `WiFiClient`, not `WiFiClientSecure`.
- The hub is on the same Wi-Fi as the skid, so it answers quickly. The pause
  you saw with the HTTPS upload should go away.
- Please keep the Wi-Fi name, password, hub address and key at the top of the
  code, so they can be changed quickly at the stall.

**For testing at your place now:** run the hub on your own computer (see the
last section). It shows you an address and a key. Use those.

**For the stall:** Sanjit will share the booth Wi-Fi name and password, the
demo laptop address and the final key.

## 2. Reset from the hub

We need a master reset that turns all five LEDs green from our side.

Every 2 seconds, please GET this address with the same key header:

`http://<LAPTOP-ADDRESS>:8080/api/v1/demo/skid-state`

The reply looks like this:

```json
{
  "skid_id": "SKID-B52-01",
  "resets": {"MTR-01": 3, "BRG-02": 2, "GBX-03": 2, "PMP-04": 2, "FLT-05": 2},
  "assets": {"MTR-01": "S0", "BRG-02": "S0", "GBX-03": "S0", "PMP-04": "S0", "FLT-05": "S0"}
}
```

- Remember the `resets` number of each machine.
- On the first check after start-up, only remember the numbers. Do nothing.
- When a machine's number becomes **bigger** than the one remembered:
  turn that machine's LED green and send its stage as `S0`.
- Keep it at `S0` until its knob moves by 4% or more. Then follow the knob again.
- A master reset raises all five numbers together.

If this is hard to add before 2 January, tell us. Our hub can press your
existing `/api/set` buttons instead. For that, please send the full text shown
at `http://192.168.1.4/api/status`.

## 3. Labels on your page and LEDs

Orange (S3) should not say "HEALTHY". Please use:

| Stage | Label |
|---|---|
| S0 | NORMAL |
| S1 | SPIKE |
| S2 | WATCH |
| S3 | REVIEW |
| S4 | CRITICAL |

## Replies from the hub

| Reply | Meaning |
|---|---|
| 200 | Message received. |
| 400 | Message has a mistake. The reply text says what is wrong. |
| 401 | Wrong or missing key. |

## Testing at your place

The hub is in the zip we sent. It is one Python file and needs nothing extra installed.

- Windows: double-click `start_hub.bat`
- Mac: open Terminal in the folder and type `python3 hub.py`

The window shows an address and a key for your computer. Put them in the skid
code. Then open `http://localhost:8080` on that computer. The five machines
should change as you turn the knobs, and "Model connected" should turn green.
