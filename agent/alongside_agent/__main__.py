"""`python -m alongside_agent` : headless runner. Tray UI wraps the same pieces."""
import argparse
import asyncio
import logging

from .config import Config, check_server_url
from .nowplaying import detect
from .sender import run


def main() -> None:
    ap = argparse.ArgumentParser(prog="alongside-agent")
    ap.add_argument("--server", help="server URL (default: from config)")
    ap.add_argument("--nickname", help="nickname for the anonymous session")
    ap.add_argument("--consent", action="store_true",
                    help="I agree to share the title/artist of what I play with the server, and I can pause it any time")
    ap.add_argument("--insecure", action="store_true",
                    help="allow plain http:// to a non-local server (saved as allow_insecure; the token travels unencrypted)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    cfg = Config.load()
    if args.server:
        cfg.server_url = args.server
    if args.nickname:
        cfg.nickname = args.nickname
    if args.insecure:
        cfg.allow_insecure = True
    if args.consent:
        cfg.consented = cfg.sharing = True
    try:
        check_server_url(cfg.server_url, cfg.allow_insecure)
    except ValueError as e:
        raise SystemExit(str(e))
    cfg.save()
    if not cfg.consented:
        raise SystemExit("Sharing is off. Re-run with --consent to share what you play (media title/artist only).")
    asyncio.run(run(detect(), cfg))


main()
