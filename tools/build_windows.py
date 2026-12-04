"""Build a clean, standalone Windows release; never includes personal settings."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def release_version(build_id=None):
    """One version source; unique CI tags also distinguish workflow reruns."""
    base = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", base):
        raise ValueError("Project version must be MAJOR.MINOR.PATCH")
    if build_id is None:
        return base
    if not re.fullmatch(r"[1-9]\d*\.[1-9]\d*", build_id):
        raise ValueError("--build-id must be RUN_NUMBER.RUN_ATTEMPT (positive integers)")
    return f"{base}-build.{build_id}"


def make_icon():
    from PIL import Image
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    image = QImage(256, 256, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    renderer = QSvgRenderer(str(ROOT / "rfbuffer/assets/app.svg"))
    assert renderer.isValid()
    renderer.render(painter)
    painter.end()
    path = ROOT / "out/build/RFBuffer.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    assert image.save(str(path))
    with Image.open(path) as source:
        source.save(path.with_suffix(".ico"), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    app.quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build-id", help="GitHub run number and attempt, e.g. 12.1")
    parser.add_argument("--github-output", type=Path, help="Write release metadata for the next Actions job")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Use Windows Python 3.12+")
    destination = args.output.resolve()
    if destination.exists():
        parser.error("Output exists; choose a new directory")
    try:
        package_version = release_version(args.build_id)
    except ValueError as error:
        parser.error(str(error))
    for name in ("RFBufferAction32.exe", "RFBufferAction32.dll"):
        if not (ROOT / "out/action" / name).is_file():
            parser.error("Build native action first: tools\\build_action.cmd")
    make_icon()
    with tempfile.TemporaryDirectory(prefix="rfbuffer-release-") as temporary:
        stage = Path(temporary)
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                        "--distpath", str(stage / "dist"), "--workpath", str(stage / "work"),
                        str(ROOT / "RFBuffer.spec")], cwd=ROOT, check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        package = stage / "dist/RFBuffer"
        # Smoke-test the frozen GUI and bundled native assets, without game actions.
        result = stage / "smoke.json"
        subprocess.run([str(package / "RFBuffer.exe"), "--self-test", str(result)],
                       check=True, timeout=40, creationflags=subprocess.CREATE_NO_WINDOW)
        if json.loads(result.read_text()) != {"gui": "passed", "settings": "passed", "native_assets": "passed", "ipc_size": 184}:
            raise RuntimeError("Frozen application smoke test failed")
        (ROOT / "out/build").mkdir(parents=True, exist_ok=True)
        shutil.copy2(result, ROOT / "out/build/frozen-smoke.json")
        shutil.copy2(result.with_suffix(".png"), ROOT / "out/build/frozen-settings.png")
        (package / "README.txt").write_text(
            f"RFBuffer {package_version} — Баффы для Cerberus\n\n"
            "Распакуйте весь ZIP и запустите RFBuffer.exe. Python не требуется.\n"
            "Папка _internal должна оставаться рядом с EXE.\n"
            "Выберите своего персонажа-баффера или введите его имя.\n"
            "Отметьте нужные баффы. Режим списка умений не требует кнопок панели.\n"
            "Умения должны быть изучены; после подключения окно покажет их уровни.\n"
            "Нажмите Запустить; затем можно свернуть окно и играть другим персонажем.\n"
            "Свои кнопки окна: свернуть, развернуть/восстановить, закрыть. Перетаскивайте окно за заголовок.\n"
            "Размер меняется за края; двойной щелчок по заголовку разворачивает окно.\n"
            "Кнопки −/+ поддерживают удержание; пауза меняется на 0,1 с, срок заявки — на 1 с.\n"
            "Настройки меняются после остановки баффера. Закрытие окна завершает его штатно.\n"
            "Настройки сохраняются в %LOCALAPPDATA%\\RFBuffer; кнопка Журнал открывает журнал персонажа.\n\n"
            "Работает по новым просьбам Espada/Espadaa в белом чате и входящих ЛС.\n"
            "Баффы: Ускорение, Источник Силы, Мощь, Обозрение, Точность, Практичность, Тёмный щит.\n"
            "Слова для каждого баффа редактируются; Пресет восстанавливает RU/EN список.\n"
            "Баф / buff / all запрашивают весь включённый набор; баф вв — только Ускорение.\n"
            "Если клиент получателя открыт на этом ПК, каждый активный бафф пропускается отдельно.\n"
            "Для остальных новая просьба обновляет бафф: старая запись после смерти не блокирует его.\n"
            "У удалённого игрока возможно обновление ещё активного баффа. Ошибка чтения блокирует попытку.\n"
            "Пауза по умолчанию 1 секунда. После перезапуска игры ищет выбранное имя заново.\n"
            "Просьбы во время чужого баффа ждут в очереди. Если эффект не обнаружен,\n"
            "до трёх попыток с заданной паузой в пределах исходного срока заявки.\n"
            "Сначала весь набор одной просьбы, включая повторы, затем следующий игрок.\n"
            "Если оставшиеся баффы недоступны, очередь обслуживает следующего; срок заявок сохраняется.\n"
            "Старые сообщения не повторяются. Для Тёмного щита подходите ближе.\n"
            "Прежний режим панели поддерживает только Ускорение: выберите строку/ячейку в настройках\n"
            "и ту же строку в игре. Список умений не зависит от выбранной строки.\n\n"
            "Поддерживаются только проверенные сборки клиента Cerberus. Любое имя баффера\n"
            "допускается, но умение и память клиента проверяются перед каждой попыткой.\n"
            "Без переключения фокуса, клавиатуры и мыши. Вызов метода не подтверждает бафф сервером.\n"
            "Вне пати список эффектов удалённого игрока может быть неполным/устаревшим.\n"
            "Если его клиент открыт локально, используется собственный полный список эффектов.\n",
            encoding="utf-8-sig")
        (package / "build-info.json").write_text(json.dumps({
            "application": "RFBuffer", "version": package_version, "built_utc": datetime.now(UTC).isoformat(),
            "source_commit": os.environ.get("GITHUB_SHA"),
            "build_id": args.build_id,
            "python": sys.version, "settings": "fresh", "ipc": 6,
            "dependencies": {name: version(name) for name in ("pyinstaller", "pyside6-essentials", "pillow")},
        }, indent=2), encoding="utf-8")
        hashes = []
        for path in sorted(package.rglob("*")):
            if path.is_file():
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                hashes.append(f"{digest}  {path.relative_to(package).as_posix()}")
        (package / "SHA256SUMS.txt").write_text("\n".join(hashes) + "\n", encoding="ascii", newline="\n")
        archive = stage / f"RFBuffer-{package_version}-windows-x64.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            for path in sorted(package.rglob("*")):
                if path.is_file():
                    bundle.write(path, Path("RFBuffer") / path.relative_to(package))
        destination.mkdir(parents=True)
        shutil.move(str(package), destination / "RFBuffer")
        shutil.move(str(archive), destination / archive.name)
        with (destination / archive.name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        (destination / (archive.name + ".sha256")).write_text(f"{digest}  {archive.name}\n", encoding="ascii", newline="\n")
    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as stream:
            stream.write(f"version={package_version}\ntag=v{package_version}\n")
    print(str(destination / "RFBuffer/RFBuffer.exe"))
    print(str(destination / archive.name))


if __name__ == "__main__":
    raise SystemExit(main())
