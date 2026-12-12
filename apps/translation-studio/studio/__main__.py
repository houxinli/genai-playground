"""Launch a Studio API, run its worker, or create an isolated synthetic demo."""

import argparse
import signal
import sys
import threading
from pathlib import Path

from .config import Settings
from .errors import StudioError, ValidationError
from .library import Library

_DEMO = (
    ("garden-letter", "庭の手紙", "庭の机に、手紙が置いてあった。\n夕方の風が、水たまりを揺らした。",
     ["院里的桌上放着一封信。", "傍晚的风吹皱了水洼。"]),
    ("library-rain", "雨の日の図書館", "図書館の窓を雨が叩く。\n誰かが静かに本を閉じた。",
     ["雨点敲打着图书馆的窗户。", "有人轻轻合上了书。"]),
    ("morning-boat", "朝の小舟", "川に小さな舟が浮かんでいた。\n朝日が岸辺を照らした。", None),
)


def _demo(data_dir: Path) -> None:
    try:
        data_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise ValidationError("演示需要一个尚不存在的数据目录，请更改 STUDIO_DATA_DIR。") from None
    except OSError:
        raise ValidationError("无法创建演示数据目录。") from None

    library = Library(data_dir)
    for source_id, title, text, translations in _DEMO:
        document = library.ingest({
            "provider": "local", "creator_id": "demo", "source_id": source_id,
            "title": title, "text": text, "metadata": {"synthetic": True},
        })
        if translations:
            library.publish(
                document["id"], document["revision_id"], translations,
                expected_version_id=None, producer="synthetic-demo",
            )
    library.set_glossary([{"source": "水たまり", "target": "水洼", "scope": "global"}])
    print("已创建合成演示库，包含 3 篇作品和 2 个译文版本。")


def _worker(settings: Settings, once: bool) -> None:
    from .worker import Worker

    settings.require_access_token()
    worker = Worker(settings)
    if once:
        worker.run_once()
        return

    stopped = threading.Event()

    def stop(_signum: int, _frame: object) -> None:
        stopped.set()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    while not stopped.is_set():
        if not worker.run_once():
            stopped.wait(1)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="studio", description="个人翻译工作台")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="运行 Web 和 API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=8765, type=int)
    worker = commands.add_parser("worker", help="运行持久任务队列")
    worker.add_argument("--once", action="store_true", help="最多处理一个队列任务")
    commands.add_parser("demo", help="在新目录创建合成示例")
    options = parser.parse_args(arguments)
    try:
        settings = Settings.from_env()
        if options.command == "serve":
            if not 1 <= options.port <= 65535:
                parser.error("--port 必须在 1 到 65535 之间。")
            import uvicorn

            from .api import create_app

            uvicorn.run(create_app(settings), host=options.host, port=options.port, proxy_headers=False)
        elif options.command == "worker":
            _worker(settings, options.once)
        else:
            _demo(settings.data_dir)
    except (ValueError, StudioError) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
