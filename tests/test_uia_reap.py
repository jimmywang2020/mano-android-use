from mano_android_use.uia_reap import reap_stale_uiautomator


class _FakeAdb:
    def __init__(self, out: str = "", exc: Exception | None = None):
        self.out = out
        self.exc = exc
        self.cmds: list[str] = []

    def shell(self, *args: str) -> str:
        self.cmds.append(" ".join(args))
        if self.exc is not None:
            raise self.exc
        return self.out


def test_reap_returns_count_from_device_output():
    adb = _FakeAdb(out="reaped=2\n")
    assert reap_stale_uiautomator(adb) == 2


def test_reap_only_targets_shell_owned_app_process():
    adb = _FakeAdb(out="reaped=0")
    reap_stale_uiautomator(adb)
    script = adb.cmds[0]
    assert "$1==\\\"shell\\\"" in script or "$1==\"shell\"" in script
    assert "app_process" in script
    # must never signal app-user processes (Meituan, WeChat, IME …)
    assert "u0_" not in script


def test_reap_never_breaks_observe_on_adb_error():
    adb = _FakeAdb(exc=RuntimeError("adb gone"))
    assert reap_stale_uiautomator(adb) == 0


def test_reap_unparseable_output_is_zero():
    assert reap_stale_uiautomator(_FakeAdb(out="")) == 0
