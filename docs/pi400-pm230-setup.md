# Install the local PM230 CUPS driver on Raspberry Pi 400

The Pi uses a native CUPS driver package. No Docker container or separate IPP
bridge is part of this installation. The queue appears to applications on the
Pi and sends jobs directly to the PM230 over the Pi's paired Bluetooth
adapter.

## Install the driver package

The Pi runs Debian 13 arm64 and already has CUPS, `ipptool`, BlueZ, and
`dpkg-deb` installed. Copy the driver source to the Pi and build the package
there:

```sh
tar -czf /tmp/nelko-pm230-cups-source.tar.gz \
  scripts/build-package.sh packaging/deb/control cups nelko_ipp \
  vendor/nelko-pm230-driver/src/nelko vendor/nelko-pm230-driver/LICENSE
scp /tmp/nelko-pm230-cups-source.tar.gz USER@PI_HOST:/tmp/
ssh USER@PI_HOST
mkdir -p "$HOME/nelko-pm230-cups-src"
tar -xzf /tmp/nelko-pm230-cups-source.tar.gz -C "$HOME/nelko-pm230-cups-src"
cd "$HOME/nelko-pm230-cups-src"
./scripts/build-package.sh
```

On the Pi, install the package and grant your user CUPS queue
administration access (replace `USER` with the account name):

```sh
sudo apt install "$HOME/nelko-pm230-cups-src/dist/nelko-pm230-cups-driver_0.1.0_all.deb"
sudo usermod -aG lpadmin USER
```

Disconnect and reconnect the SSH session so the `lpadmin` group membership
takes effect. No Docker packages, daemon, or Compose project are used.

APT installs the driver's declared Debian dependencies. The package includes
the pinned Nelko packet encoder and Python renderer; Poppler rasterizes PDF
pages. This local CUPS driver accepts PDF, PNG, and JPEG documents.

## Pair the PM230

Pair and trust the printer on the Pi host with BlueZ. Turn on the printer and
keep it near the Pi. Check and unblock Bluetooth, then power on the adapter:

```sh
/usr/sbin/rfkill list
sudo /usr/sbin/rfkill unblock bluetooth
bluetoothctl power on
```

Discover the address shown next to `PM230`, then pair and trust it. Replace the
placeholder below with the discovered address:

```sh
bluetoothctl --timeout 25 scan on
PRINTER_MAC="<PRINTER_MAC>"
bluetoothctl --agent NoInputNoOutput pair "$PRINTER_MAC"
bluetoothctl trust "$PRINTER_MAC"
bluetoothctl info "$PRINTER_MAC"
```

Confirm `Paired: yes` and `Trusted: yes`. Pair on the Pi host, not from a
phone. Each printer has its own Bluetooth address.

## Add the printer in CUPS

Use the confirmed PM230 address with hyphens instead of colons in the
local backend URI, replacing `<PRINTER-MAC>`:

```sh
/usr/bin/cupstestppd -v /usr/share/ppd/nelko/nelko-pm230.ppd
/usr/sbin/lpadmin -p PM230_Local -E \
  -v "nelko-pm230://<PRINTER-MAC>" \
  -P /usr/share/ppd/nelko/nelko-pm230.ppd
/usr/sbin/lpadmin -p PM230_Local \
  -o printer-is-shared=false -o printer-error-policy=abort-job
/usr/sbin/cupsenable PM230_Local
/usr/sbin/cupsaccept PM230_Local
lpstat -v PM230_Local
lpstat -p PM230_Local -l
```

The PPD provides 54 × 60 mm continuous stock. Submit a PDF from the Pi with
`lp -d PM230_Local file.pdf`. Check the CUPS job state and the physical label.
The PM230 can power itself off. A job submitted while it is off aborts and
does not remain queued for replay. Turn the printer on manually, then submit a
fresh job. This off/wake behavior was verified with a PM230.

## Remove the driver and queue

Remove the queue, then remove the installed package:

```sh
/usr/sbin/lpadmin -x PM230_Local
apt remove nelko-pm230-cups-driver
```

If the PM230 should no longer trust the Pi, remove its address in root's
`bluetoothctl` session with `remove <PRINTER_MAC>`.
