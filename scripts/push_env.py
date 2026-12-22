"""Copy the LLM keys from .env to the linked Vercel project:  python -m scripts.push_env [--dry-run]

Values go to the Vercel CLI over stdin, so they never appear in the shell history or on screen.
"""

import shutil
import subprocess
import sys

from dotenv import dotenv_values

NAMES = ("GROQ_API_KEY", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "GOOGLE_API_KEY", "OPENROUTER_API_KEY")


def main() -> None:
    values, vercel = dotenv_values(".env"), shutil.which("vercel")
    if not vercel:
        sys.exit("Install the Vercel CLI first: npm i -g vercel")
    for name in NAMES:
        if not values.get(name):
            print(f"{name}: not in .env, skipped")
        elif "--dry-run" in sys.argv:
            print(f"{name}: would be added to production")
        else:
            done = subprocess.run([vercel, "env", "add", name, "production", "--force"], input=values[name], text=True, capture_output=True)
            print(f"{name}: {'added' if done.returncode == 0 else 'FAILED ' + done.stderr[-200:]}")


if __name__ == "__main__":
    main()
