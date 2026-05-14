import enum
import logging

logger = logging.getLogger(__name__)


class Tag:
    __slots__ = ("code", "prev")

    def __init__(self, code, prev=None):
        self.code = code
        self.prev = prev


class State(enum.IntEnum):
    TEXT = 0
    ESC = 1
    OPEN = 2
    OPEN_N = 3
    CLOSE = 4
    CLOSE_N = 5
    IAC = 6
    IAC_WILL = 7
    IAC_WONT = 8
    IAC_DO = 9
    IAC_DONT = 10
    IAC_SB = 11
    PROMPT_TAG = 12
    PROMPT_IAC = 13


class BCProtocolParser:
    __slots__ = (
        "on_text", "on_tag_text", "on_arg_end", "on_open", "on_close",
        "on_prompt", "on_telnet_command", "tag", "partial_code", "state",
    )

    def __init__(self):
        self.on_text = None
        self.on_tag_text = None
        self.on_arg_end = None
        self.on_open = None
        self.on_close = None
        self.on_prompt = None
        self.on_telnet_command = None
        self.tag = None
        self.partial_code = 0
        self.state = State.TEXT

    def feed(self, data: bytes):
        text_start = 0
        i = 0
        while i < len(data):
            ch = data[i]
            state = self.state
            if state == State.PROMPT_TAG:
                if ch == 0xFF:
                    self.state = State.PROMPT_IAC
                    i += 1
                    continue
                self.state = State.TEXT
                continue

            if state == State.TEXT:
                if ch in (0x1B, 0xFF):
                    if text_start is not None and text_start < i:
                        self._emit_text(data[text_start:i])
                    self.state = State.ESC if ch == 0x1B else State.IAC
                    text_start = None
                elif text_start is None:
                    text_start = i
                i += 1

            elif state == State.ESC:
                if ch == 0x3C:          # '<'
                    self.state = State.OPEN
                elif ch == 0x7C:        # '|'
                    self.state = State.TEXT
                    if self.on_arg_end:
                        self.on_arg_end(self)
                elif ch == 0x3E:        # '>'
                    self.state = State.CLOSE
                else:
                    self.state = State.TEXT
                    if i >= 1 and data[i - 1] == 0x1B and (i - 1) < text_start if text_start is not None else True:
                        self._emit_text(b'\x1b')
                    text_start = i
                    continue
                i += 1

            elif state == State.IAC:
                if ch == 0xFF:
                    self.state = State.TEXT
                    text_start = i + 1
                    i += 1
                    continue
                elif ch == 0xFB:
                    self.state = State.IAC_WILL
                elif ch == 0xFC:
                    self.state = State.IAC_WONT
                elif ch == 0xFD:
                    self.state = State.IAC_DO
                elif ch == 0xFE:
                    self.state = State.IAC_DONT
                elif ch == 0xFA:
                    self.state = State.IAC_SB
                elif ch == 0xF0:
                    self.state = State.TEXT
                else:
                    cmd = bytes([0xFF, ch])
                    if self.on_telnet_command:
                        self.on_telnet_command(self, cmd)
                    self.state = State.TEXT
                i += 1

            elif state == State.IAC_SB:
                if ch == 0xFF:
                    self.state = State.IAC
                    i += 1
                    continue
                i += 1

            elif state in (State.IAC_WILL, State.IAC_WONT, State.IAC_DO, State.IAC_DONT):
                opt_map = {
                    State.IAC_WILL: 0xFB,
                    State.IAC_WONT: 0xFC,
                    State.IAC_DO: 0xFD,
                    State.IAC_DONT: 0xFE,
                }
                cmd = bytes([0xFF, opt_map[state], ch])
                if self.on_telnet_command:
                    self.on_telnet_command(self, cmd)
                self.state = State.TEXT
                i += 1

            elif state == State.PROMPT_IAC:
                if ch != 0xF9:
                    self.state = State.IAC
                    continue
                if self.on_prompt:
                    self.on_prompt(self)
                self.state = State.TEXT
                i += 1

            elif state in (State.OPEN, State.OPEN_N):
                if not 0x30 <= ch <= 0x39:
                    self.state = State.TEXT
                    continue
                self.partial_code = self.partial_code * 10 + (ch - 0x30)
                if state == State.OPEN:
                    self.state = State.OPEN_N
                else:
                    self.state = State.TEXT
                    self._tag_push(self.partial_code)
                    self.partial_code = 0
                i += 1

            elif state in (State.CLOSE, State.CLOSE_N):
                if not 0x30 <= ch <= 0x39:
                    self.state = State.TEXT
                    continue
                self.partial_code = self.partial_code * 10 + (ch - 0x30)
                if state == State.CLOSE:
                    self.state = State.CLOSE_N
                else:
                    if self.partial_code == 10:
                        self.state = State.PROMPT_TAG
                    else:
                        self.state = State.TEXT
                    self._tag_pop()
                    self.partial_code = 0
                i += 1

        if text_start is not None and text_start < len(data):
            self._emit_text(data[text_start:])

    def _emit_text(self, data: bytes):
        if self.tag and self.on_tag_text:
            self.on_tag_text(self, data)
        elif self.on_text:
            self.on_text(self, data)

    def _tag_push(self, code):
        if self.on_open:
            self.on_open(self)
        self.tag = Tag(code, self.tag)

    def _tag_pop(self):
        tag = self.tag
        if not tag or self.partial_code != tag.code:
            return
        if self.on_close:
            self.on_close(self)
        self.tag = tag.prev
