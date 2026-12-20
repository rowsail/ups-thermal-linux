# ups-thermal-linux

Print thermal labels from UPS.com on Linux, using an Eltron/Zebra EPL2 label printer.

Clicking **print to thermal label** on UPS.com opens a page on `127.0.0.1:4349`,
which is normally answered by the "UPS Thermal Printing" app. I found no Linux
version of that app, so the browser reports "127.0.0.1 refused to connect". This
small Python program answers instead and passes the label to a CUPS queue.

Unofficial. Not affiliated with or endorsed by UPS. It may stop working if UPS
changes its website.

## Status

Tested with one printer: a UPS-branded Eltron/Zebra LP2844 ("UPS Thermal 2844")
on Arch Linux with CUPS 2.4, printing a real UPS.com label.

Only EPL2 labels are supported.

**Have a ZPL printer?** Use [Dazzle](https://github.com/StirlingMarketingGroup/dazzle)
instead. It answers UPS.com in the same way, has Linux downloads, and came first.
As of version 1.2.2 it always asks UPS for ZPL labels, so it does not suit
EPL2-only printers such as the LP2844, which is why this project exists.

## Requirements

Python 3 (standard library only), CUPS with its `lp` command, and systemd if you
want it to start automatically.

## 1. Add the printer to CUPS

Find the printer's address:

    sudo lpinfo -v

Add it, replacing the `usb://` address with yours:

    sudo lpadmin -p Eltron-2844 -v 'usb://UPS/Thermal%202844?serial=XXXXXXXX' \
      -m drv:///sample.drv/zebraep2.ppd \
      -o PageSize=w288h432 -o Resolution=203dpi -o MediaType=Direct \
      -o media-default=w288h432 -E

`media-default` matters for ordinary printing, such as PDFs. Without it, some jobs
were laid out as A4 and came out about 1.8 times too large. UPS.com labels are
sent to the printer unchanged, so they are not affected.

## 2. Install the bridge

    git clone https://github.com/rowsail/ups-thermal-linux
    cd ups-thermal-linux
    install -Dm755 ups_bridge.py ~/.local/bin/ups_bridge.py
    install -Dm644 ups-bridge.service ~/.config/systemd/user/ups-bridge.service
    systemctl --user daemon-reload
    systemctl --user enable --now ups-bridge

If your queue is not called `Eltron-2844`, change `UPS_BRIDGE_QUEUE` in
`ups-bridge.service` first.

## 3. Print

On UPS.com, choose **print to thermal label**. Allow pop-ups for `ups.com`. The
label prints straight away, with no print dialog.

## Troubleshooting

| Problem | Try |
| --- | --- |
| "127.0.0.1 refused to connect" | `systemctl --user restart ups-bridge` |
| The pop-up shows an error or no label arrives | `journalctl --user -u ups-bridge -n 30` |
| Check that it is running | `curl http://127.0.0.1:4349/ping` should print `OK` |

## Security

The bridge listens only on `127.0.0.1`. It checks the `Host` header, accepts print
requests only from its own pop-up, and the pop-up accepts labels only from an
`https` page on `ups.com`. Other programs running on the same computer can still
send it labels.

## Credits

The protocol details come from the notes in
[Mercatek/ups-thermal-bridge-mac](https://github.com/Mercatek/ups-thermal-bridge-mac)
and [StirlingMarketingGroup/dazzle#113](https://github.com/StirlingMarketingGroup/dazzle/issues/113).

## License

MIT
