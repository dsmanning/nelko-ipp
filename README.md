# Nelko PM230 and PM270 IPP printers

A Linux host exposes battery-powered Nelko PM230 and PM270 printers over IPP.
Submit PDF, PNG, JPEG, or PWG Raster on a trusted LAN. The bridge converts each
document page to a label for the 384-dot print head.

## Architecture

```text
IPP client → PWG ippserver → pm230-print → document.render → output.deliver
                                                                   ├─ capture directory
                                                                   └─ Bluetooth Classic RFCOMM
```

| Component | Input and result | How to check it |
| --- | --- | --- |
| `entrypoint.sh` | IPP server serves `/ipp/print/pm230`, spools a job, and runs the command with its file path and `CONTENT_TYPE`. | Query capabilities with `ipptool`. |
| `nelko_ipp/cli.py` | Validates the command inputs, renders all pages, then delivers them. Reports errors on stderr and exits nonzero so the server can abort the job. | Run `pm230-print --format image/png /path/to/label.png` in capture mode. |
| `nelko_ipp/document.py` | One file and MIME type in, ordered model-specific packets out. Poppler rasterizes PDF, libcups decodes PWG Raster, and Pillow normalizes images. The pinned driver owns dithering, bit packing and TSPL framing. | Check packet count, order and bytes in capture mode. |
| `nelko_ipp/output.py` | Delivers an ordered list of packets to either a directory or the configured MAC and RFCOMM channel. The pinned driver provides the socket, and this module controls the hold after writing. | Capture without hardware, then verify on a paired printer. |

Pairing belongs to the Linux host. The container shares the host network
namespace for Bluetooth and binds its IPP listener to the configured IPv4
address. Use a direct IPP URI.

The server handles jobs one at a time. Bluetooth opens a fresh connection per
label with a 20-second connect timeout. For the PM270 only, a "Host is down"
error while opening the socket allows one more connection attempt before
any bytes are sent. A failed transfer stops the job without replay. The
driver holds the RFCOMM connection open for 30 quiet seconds after each label
to give the PM230 time to consume the raster. If printer replies prevent a
quiet period within 90 seconds, the job fails and requires manual recovery.
A process lock prevents two
calls in the same container from interleaving labels. Run one container per
printer. IPP completion means the driver finished sending the bytes. Confirm
physical output at the printer.

### Sleeping printer

IPP remains available when the battery-powered PM230 shuts down. If the first
label fails to connect, turn on the printer manually and resubmit the job. If a
transfer failed after connecting, or a later label failed to connect, check
which labels printed before resubmitting. The bridge leaves failed jobs for
manual recovery and never retries a transfer.

### Initial print contract

- A PDF page scales to 384 dots wide with its aspect ratio preserved. A larger
  PNG or JPEG scales down to fit. Narrow images keep their pixel width and are
  left-aligned. Transparent pixels render white.
- The default stock is 54 × 60 mm. Actual feed length follows the rendered
  image plus the driver's 1 mm top and bottom margins.
- PWG Raster pages scale in full to the print width. Word can use Letter paper
  with the Microsoft PWG Raster Class driver.
- The backend accepts one copy, up to 20 MiB per document, 20 PDF pages, and
  up to 300 mm of paper per label. For v1, submit documents at the intended
  orientation and with the intended pages already selected.
- Direct IPP submission is supported for the advertised formats. Automatic
  discovery is disabled. Windows PWG Raster Class has been tested.

