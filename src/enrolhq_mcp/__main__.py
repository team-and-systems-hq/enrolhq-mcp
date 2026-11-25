from .api import App
from .config import Settings
from .server import build_server


def main() -> None:
    build_server(App(Settings.from_env())).run("stdio")


if __name__ == "__main__":
    main()
