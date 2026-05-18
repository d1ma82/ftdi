from pyftdi.ftdi import Ftdi

dev = Ftdi()

dev.open_from_url('ftdi://ftdi:232:AO6KH2UE/1')

cts = dev.get_cts()

print(f"State CTS: {cts}")

