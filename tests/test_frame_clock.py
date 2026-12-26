"""The replay's frame clock: the header's frame table and the body's frame blocks (integration/frame_clock.py)."""
import struct

from integration import frame_clock as FC


def _header(n: int, step: float = 0.006) -> bytes:
    table = b"".join(struct.pack("<Id", i, i * step) for i in range(n))
    return b"playlistcategory junk" + struct.pack("<I", n) + table + FC.ZSTD_MAGIC + b"compressed"


def _record(ref: int, payload: bytes) -> bytes:
    return struct.pack("<II", ref, 0) + struct.pack("<I", len(payload)) + payload


def _block(seq: int, records: list[bytes]) -> bytes:
    inner = b"\x12\x00" + b"".join(records)
    return struct.pack("<III", seq, len(inner), 0) + inner


def test_the_header_table_is_read_from_the_first_entries():
    t = FC.header_table(_header(500))
    assert len(t) == 500 and t[0] == 0.0 and abs(t[499] - 499 * 0.006) < 1e-9
    assert FC.header_table(b"no table here" + FC.ZSTD_MAGIC) == {}


def test_every_packet_gets_the_time_of_its_frame_block():
    blocks = [_block(seq, [_record(0xF0001000 + k, b"\x60\x73\x85\xfe" + bytes(30)) for k in range(3)])
              for seq in range(0, 120, 6)]
    body = b"\x00" * 40 + b"".join(blocks) + b"late stream \x01\x02\x03" * 10
    found = FC.frame_blocks(body)
    assert [b[1] for b in found] == list(range(0, 120, 6))
    t_at = FC.clock(_header(500), body)
    first = body.find(b"\x60\x73\x85\xfe", 40 + 12 * 7)
    seq = max(b[1] for b in found if b[0] <= first)
    assert abs(t_at(first) - seq * 0.006) < 1e-9
    assert t_at(len(body) - 5) is None                                 # the late stream isn't timed by it
