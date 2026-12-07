"""Разведка аудио: есть ли WASAPI loopback и микрофон, пишется ли звук.

Это проверка главного технического риска — без loopback весь замысел не работает.
"""
import pyaudiowpatch as pyaudio

p = pyaudio.PyAudio()

print("=== WASAPI ===")
try:
    wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
    print(f"WASAPI найден: устройств {wasapi['deviceCount']}")
except OSError:
    print("WASAPI НЕ НАЙДЕН — замысел нереализуем")
    raise SystemExit(1)

print("\n=== Устройство вывода по умолчанию ===")
out = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
print(f"  {out['name']}  ({out['defaultSampleRate']:.0f} Гц, {out['maxOutputChannels']} кан.)")

print("\n=== Loopback-устройства (системный звук) ===")
loopbacks = list(p.get_loopback_device_info_generator())
for d in loopbacks:
    print(f"  [{d['index']}] {d['name']}")
    print(f"      {d['defaultSampleRate']:.0f} Гц, входов {d['maxInputChannels']}")
if not loopbacks:
    print("  НЕТ — системный звук записать не получится")

print("\n=== Микрофон по умолчанию ===")
try:
    mic = p.get_device_info_by_index(wasapi["defaultInputDevice"])
    print(f"  [{mic['index']}] {mic['name']}")
    print(f"      {mic['defaultSampleRate']:.0f} Гц, входов {mic['maxInputChannels']}")
except Exception as e:
    print(f"  не определён: {e}")

print("\n=== Пробная запись loopback 2 секунды ===")
if loopbacks:
    dev = loopbacks[0]
    rate = int(dev["defaultSampleRate"])
    ch = int(dev["maxInputChannels"])
    frames = []
    try:
        s = p.open(format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                   input_device_index=dev["index"], frames_per_buffer=1024)
        for _ in range(int(rate / 1024 * 2)):
            frames.append(s.read(1024, exception_on_overflow=False))
        s.close()
        raw = b"".join(frames)
        peak = max(abs(int.from_bytes(raw[i:i+2], "little", signed=True))
                   for i in range(0, len(raw), 2)) if raw else 0
        print(f"  OK: получено {len(raw)} байт, пик {peak} из 32767")
        print("  (пик близкий к 0 — просто на ПК сейчас тишина, это норма)")
    except Exception as e:
        print(f"  ОШИБКА захвата: {type(e).__name__}: {e}")

p.terminate()
