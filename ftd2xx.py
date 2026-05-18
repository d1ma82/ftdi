import time
import sys
from pyftdi.ftdi import Ftdi
from enum import Enum

class PINNames(Enum):
    TXD = 0  # PIN_1 | D0
    RXD = 1  # PIN_5 | D1 
    RTS = 2  # PIN_3 | D2 
    CTS = 3  # PIN_11| D3 
    DTR = 4  # PIN_2 | D4
    DSR = 5  # PIN_9 | D5
    DCD = 6  # PIN_10| D6
    RI  = 7  # PIN_6 | D7


class FT232RL:
	def __init__(self, url='ftdi://ftdi:232:AO6KH2UE/1'):
		self.dev = Ftdi()
		self.dev.open_from_url(url)
		print("FT232RL device opened successfully.")
		self.prev_state = 0x00 # all pins low

	def write_pin(self, pin: PINNames, value: bool):
		bit = pin.value
		if value:
			self.prev_state |= (1 << bit) # Set bit
		else:
			self.prev_state &= ~(1 << bit) # Clear bit
		self.dev.write_data(bytes([self.prev_state]))
		print(f"Set {pin.name} to {'HIGH' if value else 'LOW'}.")

	def set_pin_as_output(self, pins):
		mask = 0x00
		for pin in pins:
			mask |= (1<<pin.value)
		self.dev.set_bitmode(mask, Ftdi.BitMode.BITBANG)
		print(f"Bit mode set to async mode, mask = {mask}.")

	def _transfer_bit(self, bit):
                # Set MOSI
                if bit:
                        self.state |= self.MOSI
                else:
                        self.state &= ~self.MOSI
                self.ftdi.write_data(bytes([self.state]))

                # SCK High
                self.state |= self.SCK
                self.ftdi.write_data(bytes([self.state]))

                # Read MISO
                data = self.ftdi.read_data(1)
                miso_bit = 1 if (data[0] & self.MISO) else 0

                # SCK Low
                self.state &= ~self.SCK
                self.ftdi.write_data(bytes([self.state]))

                return miso_bit

	def close(self):
		self.dev.close()

def toggle_rxd():
	dev = FT232RL()
	dev.set_pin_as_output([PINNames.RXD])
	for i in range(5):
		dev.write_pin(PINNames.RXD, True)
		print("RXD is high")
		time.sleep(5)
		dev.write_pin(PINNames.RXD, False)
		time.sleep(5)
		print("RXD is low")
	dev.close()

if __name__ == '__main__':
	toggle_rxd()
