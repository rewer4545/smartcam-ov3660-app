"""A bounded, temporary confirmation of one USB setup over an authenticated ESP output poll."""
import re
import threading
import time
from collections import OrderedDict


class UsbReceipts:
    def __init__(self):
        self.seen = OrderedDict()
        self.lock = threading.Lock()

    def record(self, camera, receipt):
        if not re.fullmatch("[0-9a-f]{32}", receipt):
            return
        with self.lock:
            key = (camera, receipt)
            self.seen[key] = time.monotonic()
            self.seen.move_to_end(key)
            if len(self.seen) > 64:
                self.seen.popitem(last=False)

    def online(self, camera, receipt):
        with self.lock:
            last = self.seen.get((camera, receipt))
        return last is not None and time.monotonic() - last <= 10
