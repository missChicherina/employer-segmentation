
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

# Путь к папке нашего проекта
BASE_DIR = Path(__file__).resolve().parent

# Загружаем настройки из файла .env
load_dotenv(BASE_DIR / ".env")

# Проверяем наличие необходимых настроек
required_settings = [
    "DB_HOST",
    "DB_PORT",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
]

for setting in required_settings:
    if not os.getenv(setting):
        raise RuntimeError(
            f"Не заполнена настройка: {setting}"
        )

# Формируем параметры подключения
database_url = URL.create(
    drivername="postgresql+psycopg",
    username=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    host=os.environ["DB_HOST"],
    port=int(os.environ["DB_PORT"]),
    database=os.environ["DB_NAME"],
)

# Создаем объект подключения к базе данных
engine = create_engine(
    database_url,
    pool_pre_ping=True,
)


def check_database_connection():
    """Проверка подключения к PostgreSQL."""

    with engine.connect() as connection:
        result = connection.execute(
            text("""
                SELECT
                    current_database() AS database_name,
                    current_user AS database_user
            """)
        )

        row = result.one()

        return {
            "status": "connected",
            "database": row.database_name,
            "user": row.database_user,
        }
