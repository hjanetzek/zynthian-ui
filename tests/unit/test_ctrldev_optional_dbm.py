"""zynthian_ctrldev_manager.update_available_drivers(): without the (optional) DrivenByMoss
package the dbm drivers are skipped with one INFO line, not one ERROR per driver; other import
errors, also those inside an installed DrivenByMoss, stay errors."""

import logging
from types import SimpleNamespace

import zyngine.zynthian_ctrldev_manager as cm
from zyngine.zynthian_ctrldev_manager import zynthian_ctrldev_manager


class zynthian_ctrldev_fine:
    dev_ids = ["Fine IN 1"]


def make_manager(monkeypatch, tmp_path, import_errors):
    ctrldev = tmp_path / "zyngine" / "ctrldev"
    ctrldev.mkdir(parents=True)
    names = ["zynthian_ctrldev_fine", *import_errors]
    for name in names:
        (ctrldev / f"{name}.py").write_text("")

    def import_module(path):
        name = path.rsplit(".", 1)[1]
        if name in import_errors:
            raise import_errors[name]
        return SimpleNamespace(**{name: zynthian_ctrldev_fine})

    monkeypatch.setattr(cm.importlib, "import_module", import_module)
    monkeypatch.setattr(zynthian_ctrldev_manager, "ctrldev_path_base", str(tmp_path / "zyngine"))
    monkeypatch.setattr(zynthian_ctrldev_manager, "ctrldev_dirnames", ["ctrldev"])
    monkeypatch.setattr(zynthian_ctrldev_manager, "setup_user_package", classmethod(lambda cls: None))
    monkeypatch.setattr(cm, "extra_ctrldev_dirs", [])
    manager = zynthian_ctrldev_manager.__new__(zynthian_ctrldev_manager)
    manager.driver_classes = {}
    return manager


def missing(name):
    return ModuleNotFoundError(f"No module named '{name}'", name=name)


def test_missing_drivenbymoss_is_one_info_line(monkeypatch, tmp_path, caplog):
    manager = make_manager(monkeypatch, tmp_path, {
        "zynthian_ctrldev_dbm_push2": missing("drivenbymoss"),
        "zynthian_ctrldev_dbm_push3": missing("drivenbymoss"),
        "zynthian_ctrldev_dbm_launchpad_mk2": missing("dbm_host"),
    })
    with caplog.at_level(logging.DEBUG):
        manager.update_available_drivers()
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    infos = [r.getMessage() for r in caplog.records if "DrivenByMoss" in r.getMessage() and r.levelno == logging.INFO]
    assert infos == ["DrivenByMoss drivers not loaded: drivenbymoss not installed"]
    assert list(manager.driver_classes) == ["zynthian_ctrldev_fine"]
    assert manager.available_drivers["Fine IN 1"] == [zynthian_ctrldev_fine]


def test_error_inside_installed_drivenbymoss_stays_error(monkeypatch, tmp_path, caplog):
    manager = make_manager(monkeypatch, tmp_path, {
        "zynthian_ctrldev_dbm_push2": missing("drivenbymoss.native"),
        "zynthian_ctrldev_broken": SyntaxError("bad"),
    })
    with caplog.at_level(logging.INFO):
        manager.update_available_drivers()
    errors = sorted(r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)
    assert len(errors) == 2
    assert "zynthian_ctrldev_broken" in errors[0] and "zynthian_ctrldev_dbm_push2" in errors[1]
    assert not any("not installed" in r.getMessage() for r in caplog.records)


def test_protocol_mismatch_is_not_repeated_per_driver(monkeypatch, tmp_path, caplog):
    # dbm_zynthian's class (that package can't be imported without DrivenByMoss): already logged
    # once there, the manager matches it by name
    class DbmProtocolError(ImportError):
        pass
    manager = make_manager(monkeypatch, tmp_path, {
        "zynthian_ctrldev_dbm_push2": DbmProtocolError("mismatch"),
        "zynthian_ctrldev_dbm_push3": DbmProtocolError("mismatch"),
    })
    with caplog.at_level(logging.INFO):
        manager.update_available_drivers()
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
