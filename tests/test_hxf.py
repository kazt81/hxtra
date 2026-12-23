"""tools/hxf.py: the image MD5 an .hxf's HEAD records."""
import hashlib
import struct

import hxf


def test_payload_md5_is_the_packed_images(tmp_path):
    head = bytes(0x34)
    (tmp_path / "stock.hxf").write_bytes(b"FORM" + struct.pack(">I", 4 + 8 + len(head)) + b"L6FF" + b"HEAD"
                                         + struct.pack(">I", len(head)) + head)
    image = bytes(range(256)) * 64
    (tmp_path / "image.l6ia").write_bytes(image)
    hxf.pack(str(tmp_path / "image.l6ia"), str(tmp_path / "out.hxf"), str(tmp_path / "stock.hxf"))
    assert hxf.payload_md5(str(tmp_path / "out.hxf")) == hashlib.md5(image).hexdigest()
