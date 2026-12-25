import hashlib
from pathlib import Path
from unittest.mock import patch
import pytest

from mediaforge.updates import UpdateManager, parse_asset, RELEASES, REPOSITORY, verified

PAYLOAD = b"example installer bytes"

def release(ver="0.9.6"):
    name = f"ClipHarbor-Setup-{ver}-win-x64.exe"
    return {"tag_name": "v"+ver, "draft": False, "prerelease": False,
            "assets": [{"name": name, "browser_download_url": f"https://github.com/{REPOSITORY}/releases/download/v{ver}/{name}",
                        "state":"uploaded","size":len(PAYLOAD),"digest":"sha256:"+hashlib.sha256(PAYLOAD).hexdigest()}]}

def test_reject_draft_prerelease_unknown_host_missing_digest():
    for key in ["draft", "prerelease"]:
        d=release(); d[key]=True
        with pytest.raises(ValueError): parse_asset(d)
    d=release(); d["assets"][0]["browser_download_url"]="https://example.com/installer.exe"
    with pytest.raises(ValueError): parse_asset(d)
    d=release(); d["assets"][0]["digest"]=None
    with pytest.raises(ValueError): parse_asset(d)

def test_stage_verifies_actual_bytes_and_keeps_good_file(tmp_path):
    import io
    updater=UpdateManager(tmp_path,"0.9.5")
    asset=parse_asset(release())
    with patch.object(updater,"_open",return_value=io.BytesIO(b"corrupt")):
        with pytest.raises(ValueError): updater._stage(asset)
    assert not (updater.root/asset.name).exists()
    assert not list(updater.root.glob("*.partial"))
    with patch.object(updater,"_open",return_value=io.BytesIO(PAYLOAD)):
        path=updater._stage(asset)
    assert verified(path,asset)
    with patch.object(updater,"_open",side_effect=AssertionError("Must reuse verified installer")):
        assert updater._stage(asset)==path

def test_preserves_previous_installer_before_marking_update_ready(tmp_path):
    updater=UpdateManager(tmp_path,"0.9.5")
    latest=parse_asset(release()); current=parse_asset(release("0.9.5"))
    with patch.object(updater,"_release",side_effect=[latest,current]), patch.object(updater,"_stage") as stage:
        updater._check()
    assert [call.args[0] for call in stage.call_args_list]==[current,latest]
    assert updater.status()["pending"]=="0.9.6"
    updater.set_enabled(False)
    assert updater.status()["pending"] is None
    assert updater.install_after_exit(Path("test")) is False
    assert not UpdateManager(tmp_path,"0.9.5").status()["enabled"]

def test_no_update_for_same_or_older_version(tmp_path):
    updater=UpdateManager(tmp_path,"0.9.6")
    with patch.object(updater,"_release",return_value=parse_asset(release("0.9.5"))), patch.object(updater,"_stage") as stage:
        updater._check()
    stage.assert_not_called()
    assert updater.status()["pending"] is None

def test_update_without_rollback_does_not_get_staged(tmp_path):
    updater=UpdateManager(tmp_path,"0.9.5")
    with patch.object(updater,"_release",side_effect=[parse_asset(release()),ValueError("not published")]), patch.object(updater,"_stage") as stage:
        updater._check()
    stage.assert_not_called()
    assert updater.status()["pending"] is None

def test_install_checks_hash_and_waits_for_parent(tmp_path, monkeypatch):
    updater=UpdateManager(tmp_path,"0.9.5")
    asset=parse_asset(release())
    updater._pending=asset
    installer=updater.root/asset.name
    installer.write_bytes(b"tampered")
    monkeypatch.setenv("SystemRoot",r"C:\Windows")
    with patch("mediaforge.updates.subprocess.Popen") as popen:
        assert not updater.install_after_exit(Path("install"))
        popen.assert_not_called()
        installer.write_bytes(PAYLOAD)
        assert updater.install_after_exit(Path("install"))
        command=popen.call_args.args[0]
        assert "Wait-Process -Id" in command[-1]
        assert asset.sha256 in command[-1]
        assert "/NOCLOSEAPPLICATIONS" in command[-1]
