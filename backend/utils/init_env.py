"""Create private local PostgreSQL credentials once; never print the password."""

import secrets
from backend.config import ROOT


def main():
    path = ROOT / ".env"
    if path.exists():
        print(".env 已存在，保留现有配置。")
        return
    password = secrets.token_hex(24)
    path.write_text(
        f"POSTGRES_DB=gamescope\nPOSTGRES_USER=gamescope\nPOSTGRES_PASSWORD={password}\nPOSTGRES_PORT=5433\nDATABASE_URL=postgresql+psycopg://gamescope:{password}@127.0.0.1:5433/gamescope\nCRAWLER_INTERVAL=5\nCRAWLER_HEADLESS=true\n",
        encoding="utf-8",
    )
    path.chmod(0o600)
    print("已创建本地 .env（权限 0600），密码未输出。")


if __name__ == "__main__":
    main()
