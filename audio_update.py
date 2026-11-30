"""Check for a signed workbench release before opening the Drama 3 server."""
import base64
import hashlib
import io
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
REPOSITORY = "3d2yjmc/yuming-audio-workbench"
APPLICATION = "yuming-audio-workbench"
LIMIT = 16 * 1024 * 1024
PUBLIC_XML = "<RSAKeyValue><Modulus>wye3ON0Ksg/tm1wPTOTFITZJ+0ggHwL+pTKR/hx5H0U9KyLga0IZT5vVD5RJ7n2GMEynIr/aD43oGcooim/RFjTbx/pA7dFcik7kN/q+1xkCm0l3aG+i79X5042hdWryoIFCeMnb7oJXcHJwSt2Wg9RT8A9W6orkH7TiNRBHZlEVDnkO8cNYlQ9iTr9XTtJiYGOPGAKKoCBtPh03FVP+Ys6af4zdFlsZ81tdUoF9MDfyS58yU0ao5Yd9HiCJ/Ug9e0bR1F/g3SbfKHWcQMifSWdLpWUEbMWoQUQkd2FXJyfobKfCy+Nq9wD22VL/8MDndHWZJYbnrKP/vGCcJIQsDikF5FidQpb8A6pYFTTXrHV3ndI2qbI4znGXyOX1IxZzqm0vk1GyCcEyElYy/cHvSrl4NjXfEp6QRy8kceVA+uGhhwrxypLur/kFrI+IZEKGEchkHDCy+BaeMU/KWdqQrUtlCKhJVORLwHUsPlTyci5yHDlVrzPMoDV0/+mGYLv5</Modulus><Exponent>AQAB</Exponent></RSAKeyValue>"
VERIFY = """
$ErrorActionPreference='Stop'
$rsa=New-Object System.Security.Cryptography.RSACryptoServiceProvider
$rsa.FromXmlString($env:YM_PUBLIC)
$ok=$rsa.VerifyData([Convert]::FromBase64String($env:YM_DATA),'SHA256',[Convert]::FromBase64String($env:YM_SIGNATURE))
$rsa.Dispose()
if (-not $ok) {exit 1}
"""


def installed(root):
    base = root / "workbench"
    candidates = [(int((base/"version.txt").read_text("utf-8").strip()), base)]
    for path in (root/".workbench-releases").glob("v*"):
        if re.fullmatch(r"v[1-9][0-9]{0,8}",path.name) and (path/"launch.py").is_file():
            candidates.append((int(path.name[1:]),path))
    return max(candidates,key=lambda item:item[0])


def download(url, limit):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"YumingAudioWorkbench"}),timeout=8) as response:
        data=response.read(limit+1)
    if len(data)>limit:
        raise ValueError("更新文件过大")
    return data


def verify(envelope):
    record = envelope["manifest"]
    data = json.dumps(record,separators=(",",":"),sort_keys=True).encode()
    verifier = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    env = {**os.environ,"YM_DATA":base64.b64encode(data).decode(),"YM_SIGNATURE":envelope["signature"],"YM_PUBLIC":PUBLIC_XML}
    subprocess.run([str(verifier),"-NoProfile","-NonInteractive","-Command",VERIFY],
                   check=True,env=env,timeout=8,capture_output=True)
    version = record["version"]
    if (record["app"]!=APPLICATION or type(version) is not int or not 0<version<10**9
            or not re.fullmatch("[0-9a-f]{64}",record["sha256"])):
        raise ValueError("版本清单不适用于本工作台")
    return record


def install(root, fetch=download):
    url="https://github.com/"+REPOSITORY+"/releases/latest/download/"
    record=verify(json.loads(fetch(url+"workbench-update.json",8192)))
    version=record["version"]
    if installed(root)[0]>=version:
        return "已是最新版本"
    data=fetch(url+f"workbench-{version}.zip",LIMIT)
    if hashlib.sha256(data).hexdigest()!=record["sha256"]:
        raise ValueError("更新包校验失败")
    pool=root/".workbench-releases"
    pool.mkdir(exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix="stage-",dir=pool))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries=archive.infolist()
            if len(entries)>300 or sum(e.file_size for e in entries)>LIMIT:
                raise ValueError("更新包大小异常")
            for entry in entries:
                name=PurePosixPath(entry.filename)
                if (not name.parts or name.as_posix()!=entry.filename or name.is_absolute()
                        or any(not re.fullmatch(r"[\w.-]+",s,re.ASCII) or s in {".",".."}
                               or s.endswith(".") or Path(s).is_reserved() for s in name.parts)):
                    raise ValueError("更新包路径无效")
                file=stage.joinpath(*name.parts)
                file.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(entry) as source,file.open("xb") as target:
                    shutil.copyfileobj(source,target)
        for name in ("launch.py","bridge.py","store.py","index.html","web/index.html"):
            if not (stage/name).is_file():
                raise ValueError("更新包不完整")
        if int((stage/"version.txt").read_text("utf-8").strip())!=version:
            raise ValueError("版本号不匹配")
        dest=pool/f"v{version}"
        try:
            stage.rename(dest)
        except OSError:
            if not (dest/"launch.py").is_file():
                raise
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return "已自动更新"


def main():
    if sys.argv[1:]==["--check-update"]:
        sys.stdout.buffer.write((install(ROOT) + "\n").encode("utf-8"))
        return
    print("正在检查屿明音频工作台更新…",flush=True)
    try:
        result=subprocess.run([sys.executable,"-B","-I",__file__,"--check-update"],
                              capture_output=True,encoding="utf-8",errors="replace",timeout=25,
                              env={**os.environ,"PYTHONIOENCODING":"utf-8","PYTHONUTF8":"1"})
        status=result.stdout.strip() if not result.returncode else "更新检查失败，使用本机版本"
    except (subprocess.TimeoutExpired,OSError):
        status="更新服务暂时不可用，使用本机版本"
    version,active=installed(ROOT)
    os.environ["YUMING_AUDIO_ROOT"]=str(ROOT)
    os.environ["YUMING_STUDIO_VERSION"]=f"V{version} · {status}"
    print(os.environ["YUMING_STUDIO_VERSION"],flush=True)
    os.chdir(ROOT)
    runpy.run_path(str(active/"launch.py"),run_name="__main__")


if __name__=="__main__":
    main()
