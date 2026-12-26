"""Loading models from the Hugging Face cache."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from visiofirm.inference.hub import pretrained


class _Loader:
    """Counts how many load from the disk at the same time; ``fetched`` is not there yet."""

    def __init__(self) -> None:
        self.now = self.most = 0
        self.fetching = threading.Event()
        self.others_done = threading.Event()

    def from_pretrained(self, model_id: str, /, *, local_files_only: bool = False) -> str:
        if not local_files_only:
            self.fetching.set()
            assert self.others_done.wait(10), "a model being fetched kept the others waiting"
            return model_id
        if model_id == "fetched":
            raise OSError("not in the cache")
        self.now += 1
        self.most = max(self.most, self.now)
        time.sleep(0.02)
        self.now -= 1
        return model_id


def test_one_model_loads_at_a_time_and_a_download_keeps_none_waiting() -> None:
    loader = _Loader()
    with ThreadPoolExecutor(5) as pool:
        fetched = pool.submit(pretrained, loader, "fetched")
        assert loader.fetching.wait(10)
        assert list(pool.map(lambda name: pretrained(loader, name), "abcd")) == list("abcd")
        loader.others_done.set()
        assert fetched.result() == "fetched"
    assert loader.most == 1
