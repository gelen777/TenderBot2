"""Сборка выпуска на Windows: APK для телефона + обновление для ПК (TenderBot_Update_<в>.exe).

  python build/make_release_win.py            — собрать в build/out
  python build/make_release_win.py --publish  — собрать и опубликовать в TenderBot-releases (latest.json + файлы)

Инструменты (папка TB_TOOLS, по умолчанию %USERPROFILE%\tb_build — путь только латиницей):
  jdk-17*/  android-sdk/ (build-tools/<в>, platforms/android-23)  nsis-3*/
Ключ подписи APK: TB_SECRETS (по умолчанию ../TenderBot-secrets)/tenderbot.keystore, пароль — apk_keystore_pass.txt
В обновление попадают только файлы app/ из последнего коммита (git archive) — без данных и черновиков.
"""
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.environ.get("TB_TOOLS", os.path.join(os.path.expanduser("~"), "tb_build"))  # путь без кириллицы: aapt его не любит
WORK = os.environ.get("TB_WORK", os.path.join(TOOLS, "work"))
SECRETS = os.environ.get("TB_SECRETS", os.path.join(ROOT, "..", "TenderBot-secrets"))
REL = os.environ.get("RELEASES_DIR", os.path.join(ROOT, "..", "tb_work", "releases"))
B = os.path.join(ROOT, "build")
OUT = os.path.join(B, "out")


def one(pattern):
    m = sorted(glob.glob(os.path.join(TOOLS, pattern)))
    if not m:
        sys.exit(f"Не найдено: {pattern} в {TOOLS}")
    return m[-1]


def run(args, **kw):
    print("  >", os.path.basename(str(args[0])), *[os.path.basename(str(a)) if os.sep in str(a) else a for a in args[1:4]], "…")
    subprocess.run([str(a) for a in args], check=True, **kw)


def build_apk(ver):
    jdk = one("jdk-17*")
    env = dict(os.environ, JAVA_HOME=jdk, PATH=os.path.join(jdk, "bin") + os.pathsep + os.environ["PATH"])
    bt = one(os.path.join("android-sdk", "build-tools", "*"))
    jar = os.path.join(TOOLS, "android-sdk", "platforms", "android-23", "android.jar")
    a = os.path.join(WORK, "android")          # копия исходников по пути латиницей
    shutil.rmtree(a, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "android"), a, ignore=shutil.ignore_patterns("build"))
    w = os.path.join(a, "build")
    os.makedirs(os.path.join(w, "gen"))
    os.makedirs(os.path.join(w, "classes"))
    aapt = os.path.join(bt, "aapt.exe")
    man = os.path.join(a, "AndroidManifest.xml")
    run([aapt, "package", "-f", "-m", "-J", os.path.join(w, "gen"), "-M", man, "-S", os.path.join(a, "res"), "-I", jar])
    srcs = glob.glob(os.path.join(a, "src", "kg", "tenderbot", "app", "*.java")) + \
        glob.glob(os.path.join(w, "gen", "kg", "tenderbot", "app", "R.java"))
    run([os.path.join(jdk, "bin", "javac.exe"), "-encoding", "UTF-8", "--release", "8", "-nowarn",
         "-classpath", jar, "-d", os.path.join(w, "classes")] + srcs, env=env)
    cjar = os.path.join(w, "classes.jar")   # одним архивом: список файлов не влезает в командную строку Windows
    import zipfile
    with zipfile.ZipFile(cjar, "w") as z:
        for f in glob.glob(os.path.join(w, "classes", "**", "*.class"), recursive=True):
            z.write(f, os.path.relpath(f, os.path.join(w, "classes")).replace(os.sep, "/"))
    run([os.path.join(bt, "d8.bat"), "--release", "--min-api", "21", "--lib", jar, "--output", w, cjar], env=env)
    un = os.path.join(w, "app.unaligned.apk")
    run([aapt, "package", "-f", "-M", man, "-S", os.path.join(a, "res"), "-I", jar, "-F", un])
    run([aapt, "add", "app.unaligned.apk", "classes.dex"], cwd=w, stdout=subprocess.DEVNULL)
    al = os.path.join(w, "app.aligned.apk")
    run([os.path.join(bt, "zipalign.exe"), "-f", "4", un, al])
    ks = os.path.join(SECRETS, "tenderbot.keystore")
    pw = open(os.path.join(SECRETS, "apk_keystore_pass.txt"), encoding="utf-8").read().strip()
    signed = os.path.join(w, "TenderBot.apk")
    run([os.path.join(bt, "apksigner.bat"), "sign", "--ks", ks, "--ks-pass", "env:TB_KS_PASS",
         "--out", signed, al], env=dict(env, TB_KS_PASS=pw))
    run([os.path.join(bt, "apksigner.bat"), "verify", signed], env=env)
    apk = os.path.join(OUT, f"TenderBot_{ver}.apk")
    shutil.copy2(signed, apk)
    return apk


