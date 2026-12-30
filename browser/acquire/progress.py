"""How far the running scan is, as far as the worker's console says. Nothing is guessed: no number without a line that gave it."""

import re

SCAN = re.compile(r"Transient Scan ID:\s*(\d+)")
ROW = re.compile(r"^\|\s*(\d+)\s*\|")  # a row of the live table: its first column counts the images


class Progress:
    """Follows the console. `count` is the number of the last table row since the scan that runs now announced itself."""

    def __init__(self):
        self.cursor, self.rest, self.line = "ALL", "", ""
        self.uid = self.scan = self.count = None
        self.counting, self.started = False, False

    def item(self, uid):
        if uid != self.uid:
            self.uid, self.scan, self.count, self.counting = uid, None, None, False

    def feed(self, text, cursor):
        """`text` is console output since the last call. The first call only brings the cursor and the last line up to date."""
        lines = (self.rest + text).split("\n")
        self.rest = lines.pop()
        for line in lines:
            if line.strip():
                self.line = line.strip()[:300]
            if not self.started:
                continue
            if found := SCAN.search(line):
                self.scan, self.count, self.counting = int(found[1]), None, True
            elif self.counting and (row := ROW.match(line)):
                self.count = int(row[1])
        self.started, self.cursor = True, cursor

    def state(self):
        return dict(uid=self.uid, scan=self.scan, count=self.count, line=self.line) if self.uid else None
