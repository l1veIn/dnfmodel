"""Compatibility entry point. New projects use new_character.py --role <职业>."""
import sys
from new_character import cli

if __name__ == "__main__":
    sys.argv.extend(["--role", "女鬼剑"])
    cli()
