import datetime
import os

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(HERE, "logs")
DATA_DIR = os.path.join(HERE, "data")
CERT = os.path.join(HERE, "certs", "web_chain.crt")
KEY = os.path.join(HERE, "certs", "web.key")


def hexdump(b, width=16):
    out = []
    for i in range(0, len(b), width):
        chunk = b[i:i + width]
        hx = " ".join(f"{c:02x}" for c in chunk)
        asc = "".join(chr(c) if 32 <= c < 127 else "." for c in chunk)
        out.append(f"    {i:04x}  {hx:<{width * 3}} {asc}")
    return "\n".join(out)


class _Log:
    def __init__(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.f = open(os.path.join(LOG_DIR, f"session_{ts}.log"), "a", encoding="utf-8")

    def __call__(self, msg):
        line = f"[{datetime.datetime.now():%H:%M:%S.%f}] {msg}"
        print(line, flush=True)
        self.f.write(line + "\n")
        self.f.flush()


log = _Log()
