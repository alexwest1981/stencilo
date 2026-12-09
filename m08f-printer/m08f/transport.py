"""Serial transport. Only layer that touches the port."""
import serial
from contextlib import contextmanager

class PrinterNotFound(Exception):
    pass

class PrinterStalled(Exception):
    """Porten finns men skrivaren tar inte emot data (fel läge, slut papper, kabel)."""
    pass

class Port:
    def __init__(self, ser):
        self._ser = ser
    def send(self, data: bytes) -> None:
        try:
            self._ser.write(data)
        except serial.SerialTimeoutException as e:
            raise PrinterStalled(
                "skrivaren tar inte emot data – kontrollera läget (fast rött ljus), "
                "papper och kabel, och starta om skrivaren"
            ) from e
        try:
            self._ser.flush()                       # pyserial: tömmer *in*-bufferten
        except OSError:
            pass
    def close(self) -> None:
        self._ser.close()

@contextmanager
def open_port(device: str, baud: int, write_timeout: float = 30):
    try:
        ser = serial.Serial(device, baud, timeout=2, write_timeout=write_timeout)
    except (FileNotFoundError, OSError) as e:
        raise PrinterNotFound(
            f"Printer not detected at {device}. "
            "Switch printer to solid red mode and check the cable."
        ) from e
    port = Port(ser)
    try:
        ser.reset_output_buffer()          # kasta ev. kvarglömd data från en misslyckad utskrift
    except OSError:
        pass
    try:
        yield port
    finally:
        port.close()
