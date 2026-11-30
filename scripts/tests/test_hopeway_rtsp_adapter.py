#!/usr/bin/env python3
import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "hopeway-rtsp-adapter.py"
SPEC = importlib.util.spec_from_file_location("hopeway_adapter", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class NormalizeSdpTest(unittest.TestCase):
    def test_maps_hopeway_parameter_sets_to_hevc_fields(self):
        camera = (
            "v=0\r\n"
            "m=video 0 RTP/AVP 96\r\n"
            "a=rtpmap:96 H265/90000\r\n"
            "a=fmtp:96 packetization-mode=1; "
            "sprop-parameter-sets=QgEBIUAAAAMAkAAAAwAAAwCWoA==,RAHA98Dm2Q==; "
            "profile-level-id=010121\r\n"
        )
        relay = (
            "v=0\r\n"
            "m=video 0 RTP/AVP 96\r\n"
            "a=rtpmap:96 H265/90000\r\n"
            "a=fmtp:96 sprop-vps=QAEMAf//IUAAAAMAkAAAAwAAAwCWJQJA\r\n"
        )

        normalized = MODULE.normalize_sdp(relay, camera)

        self.assertIn("sprop-vps=QAEMAf//IUAAAAMAkAAAAwAAAwCWJQJA", normalized)
        self.assertIn("sprop-sps=QgEBIUAAAAMAkAAAAwAAAwCWoA==", normalized)
        self.assertIn("sprop-pps=RAHA98Dm2Q==", normalized)
        self.assertNotIn("sprop-parameter-sets", normalized)

    def test_rewrites_describe_response_for_public_listener(self):
        camera = (
            "v=0\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H265/90000\r\n"
            "a=fmtp:96 sprop-parameter-sets=QgEB,RAHA\r\n"
        )
        relay_body = (
            "v=0\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H265/90000\r\n"
            "a=fmtp:96 sprop-vps=QAEM\r\n"
        ).encode()
        response = (
            "RTSP/1.0 200 OK\r\nCSeq: 1\r\n"
            "Content-Base: rtsp://127.0.0.1:8554/arebi/\r\n"
            f"Content-Length: {len(relay_body)}\r\nContent-Type: application/sdp\r\n\r\n"
        ).encode() + relay_body

        rewritten = MODULE.rewrite_describe_response(
            response, camera, "rtsp://127.0.0.1:8555/arebi/"
        )
        head, body = rewritten.split(b"\r\n\r\n", 1)

        self.assertIn(b"Content-Base: rtsp://127.0.0.1:8555/arebi/", head)
        self.assertIn(f"Content-Length: {len(body)}".encode(), head)
        self.assertIn(b"sprop-sps=QgEB", body)
        self.assertIn(b"sprop-pps=RAHA", body)


if __name__ == "__main__":
    unittest.main()
