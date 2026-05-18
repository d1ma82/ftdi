from pyftdi.gpio import GpioSyncController
import time

PIN_MOSI  = 0  # D0 = TX
PIN_MISO  = 1  # D1 = RX
PIN_SCK   = 3  # D3 = CTS
PIN_RESET = 4  # D4 = DTR

MOSI  = (1 << PIN_MOSI)
MISO  = (1 << PIN_MISO)
SCK   = (1 << PIN_SCK)
RESET = (1 << PIN_RESET)

OUTPUT_PINS = MOSI | SCK | RESET

FTDI_URL = 'ftdi://ftdi:232:AO6KH2UE/1'

SPI_FREQ = 100_000  # желаемая SPI частота (бит/с)

# (имя, размер EEPROM, размер Flash, размер бутлоадера)
AVR_SIGNATURES = {
    (0x1E, 0x98, 0x01): ("ATmega2560",  4096, 262144, 8192,  256),
    (0x1E, 0x98, 0x02): ("ATmega2561",  4096, 262144, 8192,  256),
    (0x1E, 0x97, 0x03): ("ATmega1280",  4096, 131072, 4096,  256),
    (0x1E, 0x97, 0x04): ("ATmega1281",  4096, 131072, 4096,  256),
    (0x1E, 0x96, 0x08): ("ATmega640",   4096,  65536, 4096,  256),
    (0x1E, 0x95, 0x0F): ("ATmega328P",  1024,  32768, 2048,  256),
    (0x1E, 0x95, 0x14): ("ATmega328",   1024,  32768, 2048,  128),
    (0x1E, 0x95, 0x16): ("ATmega328PB", 1024,  32768, 2048,  128),
    (0x1E, 0x94, 0x06): ("ATmega168",    512,  16384, 2048,  128),
    (0x1E, 0x94, 0x0B): ("ATmega168P",   512,  16384, 2048,  128),
    (0x1E, 0x93, 0x0A): ("ATmega88",     512,   8192,  256,  64),
    (0x1E, 0x93, 0x0F): ("ATmega88P",    512,   8192,  256,  64),
    (0x1E, 0x92, 0x05): ("ATmega48",     256,   4096,    0,  64),  # нет бутлоадера
    (0x1E, 0x92, 0x0A): ("ATmega48P",    256,   4096,    0,  64),
    (0x1E, 0x97, 0x05): ("ATmega1284P",  4096, 131072, 4096, 256),
    (0x1E, 0x96, 0x0A): ("ATmega644P",   2048,  65536, 4096, 256),
    (0x1E, 0x95, 0x08): ("ATmega324P",   1024,  32768, 2048, 256),
    (0x1E, 0x94, 0x03): ("ATmega16",      512,  16384, 2048, 128),
    (0x1E, 0x93, 0x07): ("ATmega8",       512,   8192, 1024, 64),
}

gpio = GpioSyncController()


def setup():
    baudrate = SPI_FREQ // 8
    gpio.configure(FTDI_URL, direction=OUTPUT_PINS, frequency=baudrate)
    actual_spi = gpio.frequency * 8
    print(f"[*] GPIO настроен (sync mode)")
    print(f"[*] SPI частота: {actual_spi:.0f} Гц")


def spi_transfer(byte_out: int, state: int) -> tuple[int, int]:
    buf = []
    for bit in range(7, -1, -1):
        s = (state | MOSI) if (byte_out & (1 << bit)) else (state & ~MOSI)
        s &= ~SCK
        buf.append(s)
        buf.append(s | SCK)

    result = gpio.exchange(bytes(buf))

    byte_in = 0
    for bit in range(7, -1, -1):
        miso_sample = result[2 * (7 - bit) + 1]
        byte_in |= (((miso_sample >> PIN_MISO) & 1) << bit)

    return byte_in, buf[-1] & ~SCK


def avr_command(cmd: list[int]) -> list[int]:
    response = []
    state = 0
    for byte in cmd:
        rx, state = spi_transfer(byte, state)
        response.append(rx)
    return response


