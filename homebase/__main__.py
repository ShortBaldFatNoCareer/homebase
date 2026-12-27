import logging

from . import config
from .bot import HomebaseBot


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = config.load()
    HomebaseBot(cfg).run(cfg.token, log_handler=None)


if __name__ == "__main__":
    main()
