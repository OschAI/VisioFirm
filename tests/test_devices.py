"""Which device models run on, and what the server says of it."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

import visiofirm
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.config import get_settings

torch = pytest.importorskip("torch", reason="needs the inference extra")


@pytest.fixture(scope="module")
def api() -> Iterator[TestClient]:
    init_db()
    create_user("Test", "User", "devices", "devices@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username("devices").id)
    with TestClient(visiofirm.create_app(), headers={"Authorization": f"Bearer {key}"}) as made:
        made.base_url = f"{made.base_url}/api/v1"
        yield made


def test_visiofirm_device_places_every_model(api, monkeypatch):
    """It used to reach depth only: detection, segmentation and tracking asked the hardware."""
    from visiofirm.inference.device import DevicePolicy

    monkeypatch.setattr(get_settings(), "device", "cpu")
    # Every model resolves its device through "auto" unless a request names one.
    assert DevicePolicy.resolve("auto").device == "cpu"
    assert DevicePolicy.resolve().device == "cpu"
    assert api.get("/devices").json()["device"].startswith("cpu/")
    monkeypatch.setattr(get_settings(), "device", "mps")
    assert DevicePolicy.resolve("cpu").device == "cpu"  # an explicit choice still wins


@pytest.mark.parametrize("gpu", ["cuda", "mps", None])
def test_the_server_says_which_gpu_it_has(api, monkeypatch, gpu):
    """A page that knew of CUDA alone said "No GPU found" on a Mac, and ran its models on the CPU."""
    from visiofirm.inference import device

    monkeypatch.setattr(torch.cuda, "is_available", lambda: gpu == "cuda")
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: gpu == "mps")
    monkeypatch.setattr(device, "_cuda_autocast", lambda: (torch.float16, "a card"))
    for asked in ("/devices", "/tracking"):
        told = api.get(asked).json()
        assert (told["gpu"], told["cuda_available"]) == (gpu, gpu == "cuda"), asked
    monkeypatch.setattr(get_settings(), "device", "auto")
    assert device.DevicePolicy.resolve("auto").device == (gpu or "cpu")
    for wanted in ("cuda", "mps"):  # one that is not there falls back
        assert device.DevicePolicy.resolve(wanted).device == (wanted if wanted == gpu else "cpu")


def test_visiofirm_torch_threads_is_applied(monkeypatch):
    """The documented setting was read by nothing."""
    from visiofirm.inference.device import DevicePolicy

    before = torch.get_num_threads()
    monkeypatch.setattr(get_settings(), "torch_threads", 1 if before != 1 else 2)
    try:
        DevicePolicy.resolve("cpu")
        assert torch.get_num_threads() == get_settings().torch_threads
    finally:
        torch.set_num_threads(before)
