import asyncio
import logging
import signal
import sys

from dotenv import load_dotenv

from .aprs_client import AprsIsClient
from .config import Settings
from .db import Database
from .telegram_bot import TelegramDxBot


def _setup_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.WARNING)


async def run() -> None:
    load_dotenv()
    settings = Settings.from_env()
    _setup_logging(settings.log_level)
    logger = logging.getLogger("aprs_dx_bot")

    db = Database(settings.db_path)
    aprs_client: AprsIsClient

    async def on_subscriptions_changed() -> None:
        await aprs_client.refresh_filter()

    tg_bot = TelegramDxBot(settings, db, on_subscriptions_changed)
    aprs_client = AprsIsClient(settings, db, tg_bot.send_dx_alert)
    tg_bot.attach_aprs_client(aprs_client)

    stop_event = asyncio.Event()

    def _request_stop() -> None:
        logger.info("Señal de detención recibida, cerrando ordenadamente...")
        stop_event.set()
        aprs_client.stop()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_stop)
        except NotImplementedError:
            pass

    await tg_bot.app.initialize()
    await tg_bot.configure_menu()
    await tg_bot.app.start()
    assert tg_bot.app.updater is not None
    await tg_bot.app.updater.start_polling(drop_pending_updates=True)

    aprs_task = asyncio.create_task(aprs_client.run_forever())
    logger.info("APRS RF DX Bot iniciado correctamente.")

    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        aprs_client.stop()
        aprs_task.cancel()
        try:
            await aprs_task
        except asyncio.CancelledError:
            pass
        await tg_bot.app.updater.stop()
        await tg_bot.app.stop()
        await tg_bot.app.shutdown()
        db.close()
        logger.info("APRS RF DX Bot detenido.")


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