def enter_programming_mode() -> bool:
    print("[*] Входим в режим программирования...")
    gpio.exchange(bytes([RESET]))
    time.sleep(0.1)
    gpio.exchange(bytes([0x00]))
    time.sleep(0.05)

    resp = avr_command([0xAC, 0x53, 0x00, 0x00])
    print(f"    Ответ: {[hex(b) for b in resp]}")

    if resp[2] == 0x53:
        print("[+] Режим программирования активирован!")
        return True
    else:
        print(f"[!] Нет синхронизации. Получен: {hex(resp[2])}, ожидался: 0x53")
        return False


def read_signature() -> tuple[int, int, int]:
    b0 = avr_command([0x30, 0x00, 0x00, 0x00])[3]
    b1 = avr_command([0x30, 0x00, 0x01, 0x00])[3]
    b2 = avr_command([0x30, 0x00, 0x02, 0x00])[3]
    return b0, b1, b2


def read_fuses() -> dict:
    return {
        'low':      avr_command([0x50, 0x00, 0x00, 0x00])[3],
        'high':     avr_command([0x58, 0x08, 0x00, 0x00])[3],
        'extended': avr_command([0x50, 0x08, 0x00, 0x00])[3],
        'lock':     avr_command([0x58, 0x00, 0x00, 0x00])[3],
    }


def read_flash_word(address: int) -> tuple[int, int]:
    """
    Читаем одно слово (2 байта) Flash по word-адресу.
    Low byte:  0x20 <addr_high> <addr_low> 0x00
    High byte: 0x28 <addr_high> <addr_low> 0x00
    address — это word address (байтовый адрес / 2).
    """
    addr_high = (address >> 8) & 0xFF
    addr_low  =  address       & 0xFF
    low  = avr_command([0x20, addr_high, addr_low, 0x00])[3]
    high = avr_command([0x28, addr_high, addr_low, 0x00])[3]
    return low, high