The driver is pinned to its reviewed commit in the Dockerfile. Its PM230 packet
format was verified against a vendor capture. Linux RFCOMM and physical output
were verified on the current host with the Intel Bluetooth adapter.
[Upstream driver](https://github.com/an21p/nelko-pm230-driver/tree/935c7908ccbf24412402c8841c1881cd243ccc7f)

## PM270 IPP printer

The PM270 endpoint is an opt-in Compose profile, so the default stack remains
PM230-only. Configure `PM270_NELKO_PORT` with the PM270 Bluetooth address on
the host, then start only the PM270 service:

```sh
docker compose --profile pm270 up -d --build nelko-ipp-pm270
```

Install it from a client at
`http://IPV4_ADDRESS:8631/ipp/print/pm270`. Select the loaded cartridge in both the
application and printer settings. The same queue supports two sizes.

| Label | IPP media | Artwork area |
| --- | --- | --- |
| 54 × 15 mm (default) | `custom_label_54x15mm` | 46 × 13 mm |
| 54 × 30 mm | `custom_label_54x30mm` | 44 × 26.5 mm |

Both tested cartridges report a 6 mm gap. The printer checks the RFID
dimensions before sending each label. A mismatch or unreadable cartridge
aborts the job. Select the correct size and resubmit after checking the roll.
Clients that omit media get the 15 mm default. The queue advertises zero
application margins. Each page is centered and reduced proportionally to
fit the artwork area. At least 2 mm on the right of each bitmap row stays
white to prevent wrap. The 30 mm profile reserves another 2 mm on the
right and 1.5 mm at the bottom to compensate for measured print placement. The printer UUID
depends on the IPv4 IPP URI, so keep the address and port fixed.

For a PM270 on external power, set `PM270_KEEPALIVE=1` in `.env` and
recreate only the PM270 service to try keeping it awake. The container
queries the cartridge once a minute while idle. It skips a busy printer
and limits each probe to 10 seconds. A print arriving during a probe can
wait up to 11 seconds for the connection. Set the option to `0` to disable
polling and save battery. The checks cannot turn on a powered-off printer,
and whether they prevent firmware shutdown is still under test.

The printer's power-on feed is the only verified alignment behavior. No
per-job alignment command or completion signal has been established. If the
stock shifts while the printer is on, cycle power and confirm alignment before
submitting a job. Keep this service opt-in while a
pre-print alignment procedure remains unverified. The PM270 has a separate Bluetooth address and
port configuration; host pairing remains outside the containers.

To stop only the PM270 endpoint, run
`docker compose --profile pm270 stop nelko-ipp-pm270`.

## PM270 bench status

The PM270 renderer has printed a centered box on 54 × 15 mm labels with
a 6 mm gap. On the tested unit, cycling power visibly aligned the stock.
If the paper shifts while the printer is on, cycle power and watch for
the alignment feed before an operator supervised print. In one trial
while powered on, the first two lid closures drew the stock back and
the third brought it into alignment by visual inspection. A print sent
after deliberate misalignment crossed the label edge. The RFID reply
identifies stock dimensions, and no tested command has established
alignment before an individual job. This uncertainty limits unattended PM270 deployment.

## Raspberry Pi 400 local CUPS driver

The Pi 400 uses a separate native CUPS driver package with a PPD, filter, and
Bluetooth backend. It prints directly through the Pi's BlueZ adapter and does
not run this IPP bridge or Docker. See the [installation guide](docs/pi400-pm230-setup.md). Physical printing
and wake recovery have been checked on a PM230.

## Deploy

Use a Linux Docker host with BlueZ and a Bluetooth adapter. On the host, run `bluetoothctl`, power on and scan. Once the PM230
appears, pair and trust its Classic Bluetooth address. Replace `<PRINTER_MAC>`
with that address in the following `bluetoothctl` session.

```text
power on
agent on
default-agent
scan on
pair <PRINTER_MAC>
trust <PRINTER_MAC>
scan off
devices Paired
```

Copy `.env.example` to `.env`. Set `NELKO_PORT` to that address and
`IPP_ADDRESS` to the IPv4 address assigned to the Docker host's LAN interface.
`NELKO_RFCOMM_CHANNEL` defaults to 1. Start the service with
`docker compose up -d --build`. For Portainer, use a standalone Git-based stack
with `compose.yaml` and set those same environment variables.

On Windows, add a printer by URL using `http://IPV4_ADDRESS:631/ipp/print/pm230` and select the Microsoft PWG Raster Class driver. A test page has been printed with this driver. Keep this unauthenticated
endpoint on a trusted network.

For the PM270, install `http://IPV4_ADDRESS:8631/ipp/print/pm270` and select
an IPP class driver that supports the advertised 54 × 15 mm media. This
endpoint listens on IPv4 port 8631 when the `pm270` Compose profile is enabled.

```sh
ipptool -tv ipp://IPV4_ADDRESS:631/ipp/print/pm230 get-printer-attributes.test
ipptool -tv -f label.pdf ipp://IPV4_ADDRESS:631/ipp/print/pm230 print-job.test
docker compose logs --tail=100 nelko-ipp
```

If IPP won't start, check the configured IPv4 address and port 631. If the
job reports a Bluetooth connect error, power on the PM230, close the phone app
so it releases the connection, and check the configured address and channel.

## Verification

Check the advertised capabilities with `ipptool` as shown above. IPP job
completion confirms that the driver sent the data; verify the physical output
at the printer. PM270 alignment before individual jobs remains unverified.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidance. The project
is available under the [MIT License](LICENSE). The bundled upstream driver has
its own [MIT license and copyright notice](vendor/nelko-pm230-driver/LICENSE).
