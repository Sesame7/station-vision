"""Station command options without equipment imports."""


def add_run_options(p, *, allow_demo=False):
    target = p.add_mutually_exclusive_group(required=True) if allow_demo else p
    if allow_demo:
        target.add_argument(
            "--demo",
            action="store_true",
            help="使用内置合成样图与本机运行页，不连接设备",
        )
    target.add_argument(
        "--config-dir",
        default=None if allow_demo else "config",
        help="Directory containing main_*.yaml",
    )
    p.add_argument("--verbose", action="store_true", help="Debug log")
    p.add_argument(
        "--log-level", default="", help="Override log level (debug/info/warning/error)"
    )