def read_flash(flash_size: int, label: str = "Flash") -> bytes:
    """
    Читаем flash_size байт Flash памяти.
    flash_size должен быть чётным (слова по 2 байта).
    """
    print(f"\n[*] Чтение {label} ({flash_size} байт)...")
    data = bytearray()
    word_count = flash_size // 2

    for word_addr in range(word_count):
        low, high = read_flash_word(word_addr)
        data.append(low)
        data.append(high)

        if word_addr % 64 == 0 or word_addr == word_count - 1:
            done = (word_addr + 1) * 2
            pct  = done / flash_size * 100
            bar  = '#' * (int(pct) // 2)
            print(f"\r    [{bar:<50}] {pct:5.1f}%  {done}/{flash_size}", end='', flush=True)

    print()
    return bytes(data)


def read_bootloader(flash_size: int, boot_size: int) -> bytes:
    """
    Бутлоадер располагается в конце Flash.
    boot_start — байтовый адрес начала бутлоадера.
    """
    boot_start      = flash_size - boot_size   # байтовый адрес
    boot_word_start = boot_start // 2          # word-адрес

    print(f"\n[*] Чтение бутлоадера ({boot_size} байт, "
          f"адрес 0x{boot_start:04X}–0x{flash_size - 1:04X})...")
    data = bytearray()
    word_count = boot_size // 2

    for i, word_addr in enumerate(range(boot_word_start,
                                        boot_word_start + word_count)):
        low, high = read_flash_word(word_addr)
        data.append(low)
        data.append(high)

        if i % 64 == 0 or i == word_count - 1:
            done = (i + 1) * 2
            pct  = done / boot_size * 100
            bar  = '#' * (int(pct) // 2)
            print(f"\r    [{bar:<50}] {pct:5.1f}%  {done}/{boot_size}", end='', flush=True)

    print()
    return bytes(data)


def read_eeprom_byte(address: int) -> int:
    addr_high = (address >> 8) & 0xFF
    addr_low  =  address       & 0xFF
    return avr_command([0xA0, addr_high, addr_low, 0x00])[3]


def read_eeprom(size: int) -> bytes:
    print(f"\n[*] Чтение EEPROM ({size} байт)...")
    data = bytearray()
    for addr in range(size):
        data.append(read_eeprom_byte(addr))
        if addr % 64 == 0 or addr == size - 1:
            pct = (addr + 1) / size * 100
            bar = '#' * (int(pct) // 2)
            print(f"\r    [{bar:<50}] {pct:5.1f}%  {addr+1}/{size}", end='', flush=True)
    print()
    return bytes(data)


def _wait_ready(timeout: float = 0.1):
    """Poll RDY/BSY: бит 0 ответа = 1 занят, 0 = готов."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = avr_command([0xF0, 0x00, 0x00, 0x00])
        if not (resp[3] & 0x01):
            return
        time.sleep(0.0001)
    raise TimeoutError("Таймаут ожидания готовности после записи")


def write_eeprom_byte(address: int, value: int):
   addr_high = (address >> 8) & 0xFF
   addr_low  = address & 0xFF
   avr_command([0xC0, addr_high, addr_low, value])
   # Wait write cycle (self-timed write cycle)
   _wait_ready()


def write_eeprom(address: int, data: bytes | bytearray):
    print(f"\n[*] Запись в EEPROM: {len(data)} байт → адрес 0x{address:04X}...")
    for i, byte in enumerate(data):
        cur_addr = address + i
        if read_eeprom_byte(cur_addr) != byte:
            write_eeprom_byte(cur_addr, byte)
        if i % 16 == 0 or i == len(data) - 1:
            pct = (i + 1) / len(data) * 100
            bar = '#' * (int(pct) // 2)
            print(f"\r    [{bar:<50}] {pct:5.1f}%  {i+1}/{len(data)}", end='', flush=True)
    print()
    print("[+] Запись завершена")


def verify_eeprom(address: int, data: bytes | bytearray) -> bool:
    print(f"[*] Верификация EEPROM ({len(data)} байт)...")
    errors = 0
    for i, expected in enumerate(data):
        actual = read_eeprom_byte(address + i)
        if actual != expected:
            print(f"\n    [!] Ошибка 0x{address+i:04X}: "
                  f"ожидался 0x{expected:02X}, прочитано 0x{actual:02X}")
            errors += 1
        if i % 16 == 0 or i == len(data) - 1:
            pct = (i + 1) / len(data) * 100
            bar = '#' * (int(pct) // 2)
            print(f"\r    [{bar:<50}] {pct:5.1f}%  {i+1}/{len(data)}", end='', flush=True)
    print()
    if errors == 0:
        print("[+] Верификация успешна")
        return True
    print(f"[!] Ошибок: {errors}")
    return False


def is_empty(data: bytes) -> bool:
    """Flash после стирания заполнена 0xFF."""
    return all(b == 0xFF for b in data)


def dump_hex(data: bytes, label: str, columns: int = 16):
    """Вывод hex+ascii дампа, пропускаем страницы из 0xFF."""
    print(f"\n=== {label} Dump ({len(data)} байт) ===")
    page = columns * 16  # 256 байт — одна страница
    skip = False

    for i in range(0, len(data), columns):
        chunk = data[i:i + columns]

        # Определяем страницу и проверяем на пустоту
        page_start = (i // page) * page
        page_data  = data[page_start:page_start + page]
        if is_empty(page_data):
            if not skip:
                print(f"  {i:06X}:  [пусто — 0xFF × {page}]")
                skip = True
            continue
        skip = False

        hex_part   = ' '.join(f'{b:02X}' for b in chunk)
        ascii_part = ''.join(chr(b) if 0x20 <= b < 0x7F else '.' for b in chunk)
        print(f"  {i:06X}:  {hex_part:<{columns*3}}  {ascii_part}")


def save_bin(data: bytes, filename: str):
    with open(filename, 'wb') as f:
        f.write(data)
    print(f"[+] Сохранено: '{filename}' ({len(data)} байт)")


def save_hex_file(data: bytes, filename: str, base_addr: int = 0):
    """Сохраняем в формате Intel HEX."""
    def ihex_line(addr: int, rec_type: int, data_bytes: bytes) -> str:
        payload = bytes([(addr >> 8) & 0xFF, addr & 0xFF, rec_type]) + data_bytes
        checksum = (-sum(bytes([len(data_bytes)]) + payload)) & 0xFF
        return f":{len(data_bytes):02X}{addr:04X}{rec_type:02X}" \
               f"{''.join(f'{b:02X}' for b in data_bytes)}{checksum:02X}"

    lines = []
    # Extended Linear Address Record если адрес > 64K
    if base_addr >= 0x10000:
        upper = base_addr >> 16
        payload = bytes([upper >> 8, upper & 0xFF])
        cs = (-sum([0x02, 0x00, 0x00, 0x04] + list(payload))) & 0xFF
        lines.append(f":02000004{upper:04X}{cs:02X}")

    for i in range(0, len(data), 16):
        chunk    = data[i:i + 16]
        rel_addr = (base_addr + i) & 0xFFFF
        lines.append(ihex_line(rel_addr, 0, chunk))

    lines.append(":00000001FF")  # EOF

    with open(filename, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    print(f"[+] Сохранено: '{filename}' (Intel HEX, {len(data)} байт)")


def decode_fuses(fuses: dict, chip_name: str):
    low  = fuses['low']
    high = fuses['high']
    ext  = fuses['extended']
    lock_byte = fuses['lock']
    lb1   = (lock_byte >> 0) & 1
    lb2   = (lock_byte >> 1) & 1
    blb01 = (lock_byte >> 2) & 1
    blb02 = (lock_byte >> 3) & 1
    blb11 = (lock_byte >> 4) & 1
    blb12 = (lock_byte >> 5) & 1

    print(f"\n=== Расшифровка Fuse ({chip_name}) ===")
    cksel = low & 0x0F
    cksel_map = {
        0b0000: "Внешний тактовый сигнал",
        0b0010: "Внутренний RC 8 МГц",
        0b0011: "Внутренний RC 128 кГц",
        0b1111: "Внешний кварц/резонатор (16 МГц)",
    }
    print(f"  Тактирование (CKSEL):  {cksel_map.get(cksel, f'0b{cksel:04b}')}")
    print(f"  CKDIV8 (деление на 8): {'ВКЛ' if not (low  & 0x80) else 'ВЫКЛ'}")
    print(f"  CKOUT (CLK на пин):    {'ВКЛ' if not (low  & 0x40) else 'ВЫКЛ'}")
    print(f"  BOOTRST:               {'Загрузка с бутлоадера' if not (high & 0x01) else 'Загрузка с 0x0000'}")
    print(f"  SPIEN (SPI prog):      {'ВКЛ' if not (high & 0x20) else 'ВЫКЛ'}")
    print(f"  DWEN (DebugWire):      {'ВКЛ' if not (high & 0x40) else 'ВЫКЛ'}")
    print(f"  RSTDISBL:              {'RESET = GPIO!' if not (high & 0x80) else 'RESET активен'}")
    print(f"  BODLEVEL:              {(high >> 1) & 0x07:03b}b")
    print(f"  Extended fuse:         0x{ext:02X}")
# 1. Расшифровка общих битов защиты (Lock Mode)
    print("[Режим защиты памяти (LB1, LB2)]:")
    if lb2 == 1 and lb1 == 1:
        print("  -> Режим 1: Защиты нет. Память открыта для чтения и записи.")
    elif lb2 == 1 and lb0 == 0:  # Для совместимости, обычно lb1
        pass
    elif lb2 == 1 and lb1 == 0:
        print("  -> Режим 2: Запрещено дальнейшее программирование Flash и EEPROM.")
    elif lb2 == 0 and lb1 == 0:
        print("  -> Режим 3: ПОЛНАЯ ЗАЩИТА. Запрещено программирование и чтение (Flash/EEPROM).")
    else:
        print("  -> Недокументированная комбинация битов LB.")

    print()

    # 2. Расшифровка битов для секции приложения (Application Section)
    print("[Защита секции приложения (BLB01, BLB02)]:")
    if blb02 == 1 and blb01 == 1:
        print("  -> Режим 1: Нет ограничений для доступа из секции Bootloader.")
    elif blb02 == 1 and blb01 == 0:
        print("  -> Режим 2: Загрузчику запрещено писать в секцию приложения.")
    elif blb02 == 0 and blb01 == 0:
        print("  -> Режим 3: Загрузчику запрещено писать и читать из секции приложения.")
    elif blb02 == 0 and blb01 == 1:
        print("  -> Режим 4: Загрузчику запрещено читать из секции приложения.")

    print()

    # 3. Расшифровка битов для секции загрузчика (Boot Loader Section)
    print("[Защита секции загрузчика (BLB11, BLB12)]:")
    if blb12 == 1 and blb11 == 1:
        print("  -> Режим 1: Нет ограничений для доступа из секции приложения.")
    elif blb12 == 1 and blb11 == 0:
        print("  -> Режим 2: Секции приложения запрещено писать в секцию загрузчика.")
    elif blb12 == 0 and blb11 == 0:
        print("  -> Режим 3: Секции приложения запрещено писать и читать из секции загрузчика.")
    elif blb12 == 0 and blb11 == 1:
        print("  -> Режим 4: Секции приложения запрещено читать из секции загрузчика.")

def exit_programming_mode():
    gpio.exchange(bytes([RESET]))
    time.sleep(0.01)
    print("\n[*] Режим программирования завершён")


def erase_chip():
    """
    Полное стирание Flash и EEPROM.
    Команда: 0xAC 0x80 0x00 0x00
    После стирания ждём завершения через Poll RDY/BSY.
    """
    print("[*] Стирание чипа...")
    avr_command([0xAC, 0x80, 0x00, 0x00])
    time.sleep(0.01)  # минимум 9 мс по datasheet
    _wait_ready()
    print("[+] Стирание завершено")


def load_page_low(word_addr: int, data: int):
    """Загрузка младшего байта в буфер страницы Flash."""
    avr_command([0x40, 0x00, word_addr & 0xFF, data])


def load_page_high(word_addr: int, data: int):
    """Загрузка старшего байта в буфер страницы Flash."""
    avr_command([0x48, 0x00, word_addr & 0xFF, data])


def write_flash_page(page_word_addr: int):
    """
    Записываем буфер страницы во Flash.
    page_word_addr — word-адрес начала страницы.
    Команда: 0x4C <addr_high> <addr_low> 0x00
    """
    addr_high = (page_word_addr >> 8) & 0xFF
    addr_low  =  page_word_addr       & 0xFF
    avr_command([0x4C, addr_high, addr_low, 0x00])
    _wait_ready(timeout=0.5)


def parse_intel_hex(filename: str) -> tuple[bytearray, int]:
    """
    Парсим Intel HEX файл.
    Возвращает (data, base_address) где data — плоский массив байт,
    base_address — минимальный адрес в файле.
    Поддерживает Extended Linear Address Record (тип 04).
    """
    records: dict[int, int] = {}  # addr -> byte
    upper_addr = 0

    with open(filename, 'r') as f:
        for line in f:
            line = line.strip()
            if not line.startswith(':'):
                continue

            byte_count  = int(line[1:3],   16)
            address     = int(line[3:7],   16)
            record_type = int(line[7:9],   16)
            data_hex    = line[9:9 + byte_count * 2]

            if record_type == 0x00:  # Data
                full_addr = (upper_addr << 16) | address
                for i in range(byte_count):
                    b = int(data_hex[i*2:i*2+2], 16)
                    records[full_addr + i] = b

            elif record_type == 0x01:  # EOF
                break

            elif record_type == 0x04:  # Extended Linear Address
                upper_addr = int(data_hex[:4], 16)

    if not records:
        raise ValueError(f"HEX файл пуст или не содержит данных: {filename}")

    min_addr = min(records.keys())
    max_addr = max(records.keys())
    size     = max_addr - min_addr + 1

    data = bytearray(b'\xFF' * size)
    for addr, byte in records.items():
        data[addr - min_addr] = byte

    print(f"[*] HEX файл загружен: {len(records)} байт, "
          f"адреса 0x{min_addr:06X}–0x{max_addr:06X}")
    return data, min_addr


def write_flash(filename: str, chip_name: str, flash_size: int,
                page_size: int, do_erase: bool = False):
    """
    Записываем Intel HEX файл во Flash.

    Алгоритм:
    1. Стираем чип (если do_erase=True)
    2. Разбиваем данные на страницы
    3. Каждую страницу загружаем в буфер побайтово через load_page_low/high
    4. Записываем страницу командой write_flash_page
    5. Пропускаем страницы целиком заполненные 0xFF
    """
    data, base_addr = parse_intel_hex(filename)

    if base_addr + len(data) > flash_size:
        raise ValueError(
            f"Данные ({base_addr + len(data)} байт) "
            f"превышают размер Flash ({flash_size} байт)"
        )

    page_words = page_size // 2             # слов в странице

    if do_erase:
        erase_chip()

    # Дополняем до кратного странице
    if len(data) % page_size:
        data += b'\xFF' * (page_size - len(data) % page_size)

    total_pages    = len(data) // page_size
    written_pages  = 0
    skipped_pages  = 0

    print(f"\n[*] Запись Flash: {len(data)} байт, "
          f"страниц {total_pages} × {page_size} байт...")

    for page_idx in range(total_pages):
        page_offset = page_idx * page_size
        page_data   = data[page_offset:page_offset + page_size]

        # Пропускаем пустые страницы
        if all(b == 0xFF for b in page_data):
            skipped_pages += 1
            _print_progress(page_idx + 1, total_pages,
                            f"пропуск стр.{page_idx}")
            continue

        # Вычисляем word-адрес начала страницы с учётом base_addr
        page_byte_addr = base_addr + page_offset
        page_word_addr = page_byte_addr // 2

        # Загружаем страницу в буфер
        for word_idx in range(page_words):
            byte_offset = word_idx * 2
            low  = page_data[byte_offset]
            high = page_data[byte_offset + 1]

            # word_addr для load_page — только младшие биты (offset внутри страницы)
            load_page_low (word_idx, low)
            load_page_high(word_idx, high)

        # Записываем страницу — передаём полный word-адрес страницы
        write_flash_page(page_word_addr)
        written_pages += 1

        _print_progress(page_idx + 1, total_pages,
                        f"запись стр.{page_idx} @ 0x{page_byte_addr:06X}")

    print(f"\n[+] Запись завершена: записано {written_pages} стр., "
          f"пропущено {skipped_pages} стр.")

def verify_flash(filename: str, flash_size: int) -> bool:
    """
    Верифицируем Flash — читаем обратно и сравниваем с HEX файлом.
    """
    data, base_addr = parse_intel_hex(filename)
    word_start = base_addr // 2
    word_count = (len(data) + 1) // 2

    print(f"\n[*] Верификация Flash ({len(data)} байт)...")
    errors = 0

    for i in range(word_count):
        word_addr = word_start + i
        low, high = read_flash_word(word_addr)

        byte_idx = i * 2
        exp_low  = data[byte_idx]     if byte_idx     < len(data) else 0xFF
        exp_high = data[byte_idx + 1] if byte_idx + 1 < len(data) else 0xFF

        if low != exp_low:
            print(f"\n    [!] Ошибка 0x{base_addr + byte_idx:06X}: "
                  f"ожидался 0x{exp_low:02X}, прочитано 0x{low:02X}")
            errors += 1
        if high != exp_high:
            print(f"\n    [!] Ошибка 0x{base_addr + byte_idx + 1:06X}: "
                  f"ожидался 0x{exp_high:02X}, прочитано 0x{high:02X}")
            errors += 1

        if i % 64 == 0 or i == word_count - 1:
            _print_progress(i + 1, word_count)

    print()
    if errors == 0:
        print("[+] Верификация успешна")
        return True
    print(f"[!] Ошибок верификации: {errors}")
    return False

def write_bootloader(filename: str, chip_name: str, flash_size: int, boot_size: int, page_size: int, do_erase: bool):
    """
    Записываем бутлоадер в конец Flash.

    Отличие от write_flash:
    - не стираем весь чип если do_erase=False (чтобы не затереть прошивку)
    - проверяем что данные помещаются в boot-секцию
    - base_addr принудительно выставляем на начало boot-секции
      если HEX файл содержит относительные адреса (начиная с 0x0000)
    """
    data, base_addr = parse_intel_hex(filename)

    boot_start = flash_size - boot_size  # байтовый адрес начала бутлоадера

    # Если HEX содержит адреса с нуля — считаем что это относительный файл
    # и смещаем на начало boot-секции
    if base_addr == 0 and len(data) <= boot_size:
        print(f"[*] HEX с относительными адресами — "
              f"смещаем на 0x{boot_start:06X}")
        base_addr = boot_start

    # Проверка что данные попадают в boot-секцию
    if base_addr < boot_start:
        raise ValueError(
            f"Адрес бутлоадера 0x{base_addr:06X} находится вне boot-секции "
            f"(начало: 0x{boot_start:06X})"
        )
    if base_addr + len(data) > flash_size:
        raise ValueError(
            f"Данные бутлоадера выходят за пределы Flash "
            f"(0x{base_addr + len(data):06X} > 0x{flash_size:06X})"
        )
    if len(data) > boot_size:
        raise ValueError(
            f"Размер бутлоадера {len(data)} байт превышает "
            f"boot-секцию {boot_size} байт"
        )

    print(f"[*] Бутлоадер: {len(data)} байт → "
          f"0x{base_addr:06X}–0x{base_addr + len(data) - 1:06X} "
          f"(boot-секция: 0x{boot_start:06X}–0x{flash_size-1:06X})")

    if do_erase:
        erase_chip()

    page_words = page_size // 2

    # Дополняем до кратного странице
    if len(data) % page_size:
        data += b'\xFF' * (page_size - len(data) % page_size)

    total_pages   = len(data) // page_size
    written_pages = 0
    skipped_pages = 0

    print(f"[*] Запись бутлоадера: {total_pages} страниц × {page_size} байт...")

    for page_idx in range(total_pages):
        page_offset = page_idx * page_size
        page_data   = data[page_offset:page_offset + page_size]

        if all(b == 0xFF for b in page_data):
            skipped_pages += 1
            _print_progress(page_idx + 1, total_pages,
                            f"пропуск стр.{page_idx}")
            continue

        page_byte_addr = base_addr + page_offset
        page_word_addr = page_byte_addr // 2

        for word_idx in range(page_words):
            byte_offset = word_idx * 2
            load_page_low (word_idx, page_data[byte_offset])
            load_page_high(word_idx, page_data[byte_offset + 1])

        write_flash_page(page_word_addr)
        written_pages += 1

        _print_progress(page_idx + 1, total_pages,
                        f"запись стр.{page_idx} @ 0x{page_byte_addr:06X}")

    print(f"\n[+] Бутлоадер записан: {written_pages} стр., "
          f"пропущено {skipped_pages} стр.")


def verify_bootloader(filename: str, flash_size: int,
                      boot_size: int) -> bool:
    """Верифицируем бутлоадер — читаем boot-секцию и сравниваем с HEX."""
    data, base_addr = parse_intel_hex(filename)
    boot_start = flash_size - boot_size

    if base_addr == 0 and len(data) <= boot_size:
        base_addr = boot_start

    word_start = base_addr // 2
    word_count = (len(data) + 1) // 2

    print(f"\n[*] Верификация бутлоадера ({len(data)} байт)...")
    errors = 0

    for i in range(word_count):
        word_addr = word_start + i
        low, high = read_flash_word(word_addr)

        byte_idx = i * 2
        exp_low  = data[byte_idx]     if byte_idx     < len(data) else 0xFF
        exp_high = data[byte_idx + 1] if byte_idx + 1 < len(data) else 0xFF

        if low != exp_low:
            print(f"\n    [!] Ошибка 0x{base_addr + byte_idx:06X}: "
                  f"ожидался 0x{exp_low:02X}, прочитано 0x{low:02X}")
            errors += 1
        if high != exp_high:
            print(f"\n    [!] Ошибка 0x{base_addr + byte_idx + 1:06X}: "
                  f"ожидался 0x{exp_high:02X}, прочитано 0x{high:02X}")
            errors += 1

        if i % 64 == 0 or i == word_count - 1:
            _print_progress(i + 1, word_count)

    print()
    if errors == 0:
        print("[+] Верификация бутлоадера успешна")
        return True
    print(f"[!] Ошибок верификации: {errors}")
    return False

def _print_progress(current: int, total: int, label: str = ""):
    pct = current / total * 100
    bar = '#' * (int(pct) // 2)
    suffix = f"  {label}" if label else ""
    print(f"\r    [{bar:<50}] {pct:5.1f}%  {current}/{total}{suffix}",
          end='', flush=True)

def main():
    import sys
    hex_file         = sys.argv[1] if len(sys.argv) > 1 else None
    
    dump_bootloader  = False
    load_bootloader = False

    load_flash      = False
    dump_flash      = False

    dump_eeprom     = False
    load_eeprom     = False

    setup()
    try:
        if not enter_programming_mode():
            return

        # --- Сигнатура ---
        sig       = read_signature()
        chip_info = AVR_SIGNATURES.get(sig)

        print("\n=== Сигнатура чипа ===")
        print(f"  Байты:  0x{sig[0]:02X} 0x{sig[1]:02X} 0x{sig[2]:02X}")

        if not chip_info:
            print("  [!] Чип не распознан — проверьте подключение")
            return

        chip_name, eeprom_size, flash_size, boot_size, page_size = chip_info
        print(f"  Чип:        {chip_name}")
        print(f"  Flash:      {flash_size // 1024} КБ")
        print(f"  EEPROM:     {eeprom_size} байт")
        print(f"  Бутлоадер:  {boot_size} байт")

        # --- Fuses ---
        fuses = read_fuses()
        print("\n=== Fuse Bytes (raw) ===")
        print(f"  Fuse Low:      0x{fuses['low']:02X}  ({fuses['low']:08b}b)")
        print(f"  Fuse High:     0x{fuses['high']:02X}  ({fuses['high']:08b}b)")
        print(f"  Fuse Extended: 0x{fuses['extended']:02X}  ({fuses['extended']:08b}b)")
        print(f"  Lock Bits:     0x{fuses['lock']:02X}  ({fuses['lock']:08b}b)")
        decode_fuses(fuses, chip_name)

        name = chip_name.lower()

        # --- EEPROM ---
        if dump_eeprom:
            eeprom_data = read_eeprom(eeprom_size)
            dump_hex(eeprom_data, "EEPROM")
            save_bin(eeprom_data, f'eeprom_{name}.bin')

        if load_eeprom:
           test_data = b"Test record"
           write_eeprom_at_offset(test_data, 0, eeprom_size)

       # --- Бутлоадер ---
        if boot_size > 0 and dump_bootloader:
            boot_data = read_bootloader(flash_size, boot_size)
            boot_addr = flash_size - boot_size
            if is_empty(boot_data):
                print(f"  [!] Бутлоадер пуст (0xFF)")
            else:
                dump_hex(boot_data, "Bootloader")
                save_bin(boot_data, f'bootloader_{name}.bin')
                save_hex_file(boot_data, f'bootloader_{name}.hex', boot_addr)
        elif boot_size > 0 and load_bootloader and hex_file:
            write_bootloader(hex_file, chip_name, flash_size, boot_size, page_size, True)
            verify_bootloader(hex_file, flash_size, boot_size)
        elif boot_size <= 0:
            print(f"\n[!] {chip_name} не имеет области бутлоадера или нет файла")

        # --- Flash ---
        if dump_flash:
            flash_data = read_flash(1024, "Flash")
            if is_empty(flash_data):
               print("  [!] Flash пуста (0xFF)")
            else:
               dump_hex(flash_data, "Flash")
               save_bin(flash_data, f'flash_{name}.bin')
               save_hex_file(flash_data, f'flash_{name}.hex')
        elif load_flash and hex_file:
            write_flash(hex_file, chip_name, flash_size, page_size, False)
            verify_flash(hex_file, flash_size)

    finally:
        exit_programming_mode()
        gpio.close()


if __name__ == '__main__':
    main()