def build_update(ver):
    nw = os.path.join(WORK, "nsis")            # makensis тоже собираем по пути латиницей
    shutil.rmtree(nw, ignore_errors=True)
    upd = os.path.join(nw, "upd")
    os.makedirs(upd)
    for f in ("update.nsi", "TenderBot.ico"):
        shutil.copy2(os.path.join(B, f), nw)
    data = subprocess.run(["git", "-C", ROOT, "archive", "--format=tar", "HEAD", "app"], check=True,
                          capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extractall(upd, filter="data")
    bad = [p for p in glob.glob(os.path.join(upd, "**", "*"), recursive=True)
           if re.search(r"(?i)private|\.pem$|\.keystore$", os.path.basename(p))]
    if bad:
        sys.exit(f"ОШИБКА: в обновление попали секреты: {bad}")
    got = open(os.path.join(upd, "app", "version.txt"), encoding="utf-8").read().strip()
    if got != ver:
        sys.exit(f"В коммите версия {got}, а в app/version.txt — {ver}. Сначала закоммитьте.")
    nsis = one("nsis-3*")
    run([os.path.join(nsis, "makensis.exe"), "/V2", f"/DVER={ver}", "update.nsi"], cwd=nw)
    exe = os.path.join(OUT, f"TenderBot_Update_{ver}.exe")
    shutil.move(os.path.join(nw, "TenderBot_Update.exe"), exe)
    shutil.rmtree(nw, ignore_errors=True)
    return exe


def publish(ver, upd, apk):
    subprocess.run(["git", "-C", REL, "pull", "-q", "--ff-only", "origin", "main"], check=True)
    files = os.path.join(REL, "files")
    os.makedirs(files, exist_ok=True)
    for f in (upd, apk):
        shutil.copy2(f, files)
    notes = os.environ.get("NOTES") or subprocess.run(["git", "-C", ROOT, "log", "-1", "--pretty=%s"],
                                                     capture_output=True, text=True, encoding="utf-8").stdout.strip()

    def info(n):
        p = os.path.join(files, n)
        return {"name": n, "size": os.path.getsize(p), "sha256": hashlib.sha256(open(p, "rb").read()).hexdigest()}
    m = {"version": ver, "date": time.strftime("%d.%m.%Y %H:%M"), "notes": notes,
         "exe": info(os.path.basename(upd)), "apk": info(os.path.basename(apk))}
    with open(os.path.join(REL, "latest.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)
    vt = lambda n: tuple(int(x) for x in re.findall(r"\d+", n)[:3])   # noqa: E731
    keep = sorted({vt(n) for n in os.listdir(files)})[-3:]
    for n in os.listdir(files):
        if vt(n) not in keep:
            os.remove(os.path.join(files, n))
    g = ["git", "-C", REL]
    subprocess.run(g + ["add", "-A"], check=True)
    subprocess.run(g + ["-c", "user.name=TenderBot", "-c", "user.email=tenderbot@users.noreply.github.com",
                        "commit", "-qm", f"TenderBot {ver}: {notes}"], check=True)
    subprocess.run(g + ["push", "-q", "origin", "main"], check=True)
    print(json.dumps(m, ensure_ascii=False, indent=2))
    print("Опубликовано: https://github.com/gelen777/TenderBot-releases")


def main():
    ver = open(os.path.join(ROOT, "app", "version.txt"), encoding="utf-8").read().strip()
    print(f"== TenderBot {ver} ==")
    os.makedirs(OUT, exist_ok=True)
    for f in glob.glob(os.path.join(OUT, "*")):
        os.remove(f)
    apk = build_apk(ver)
    upd = build_update(ver)
    for f in (apk, upd):
        print(f"  {os.path.basename(f)}  {os.path.getsize(f) // 1024} КБ")
    if "--publish" in sys.argv:
        publish(ver, upd, apk)


if __name__ == "__main__":
    main()
