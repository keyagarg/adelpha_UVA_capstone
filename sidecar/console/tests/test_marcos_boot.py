import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.ui.marcos_boot import extras_dir, fpga_device, ensure_marcos_server, SSH_USER, DEFAULT_PASSWORD


def test_fpga_device_defaults_to_rp122():
    assert fpga_device(122.88) == "rp-122"
    assert fpga_device(122.8) == "rp-122"
    assert fpga_device(125.0) == "rp-125"


def test_extras_dir_finds_checkout_bitstreams():
    extras = extras_dir()
    assert extras is not None
    assert (extras / "copy_bitstream.sh").is_file()
    assert (extras / "marcos_fpga_rp-122.bit").is_file() or (extras / "marcos_fpga_rp-122.bit.bin").is_file()


def test_wiki_default_login_is_root_root():
    assert SSH_USER == "root"
    assert DEFAULT_PASSWORD == "root"


def test_ensure_skips_when_tcp_already_up():
    probe = {"reachable": True, "method": "tcp", "detail": "MaRCoS at 169.254.44.172:11111"}
    with patch("services.ui.control.probe_scanner", return_value=probe):
        result = ensure_marcos_server("169.254.44.172", port=11111)
    assert result["ok"] is True
    assert result["started"] is False
    assert "169.254.44.172" in result["detail"]


def test_ensure_rejects_empty_ip():
    result = ensure_marcos_server("")
    assert result["ok"] is False
    assert "No scanner IP" in result["detail"]


# --- FPGA bitstream setting (ext2 or standard) and Start MaRCoS on every board

import sys as _sys
import types
from pathlib import Path

import services.ui.marcos_boot as mb

BOARD0 = "169.254.44.172"
FOLLOWER = "169.254.93.61"


class FakeSession:
    """Records what would be sent to a Red Pitaya, instead of SSH."""

    def __init__(self, ip, events, host="rp-f0b667"):
        self.ip, self.events, self.host = ip, events, host

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def run(self, command, timeout=30):
        self.events.append((self.ip, "run", command))
        if command == "uname -n":
            return 0, self.host + "\n", ""
        return 0, "", ""

    def check(self, command, timeout=30):
        self.events.append((self.ip, "check", command))
        return ""

    def put(self, local, remote):
        self.events.append((self.ip, "put", Path(local).name, remote))


def _extras(tmp_path):
    for name in ("marcos_fpga_ext2.bit", "marcos_fpga_ext2.bin", "marcos_fpga_ext2.dtbo",
                 "marcos_fpga_rp-122.bit", "marcos_fpga_rp-122.bit.bin", "marcos_fpga_rp-122.dtbo"):
        (tmp_path / name).write_bytes(b"x")
    return tmp_path


def _settings(value):
    return types.SimpleNamespace(marcos_parameters=types.SimpleNamespace(fpga_bitstream=value))


def test_bitstream_files_name_patricks_ext2_and_the_standard_image():
    assert mb.bitstream_files("rp-122", "ext2") == {
        "bit": "marcos_fpga_ext2.bit", "bin": "marcos_fpga_ext2.bin", "dtbo": "marcos_fpga_ext2.dtbo"}
    assert mb.bitstream_files("rp-122", "standard")["bit"] == "marcos_fpga_rp-122.bit"
    assert mb.bitstream_files("rp-125", "standard")["bin"] == "marcos_fpga_rp-125.bit.bin"


def test_bitstream_setting_defaults_to_ext2():
    from sequences.common.pydanticConfig import Config, MarcosParameters

    assert MarcosParameters().fpga_bitstream == "ext2"
    # A config_acq.json saved before the setting existed loads as ext2.
    old = Config(rf_parameters={}, gradients_parameters={}, shim_parameters={}, marcos_parameters={"port": 11111})
    assert old.marcos_parameters.fpga_bitstream == "ext2"


def test_fpga_bitstream_reads_the_setting():
    with patch("sequences.common.util.reading_json_parameter", return_value=_settings("standard")):
        assert mb.fpga_bitstream() == "standard"
    with patch("sequences.common.util.reading_json_parameter", return_value=_settings("ext3")):
        assert mb.fpga_bitstream() == "ext2"
    with patch("sequences.common.util.reading_json_parameter", side_effect=OSError("no config")):
        assert mb.fpga_bitstream() == "ext2"


def test_ext2_goes_through_xdevcfg_on_the_boards_linux_image(tmp_path):
    events = []
    with patch.object(mb, "extras_dir", return_value=_extras(tmp_path)):
        assert mb._load_bitstream(FakeSession(BOARD0, events), "rp-122", "ext2") is True
    assert (BOARD0, "put", "marcos_fpga_ext2.bit", "/tmp/marcos_fpga.bit") in events
    assert (BOARD0, "check", "cat /tmp/marcos_fpga.bit > /dev/xdevcfg; rm -f /tmp/marcos_fpga.bit") in events
    assert not any("rp-122" in str(e) for e in events)


def test_standard_image_is_still_rp122(tmp_path):
    events = []
    with patch.object(mb, "extras_dir", return_value=_extras(tmp_path)):
        mb._load_bitstream(FakeSession(BOARD0, events), "rp-122", "standard")
    assert (BOARD0, "put", "marcos_fpga_rp-122.bit", "/tmp/marcos_fpga.bit") in events


