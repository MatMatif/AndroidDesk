"""Génère quelques sons d'exemple (synthétisés, donc libres de droits) dans ../sounds."""
import math
import random
import struct
import wave
from pathlib import Path

RATE = 44100
OUT = Path(__file__).resolve().parent.parent / "sounds"


def tone(freq, dur, vol=0.5, shape="sine", freq_end=None):
    n = int(RATE * dur)
    out, phase = [], 0.0
    for i in range(n):
        f = freq + (freq_end - freq) * i / n if freq_end else freq
        phase += 2 * math.pi * f / RATE
        s = math.sin(phase)
        if shape == "square":
            s = 1.0 if s >= 0 else -1.0
        env = min(1.0, i / 200, (n - i) / 800)  # évite les clics
        out.append(s * vol * env)
    return out


def noise(dur, vol=0.5):
    n = int(RATE * dur)
    return [random.uniform(-1, 1) * vol * (1 - i / n) ** 2 for i in range(n)]


def silence(dur):
    return [0.0] * int(RATE * dur)


def save(name, samples):
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 32000)) for s in samples))


def main():
    OUT.mkdir(exist_ok=True)
    random.seed(1)
    save("Bip", tone(880, 0.15))
    save("Ding", [a * 0.6 + b * 0.4 for a, b in zip(tone(1318, 0.9), tone(2637, 0.9, 0.3))][:int(RATE * 0.9)])
    save("Buzzer", tone(140, 0.7, 0.4, "square"))
    save("Laser", tone(1800, 0.35, 0.4, "square", freq_end=200))
    save("Victoire", sum((tone(f, 0.14) for f in (523, 659, 784)), []) + tone(1047, 0.5))
    save("Raté", sum((tone(f, 0.28, 0.4, "square") + silence(0.03) for f in (392, 370, 349)), [])
         + tone(330, 0.9, 0.4, "square", freq_end=300))
    save("Tambour", sum((noise(0.05, 0.6) + silence(0.02) for _ in range(14)), []) + noise(0.5, 0.9))
    save("Alarme", sum((tone(960, 0.2, 0.4, "square") + tone(720, 0.2, 0.4, "square") for _ in range(4)), []))
    print(f"Sons créés dans {OUT}")


if __name__ == "__main__":
    main()
