import argparse
from pathlib import Path

from .options import add_run_options, configure_console


def cli():
    parser = argparse.ArgumentParser(
        prog="python -m station", description="Station Vision · 单工位视觉检测"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    tune = commands.add_parser("tune", help="离线调参 · local browser, no equipment")
    tune.add_argument("--port", type=int, default=8765, help="本机端口，0 表示自动选择")
    tune.add_argument("--open", action="store_true", help="启动后打开本机调参页面")
    replay = commands.add_parser(
        "replay", help="样图回放 · mock camera, no external I/O"
    )
    replay.add_argument("--recipe", type=Path, help="Tray recipe (.yaml or .yml)")
    replay.add_argument(
        "--images", type=Path, help="Read a folder of PNG/BMP/JPEG samples"
    )
    run = commands.add_parser(
        "run", help="工位运行 · use an explicit station configuration"
    )
    add_run_options(run, allow_demo=True)
    args = parser.parse_args()
    if args.command == "run" and args.demo:
        from .replay import run_demo

        run_demo()
    elif args.command == "run":
        from main import main

        main(args)
    elif args.command == "tune":
        from .tuning import serve

        if not 0 <= args.port <= 65535:
            parser.error("--port must be between 0 and 65535")
        serve(args.port, open_browser=args.open)
    else:
        from .replay import replay_folder

        if bool(args.recipe) != bool(args.images):
            parser.error(
                "Specify --images together with --recipe, or omit both for the synthetic demo"
            )
        try:
            for name, rec in replay_folder(args.recipe, args.images):
                print(f"{name}  {rec.result}  {rec.message}")
        except (OSError, ValueError, TypeError, RuntimeError, OverflowError) as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    configure_console()
    cli()
