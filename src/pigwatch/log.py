import logging

import rich_click as click
from rich.logging import RichHandler

logger = logging.getLogger("pigwatch")


def configure_logging():
    handler = RichHandler(show_path=False, markup=False, log_time_format="%H:%M:%S")
    level, propagate = logger.level, logger.propagate
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(handler)

    @click.get_current_context().call_on_close
    def restore():
        logger.removeHandler(handler)
        handler.close()
        logger.setLevel(level)
        logger.propagate = propagate