def test_ext2_on_the_ocra_image_uses_its_bin_and_overlay(tmp_path):
    events = []
    with patch.object(mb, "extras_dir", return_value=_extras(tmp_path)):
        mb._load_bitstream(FakeSession(BOARD0, events, host="redpitaya"), "rp-122", "ext2")
    assert (BOARD0, "put", "marcos_fpga_ext2.bin", "/lib/firmware/marcos_fpga.bit.bin") in events
    assert (BOARD0, "put", "marcos_fpga_ext2.dtbo", "/lib/firmware/marcos_fpga.dtbo") in events


def test_ensure_uses_the_setting_when_no_bitstream_is_given(tmp_path):
    events = []
    with patch.object(mb, "extras_dir", return_value=_extras(tmp_path)), \
            patch.object(mb, "RpSession", side_effect=lambda ip, timeout=12: FakeSession(ip, events)), \
            patch.object(mb, "_wait_for_server", return_value=True), \
            patch("sequences.common.util.reading_json_parameter", return_value=_settings("ext2")):
        result = mb.ensure_marcos_server(BOARD0, force=True)
    assert result["ok"] and result["bitstream"]
    assert (BOARD0, "put", "marcos_fpga_ext2.bit", "/tmp/marcos_fpga.bit") in events


def _start(tmp_path, events, failing_ip=None, waits=None):
    def session(ip, timeout=12):
        # The follower's first login stops its server; board 0 can be made to fail.
        if ip == failing_ip:
            raise RuntimeError(f"SSH to root@{ip} failed (timed out).")
        return FakeSession(ip, events)

    def wait(ip, port, timeout=12):
        return (waits or {}).get(ip, True)

    targets = {0: (BOARD0, 11111), 1: (FOLLOWER, 11111)}
    with patch.object(mb, "extras_dir", return_value=_extras(tmp_path)), \
            patch.object(mb, "RpSession", side_effect=session), \
            patch.object(mb, "_wait_for_server", side_effect=wait):
        return mb.start_marcos_boards(targets, device="rp-122", bitstream="ext2")


def test_start_marcos_stops_followers_then_loads_board0_then_followers(tmp_path):
    events = []
    result = _start(tmp_path, events)
    assert result["ok"] is True
    stop_follower = events.index((FOLLOWER, "run", "killall marcos_server >/dev/null 2>&1 || true"))
    load_board0 = events.index((BOARD0, "put", "marcos_fpga_ext2.bit", "/tmp/marcos_fpga.bit"))
    start_board0 = next(i for i, e in enumerate(events) if e[0] == BOARD0 and "nohup ~/marcos_server" in e[2])
    load_follower = events.index((FOLLOWER, "put", "marcos_fpga_ext2.bit", "/tmp/marcos_fpga.bit"))
    start_follower = next(i for i, e in enumerate(events) if e[0] == FOLLOWER and "nohup ~/marcos_server" in e[2])
    assert stop_follower < load_board0 < start_board0 < load_follower < start_follower
    assert result["detail"].startswith("marcos_fpga_ext2.bit: ")
    assert f"Board 0 ({BOARD0})" in result["detail"] and f"Board 1 ({FOLLOWER})" in result["detail"]
    assert [b["board"] for b in result["boards"]] == [0, 1]


def test_start_marcos_leaves_followers_alone_when_board0_fails(tmp_path):
    events = []
    result = _start(tmp_path, events, failing_ip=BOARD0)
    assert result["ok"] is False
    assert not any(e[0] == FOLLOWER and e[1] == "put" for e in events)
    assert "need board 0 running first" in result["detail"]
    assert [b["board"] for b in result["boards"]] == [0]


def test_start_marcos_reports_a_follower_that_does_not_answer(tmp_path):
    events = []
    result = _start(tmp_path, events, waits={FOLLOWER: False})
    assert result["ok"] is False
    assert [b["ok"] for b in result["boards"]] == [True, False]
    assert f"port 11111 is not answering" in result["detail"]


def test_single_board_start_is_board0_only(tmp_path):
    events = []
    with patch.object(mb, "extras_dir", return_value=_extras(tmp_path)), \
            patch.object(mb, "RpSession", side_effect=lambda ip, timeout=12: FakeSession(ip, events)), \
            patch.object(mb, "_wait_for_server", return_value=True):
        result = mb.start_marcos_boards({0: (BOARD0, 11111)}, bitstream="standard")
    assert result["ok"] is True
    assert {e[0] for e in events} == {BOARD0}
    assert (BOARD0, "put", "marcos_fpga_rp-122.bit", "/tmp/marcos_fpga.bit") in events


def test_board_targets_put_board0_first_then_followers():
    fake = types.ModuleType("external.seq.adjustments_acq.config")
    fake.update = lambda: None
    fake.MARCOS_BOARD_ADDRESSES = {
        2: {"ip": "169.254.1.2", "port": 11112},
        0: {"ip": "ignored", "port": 1},
        1: {"ip": FOLLOWER + " ", "port": 11111, "set_cic_shift": True},
    }
    with patch.dict(_sys.modules, {"external.seq.adjustments_acq.config": fake}):
        targets = mb.marcos_board_targets(BOARD0, 11111)
    assert list(targets.items()) == [(0, (BOARD0, 11111)), (1, (FOLLOWER, 11111)), (2, ("169.254.1.2", 11112))]

    def broken():
        raise ValueError("bad settings")

    fake.update = broken
    with patch.dict(_sys.modules, {"external.seq.adjustments_acq.config": fake}):
        assert mb.marcos_board_targets(BOARD0, 11111) == {0: (BOARD0, 11111)}
